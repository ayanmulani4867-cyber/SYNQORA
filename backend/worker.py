"""CodeZero background worker (Redis Streams consumer group + MongoDB reconciliation + exam sweeps).

Run with:
    python -m backend.worker
"""

from __future__ import annotations

import logging
import signal
import time

from redis.exceptions import ResponseError

from backend.app import create_app
from backend.extensions import get_db, get_redis
from backend.security import utcnow
from backend.services.exam_service import run_exam_sweeps
from backend.services.execution_service import process_grading_job
from backend.services.queue_service import ensure_consumer_group, reconcile_missed_jobs, stream_key

logging.basicConfig(level=logging.INFO, format="%(asctime)s [worker] %(levelname)s %(message)s")
logger = logging.getLogger("codezero.worker")

_RUNNING = True


def _handle_signal(signum, _frame):
    global _RUNNING
    logger.info("Received signal %s; draining gracefully…", signum)
    _RUNNING = False


def run_worker_once(app, processed_counter: dict[str, int], *, ensure_group: bool = True) -> int:
    """Execute one sweep + consumer-group read cycle (also useful for deterministic tests)."""
    count = 0
    with app.app_context():
        db = get_db()
        r = get_redis()
        ns = app.config["REDIS_NAMESPACE"]
        sn = app.config["WORKER_STREAM_NAME"]
        group = app.config["WORKER_GROUP_NAME"]
        consumer = app.config["WORKER_CONSUMER_NAME"]
        lease_s = int(app.config.get("WORKER_LEASE_SECONDS", 60))
        block_ms = int(app.config.get("WORKER_BLOCK_MS", 1000))
        full_stream = stream_key(ns, sn)

        if ensure_group:
            ensure_consumer_group(r, full_stream, group)

        # Update worker heartbeat for admin health view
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

        # Reconcile MongoDB jobs missed by Redis or with expired leases
        reconcile_missed_jobs(db, r, ns, sn, limit=25)

        # Run scheduled test starts, overdue attempt closures, and heartbeat disconnect sweeps
        sweep = run_exam_sweeps(db, redis_client=r, namespace=ns, stream_name=sn)
        if any(sweep.values()):
            logger.info("Exam sweep stats: %s", sweep)

        # Consume messages from Redis Stream (recreate consumer group automatically if Redis was reset)
        try:
            messages = r.xreadgroup(group, consumer, {full_stream: ">"}, count=10, block=block_ms)
        except ResponseError as exc:
            if "NOGROUP" in str(exc):
                ensure_consumer_group(r, full_stream, group)
                messages = r.xreadgroup(group, consumer, {full_stream: ">"}, count=10, block=block_ms)
            else:
                raise
        for _stream, entries in messages or []:
            for msg_id, fields in entries:
                job_key = fields.get("job_key")
                if not job_key:
                    r.xack(full_stream, group, msg_id)
                    continue
                outcome = process_grading_job(db, job_key, consumer, lease_seconds=lease_s)
                # Acknowledge AFTER durable MongoDB write completes.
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
    logger.info("Starting CodeZero worker (%s)", app.config["WORKER_CONSUMER_NAME"])

    while _RUNNING:
        try:
            run_worker_once(app, counter, ensure_group=need_group)
            need_group = False
        except Exception as exc:
            need_group = True
            logger.warning("Worker loop error (%s); retrying in 2s", exc.__class__.__name__)
            time.sleep(2.0)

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
