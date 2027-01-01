"""Durable MongoDB-first job queue backed by Redis Streams consumer groups."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from redis.exceptions import ResponseError

from backend.security import utcnow


def stream_key(namespace: str, stream_name: str) -> str:
    return f"{namespace}:{stream_name}"


def ensure_consumer_group(redis_client, full_stream: str, group_name: str) -> None:
    try:
        redis_client.xgroup_create(full_stream, group_name, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def enqueue_job(
    db: Database,
    redis_client,
    namespace: str,
    stream_name: str,
    job_key: str,
    kind: str,
    ref_id: str,
    max_retries: int = 3,
) -> dict[str, Any]:
    """Persist job durably in MongoDB first, then publish to Redis Stream."""
    now = utcnow()
    job_doc = {
        "job_key": job_key,
        "kind": kind,
        "ref_id": str(ref_id),
        "status": "queued",
        "attempts": 0,
        "max_retries": max_retries,
        "lease_owner": None,
        "lease_until": None,
        "next_attempt_at": now,
        "enqueued_to_redis": False,
        "last_error": None,
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = db.grading_jobs.insert_one(job_doc)
        job_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        existing = db.grading_jobs.find_one({"job_key": job_key})
        if existing:
            return existing
        raise

    try:
        full_stream = stream_key(namespace, stream_name)
        msg_id = redis_client.xadd(full_stream, {"job_key": job_key, "kind": kind, "ref_id": str(ref_id)})
        db.grading_jobs.update_one(
            {"_id": job_doc["_id"]},
            {"$set": {"enqueued_to_redis": True, "redis_msg_id": msg_id, "updated_at": utcnow()}},
        )
        job_doc["enqueued_to_redis"] = True
    except Exception as exc:
        # MongoDB remains authoritative; reconciliation scan will re-publish later.
        db.grading_jobs.update_one(
            {"_id": job_doc["_id"]},
            {"$set": {"last_error": f"redis_publish_failed:{exc.__class__.__name__}", "updated_at": utcnow()}},
        )
    return job_doc


def claim_job_lease(db: Database, job_key: str, worker_name: str, lease_seconds: int = 60) -> dict[str, Any] | None:
    """Atomically acquire a lease for a queued or stale-leased job within its retry budget."""
    now = utcnow()
    lease_until = now + timedelta(seconds=lease_seconds)
    return db.grading_jobs.find_one_and_update(
        {
            "job_key": job_key,
            "$expr": {
                "$lt": [
                    {"$ifNull": ["$attempts", 0]},
                    {"$ifNull": ["$max_retries", 3]},
                ]
            },
            "$or": [
                {"status": "queued", "next_attempt_at": {"$lte": now}},
                {"status": "processing", "lease_until": {"$lte": now}},
            ],
        },
        {
            "$set": {
                "status": "processing",
                "lease_owner": worker_name,
                "lease_until": lease_until,
                "updated_at": now,
            },
            "$inc": {"attempts": 1},
        },
        return_document=True,
    )


def renew_job_lease(db: Database, job_key: str, worker_name: str, lease_seconds: int = 60) -> None:
    """Extend an active job lease during long multi-case grading runs."""
    now = utcnow()
    db.grading_jobs.update_one(
        {"job_key": job_key, "status": "processing", "lease_owner": worker_name},
        {"$set": {"lease_until": now + timedelta(seconds=lease_seconds), "updated_at": now}},
    )


def mark_job_done(db: Database, job_key: str) -> None:
    now = utcnow()
    db.grading_jobs.update_one(
        {"job_key": job_key},
        {"$set": {"status": "done", "lease_owner": None, "lease_until": None, "updated_at": now}},
    )


def mark_job_retry_or_fail(
    db: Database,
    job_doc: dict[str, Any],
    error_text: str,
    retry_delay_seconds: int = 5,
    force_fail: bool = False,
) -> str:
    now = utcnow()
    attempts = int(job_doc.get("attempts", 1))
    max_retries = int(job_doc.get("max_retries", 3))
    if not force_fail and attempts < max_retries:
        db.grading_jobs.update_one(
            {"_id": job_doc["_id"]},
            {
                "$set": {
                    "status": "queued",
                    "lease_owner": None,
                    "lease_until": None,
                    "enqueued_to_redis": False,
                    "next_attempt_at": now + timedelta(seconds=retry_delay_seconds * attempts),
                    "last_error": error_text[:240],
                    "updated_at": now,
                }
            },
        )
        return "retry"

    db.grading_jobs.update_one(
        {"_id": job_doc["_id"]},
        {
            "$set": {
                "status": "failed",
                "lease_owner": None,
                "lease_until": None,
                "last_error": error_text[:240],
                "updated_at": now,
            }
        },
    )
    return "failed"


def has_pending_jobs(db: Database) -> bool:
    """Return True if any queued job is awaiting reconciliation or execution."""
    return (
        db.grading_jobs.count_documents(
            {"status": "queued", "enqueued_to_redis": False},
            limit=1,
        )
        > 0
    )


def reconcile_missed_jobs(db: Database, redis_client, namespace: str, stream_name: str, limit: int = 50) -> int:
    """Re-publish MongoDB queued/stale jobs that Redis missed or lost on restart."""
    now = utcnow()
    candidates = list(
        db.grading_jobs.find(
            {
                "$or": [
                    {"status": "queued", "enqueued_to_redis": False, "next_attempt_at": {"$lte": now}},
                    {"status": "processing", "lease_until": {"$lte": now}},
                ]
            }
        ).limit(limit)
    )

    full_stream = stream_key(namespace, stream_name)
    republished = 0
    for job in candidates:
        attempts = int(job.get("attempts", 0))
        max_retries = int(job.get("max_retries", 3))
        if job.get("status") == "processing" and attempts >= max_retries:
            db.grading_jobs.update_one(
                {"_id": job["_id"]},
                {
                    "$set": {
                        "status": "failed",
                        "lease_owner": None,
                        "lease_until": None,
                        "last_error": "max_retries_exhausted_stale_lease",
                        "updated_at": now,
                    }
                },
            )
            # Ensure associated run/submission does not remain permanently stuck in running/grading.
            from backend.security import parse_object_id

            ref_oid = parse_object_id(job.get("ref_id"))
            if ref_oid is not None:
                if job.get("kind") == "practice_run":
                    db.runs.update_one(
                        {"_id": ref_oid, "status": {"$in": ["queued", "running"]}},
                        {
                            "$set": {
                                "status": "failed",
                                "outcome": "infra_error",
                                "message": "Execution timed out after repeated worker interruptions.",
                                "completed_at": now,
                            }
                        },
                    )
                elif job.get("kind") == "submission":
                    db.submissions.update_one(
                        {"_id": ref_oid, "status": {"$in": ["queued", "grading"]}},
                        {
                            "$set": {
                                "status": "infra_error",
                                "verdict": "infra_error",
                                "infra_error": True,
                                "error_summary": "Grading timed out after repeated worker interruptions.",
                                "graded_at": now,
                            }
                        },
                    )
            continue

        try:
            if job.get("status") == "processing":
                db.grading_jobs.update_one(
                    {"_id": job["_id"]},
                    {"$set": {"status": "queued", "lease_owner": None, "lease_until": None, "updated_at": now}},
                )
            msg_id = redis_client.xadd(
                full_stream,
                {"job_key": job["job_key"], "kind": job["kind"], "ref_id": job["ref_id"]},
            )
            db.grading_jobs.update_one(
                {"_id": job["_id"]},
                {"$set": {"enqueued_to_redis": True, "redis_msg_id": msg_id, "updated_at": now}},
            )
            republished += 1
        except Exception:
            break
    return republished
