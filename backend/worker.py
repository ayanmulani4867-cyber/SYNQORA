"""SYNQORA background worker (Redis Streams consumer group + MongoDB reconciliation + exam sweeps).

Run with:
    python -m backend.worker
"""

from __future__ import annotations

import logging
import signal
import time

from redis.exceptions import ResponseError, TimeoutError as RedisTimeoutError

from backend.app import create_app
from backend.extensions import create_worker_redis_client, get_db, get_redis
from backend.security import utcnow
from backend.services.exam_service import run_exam_sweeps
from backend.services.execution_service import process_grading_job
from backend.services.queue_service import (
    ensure_consumer_group,
    has_pending_jobs,
    reconcile_missed_jobs,
    stream_key,
)
from backend.services.runner_adapter import build_runner_from_config, resolve_runner_provider

logging.basicConfig(level=logging.INFO, format="%(asctime)s [worker] %(levelname)s %(message)s")
logger = logging.getLogger("synqora.worker")

_RUNNING = True


def _handle_signal(signum, _frame):
    global _RUNNING
    logger.info("Received signal %s; draining gracefully…", signum)
    _RUNNING = False


def run_worker_once(
    app,
    processed_counter: dict[str, int],
    *,
    ensure_group: bool = True,
    redis_client=None,
    run_heartbeat: bool = True,
    run_reconcile: bool = True,
    run_sweeps: bool = True,
) -> int:
    """Execute one sweep + consumer-group read cycle (also useful for deterministic tests)."""
    count = 0
    with app.app_context():
        db = get_db()
        r = redis_client if redis_client is not None else get_redis()
        ns = app.config["REDIS_NAMESPACE"]
        sn = app.config["WORKER_STREAM_NAME"]
        group = app.config["WORKER_GROUP_NAME"]
        consumer = app.config["WORKER_CONSUMER_NAME"]
        lease_s = int(app.config.get("WORKER_LEASE_SECONDS", 60))
        block_ms = int(app.config.get("WORKER_BLOCK_MS", 1000))
        full_stream = stream_key(ns, sn)

        if ensure_group:
            ensure_consumer_group(r, full_stream, group)

        if run_heartbeat:
            db.worker_heartbeats.update_one(
                {"worker_name": consumer},
                {
                    "$set": {
                        "status": "online",
                        "last_seen_at": utcnow(),
                        "processed_jobs": processed_counter.get("count", 0),
                    }
                },
                upsert=True,
            )

        if run_reconcile:
            reconcile_missed_jobs(db, r, ns, sn, limit=25)

        if run_sweeps:
            sweep = run_exam_sweeps(db, redis_client=r, namespace=ns, stream_name=sn)
            if any(sweep.values()):
                logger.info("Exam sweep stats: %s", sweep)

        # Check retries only during reconcile ticks to skip extra DB queries between back-to-back jobs.
        effective_block_ms = min(block_ms, 2000) if (run_reconcile and has_pending_jobs(db)) else block_ms

        try:
            messages = r.xreadgroup(group, consumer, {full_stream: ">"}, count=10, block=effective_block_ms)
        except RedisTimeoutError:
            return 0
        except ResponseError as exc:
            err_text = str(exc)
            if "NOGROUP" in err_text or "requires the key to exist" in err_text or "no such key" in err_text.lower():
                ensure_consumer_group(r, full_stream, group)
                messages = r.xreadgroup(group, consumer, {full_stream: ">"}, count=10, block=effective_block_ms)
            else:
                raise
        for _stream, entries in messages or []:
            for msg_id, fields in entries:
                job_key = fields.get("job_key")
                if not job_key:
                    r.xack(full_stream, group, msg_id)
                    continue
                outcome = process_grading_job(db, job_key, consumer, lease_seconds=lease_s)
                # Acknowledge AFTER durable MongoDB write completes (or retry scheduled in MongoDB).
                r.xack(full_stream, group, msg_id)
                if outcome == "done":
                    processed_counter["count"] = processed_counter.get("count", 0) + 1
                    count += 1
    return count


def main() -> None:
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    app = create_app()
    counter = {"count": 0}
    need_group = True
    block_ms = int(app.config.get("WORKER_BLOCK_MS", 1000))
    connect_ms = int(app.config.get("WORKER_REDIS_CONNECT_TIMEOUT_MS", 5000))
    runner = build_runner_from_config(app.config)
    provider = resolve_runner_provider(app.config)
    logger.info(
        "Starting SYNQORA worker (%s, block_ms=%d, runner_provider=%s, runner_configured=%s)",
        app.config["WORKER_CONSUMER_NAME"],
        block_ms,
        provider,
        runner.is_configured,
    )
    if hasattr(runner, "close"):
        runner.close()

    worker_redis = create_worker_redis_client(
        app.config["REDIS_URL"],
        block_ms=block_ms,
        connect_timeout_ms=connect_ms,
    )

    last_heartbeat = 0.0
    last_reconcile = 0.0
    last_sweep = 0.0

    try:
        while _RUNNING:
            try:
                now_mono = time.monotonic()
                do_hb = (now_mono - last_heartbeat) >= 15.0
                do_rec = (now_mono - last_reconcile) >= 15.0
                do_sw = (now_mono - last_sweep) >= 10.0
                run_worker_once(
                    app,
                    counter,
                    ensure_group=need_group,
                    redis_client=worker_redis,
                    run_heartbeat=do_hb,
                    run_reconcile=do_rec,
                    run_sweeps=do_sw,
                )
                need_group = False
                done_mono = time.monotonic()
                if do_hb:
                    last_heartbeat = done_mono
                if do_rec:
                    last_reconcile = done_mono
                if do_sw:
                    last_sweep = done_mono
            except RedisTimeoutError:
                continue
            except Exception as exc:
                need_group = True
                last_heartbeat = 0.0
                logger.warning("Worker loop error (%s); retrying in 2s", exc.__class__.__name__)
                try:
                    worker_redis.close()
                except Exception:
                    pass
                time.sleep(2.0)
                worker_redis = create_worker_redis_client(
                    app.config["REDIS_URL"],
                    block_ms=block_ms,
                    connect_timeout_ms=connect_ms,
                )
    finally:
        try:
            worker_redis.close()
        except Exception:
            pass
        with app.app_context():
            try:
                get_db().worker_heartbeats.update_one(
                    {"worker_name": app.config["WORKER_CONSUMER_NAME"]},
                    {"$set": {"status": "stopped", "last_seen_at": utcnow()}},
                    upsert=True,
                )
            except Exception:
                pass
        logger.info("Worker stopped cleanly. Processed %d jobs.", counter["count"])


if __name__ == "__main__":
    main()
