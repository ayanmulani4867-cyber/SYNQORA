"""Practice runs and hidden-case submission orchestration + worker job execution."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import timedelta
from typing import Any

from flask import current_app, has_app_context
from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db, get_redis, redis_key
from backend.security import check_rate_limit, iso_utc, parse_object_id, utcnow
from backend.services.grading_service import grade_against_cases
from backend.services.harness_service import wrap_source_for_execution
from backend.services.problem_service import SUPPORTED_LANGUAGES
from backend.services.queue_service import (
    claim_job_lease,
    enqueue_job,
    mark_job_done,
    mark_job_retry_or_fail,
    renew_job_lease,
)
from backend.services.runner_adapter import (
    OnlineCompilerAdapter,
    RunnerAdapter,
    RunnerLanguageError,
    RunnerPermanentError,
    RunnerUnavailableError,
    build_runner_from_config,
)

logger = logging.getLogger("synqora.execution")

# Bounds in-process fallback threads (used only when no worker heartbeat is fresh or Redis publish failed).
# Untrusted code is NEVER executed locally; fallback calls the exact same isolated HTTP runner API.
_INLINE_FALLBACK_SEM = threading.BoundedSemaphore(4)

# Bounds direct synchronous fast-path executions so at least 1 Gunicorn thread (out of 4)
# always remains free for /api/health, /api/ready, auth, and read requests.
_SYNC_EXEC_SEM = threading.BoundedSemaphore(3)

_PROBLEM_EXEC_PROJECTION = {
    "visibility": 1,
    "status": 1,
    "owner_id": 1,
    "allowed_languages": 1,
    "time_limit_ms": 1,
    "memory_limit_mb": 1,
    "latest_version": 1,
    "sample_cases": 1,
    "execution_mode": 1,
    "checker_mode": 1,
    "checker_config": 1,
    "function_spec": 1,
}

_VERSION_EXEC_PROJECTION = {
    "version_number": 1,
    "time_limit_ms": 1,
    "memory_limit_mb": 1,
    "execution_mode": 1,
    "checker_mode": 1,
    "checker_config": 1,
    "hidden_case_count": 1,
    "function_spec": 1,
}


def _get_runner() -> RunnerAdapter | OnlineCompilerAdapter:
    custom = current_app.extensions.get("runner_adapter")
    if custom is not None:
        return custom
    return build_runner_from_config(current_app.config)


def is_worker_online(db, stale_seconds: int = 45) -> bool:
    """Return True if at least one background worker heartbeated recently (5s TTL outside TESTING)."""
    def _query() -> bool:
        try:
            cutoff = utcnow() - timedelta(seconds=max(10, int(stale_seconds)))
            return (
                db.worker_heartbeats.count_documents(
                    {"status": "online", "last_seen_at": {"$gte": cutoff}},
                    limit=1,
                )
                > 0
            )
        except Exception:
            return False

    if has_app_context() and not current_app.config.get("TESTING"):
        from backend.cache_utils import cache_get_or_compute
        ns = current_app.config.get("REDIS_NAMESPACE", "synqora")
        db_name = current_app.config.get("MONGO_DB", "synqora")
        return bool(cache_get_or_compute(f"worker_online:{ns}:{db_name}", 5.0, _query))
    return _query()


def _maybe_dispatch_inline_fallback(db, job_key: str, enqueued_to_redis: bool) -> bool:
    """Dispatch job via bounded remote-runner thread when no worker is alive or Redis publish failed.

    Disabled in TESTING mode so queue/worker unit tests retain deterministic manual processing.
    Atomic MongoDB job leasing prevents duplicate execution if a worker wakes up simultaneously.
    """
    if current_app.config.get("TESTING"):
        return False
    if not current_app.config.get("ALLOW_INLINE_RUNNER_FALLBACK", True):
        return False
    stale_s = int(current_app.config.get("WORKER_HEARTBEAT_STALE_SECONDS", 45))
    if enqueued_to_redis and is_worker_online(db, stale_seconds=stale_s):
        return False
    if not _INLINE_FALLBACK_SEM.acquire(blocking=False):
        logger.warning("Inline runner fallback saturated; job %s awaits worker pickup.", job_key)
        return False

    app_obj = current_app._get_current_object()
    lease_s = int(current_app.config.get("WORKER_LEASE_SECONDS", 60))

    def _run_fallback():
        try:
            with app_obj.app_context():
                fallback_db = get_db()
                worker_id = f"inline-fallback-{threading.get_ident()}"
                process_grading_job(fallback_db, job_key, worker_id, lease_seconds=lease_s)
        except Exception as exc:
            logger.warning("Inline runner fallback failed for %s (%s)", job_key, exc.__class__.__name__)
        finally:
            _INLINE_FALLBACK_SEM.release()

    logger.info(
        "Dispatching %s via remote-runner inline fallback (redis_enqueued=%s).",
        job_key,
        enqueued_to_redis,
    )
    t = threading.Thread(target=_run_fallback, name=f"synqora-fallback-{job_key[:12]}", daemon=True)
    t.start()
    return True


def serialize_run(doc: dict[str, Any]) -> dict[str, Any]:
    stdin_raw = doc.get("stdin", "")
    stdin_val = "" if stdin_raw is None else str(stdin_raw)
    return {
        "id": str(doc["_id"]),
        "problem_id": str(doc["problem_id"]) if doc.get("problem_id") else None,
        "language": doc["language"],
        "status": doc["status"],
        "outcome": doc.get("outcome"),
        "input_source": doc.get("input_source", "custom"),
        "sample_index": doc.get("sample_index"),
        "stdin": stdin_val,
        "stdin_bytes": len(stdin_val.encode("utf-8")),
        "stdout": doc.get("stdout", ""),
        "stderr": doc.get("stderr", ""),
        "compile_output": doc.get("compile_output", ""),
        "message": doc.get("message", ""),
        "runtime_ms": doc.get("runtime_ms"),
        "memory_kb": doc.get("memory_kb"),
        "created_at": iso_utc(doc.get("created_at")),
        "completed_at": iso_utc(doc.get("completed_at")),
    }


def serialize_submission(doc: dict[str, Any], include_source: bool = True) -> dict[str, Any]:
    """Serialize submission strictly excluding hidden inputs/outputs/stdout/diagnostics."""
    passed_count = int(doc.get("passed_count", 0))
    total_count = int(doc.get("total_count", 0))
    score_percent = round((passed_count / total_count) * 100.0, 1) if total_count > 0 else 0.0
    verdict = doc.get("verdict")
    safe_error = (
        doc.get("error_summary", "")
        if verdict in {"compile_error", "infra_error"}
        else ""
    )
    payload = {
        "id": str(doc["_id"]),
        "problem_id": str(doc["problem_id"]),
        "problem_version_id": str(doc["problem_version_id"]) if doc.get("problem_version_id") else None,
        "version_number": doc.get("version_number"),
        "scope": doc.get("scope", "practice"),
        "test_id": str(doc["test_id"]) if doc.get("test_id") else None,
        "language": doc["language"],
        "status": doc["status"],
        "verdict": verdict,
        "passed_count": passed_count,
        "total_count": total_count,
        "score_percent": score_percent,
        "case_outcomes": [
            {
                "case_index": c["case_index"],
                "verdict": c["verdict"],
                "runtime_ms": c.get("runtime_ms"),
                "memory_kb": c.get("memory_kb"),
            }
            for c in doc.get("case_outcomes", [])
        ],
        "compile_error_summary": doc.get("error_summary", "") if verdict == "compile_error" else "",
        "error_summary": safe_error,
        "infra_error": bool(doc.get("infra_error", False)),
        "received_at": iso_utc(doc.get("received_at") or doc.get("created_at")),
        "graded_at": iso_utc(doc.get("graded_at")),
    }
    if include_source:
        payload["source"] = doc.get("source", "")
    return payload


def create_practice_run(user: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    runner = _get_runner()
    if not runner.is_configured:
        return (
            {
                "error": "Code execution runner is unavailable. Configure ONLINECOMPILER_API_KEY or RUNNER_URL to enable runs.",
                "code": "runner_unavailable",
            },
            503,
        )

    allowed, retry_after = check_rate_limit(f"run:{user['_id']}", limit=20, window_seconds=60)
    if not allowed:
        return {"error": f"Rate limit exceeded. Retry in {retry_after}s.", "code": "rate_limited"}, 429

    language = str(payload.get("language") or "").strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        return {"error": "Unsupported language."}, 400

    source = payload.get("source")
    if not isinstance(source, str) or not source.strip():
        return {"error": "Source code cannot be empty."}, 400

    input_source = str(payload.get("input_source") or "custom").strip().lower()
    if input_source not in {"custom", "sample"}:
        return {"error": "input_source must be 'custom' or 'sample'."}, 400

    raw_stdin = payload.get("stdin")
    if input_source == "custom" and raw_stdin is not None and not isinstance(raw_stdin, str):
        return {"error": "Custom input must be plain text (string)."}, 400

    max_src = int(current_app.config.get("MAX_SOURCE_BYTES", 65536))
    max_in = int(current_app.config.get("MAX_STDIN_BYTES", 65536))
    if len(source.encode("utf-8")) > max_src:
        return {"error": "Source code exceeds maximum allowed size."}, 413

    problem_oid = parse_object_id(payload.get("problem_id")) if payload.get("problem_id") else None
    time_limit_ms = 2000
    memory_limit_mb = 128
    db = get_db()
    prob = None
    if problem_oid is not None:
        prob = db.problems.find_one({"_id": problem_oid}, _PROBLEM_EXEC_PROJECTION)
        if not prob:
            return {"error": "Problem not found."}, 404
        is_public = prob.get("visibility") == "public" and prob.get("status") == "published"
        is_owner = prob.get("owner_id") == user["_id"] or user.get("role") == "admin"
        if not is_public and not is_owner:
            return {"error": "Problem not found."}, 404
        if language not in prob.get("allowed_languages", list(SUPPORTED_LANGUAGES)):
            return {"error": f"Language '{language}' is not allowed for this problem."}, 400
        time_limit_ms = int(prob.get("time_limit_ms", 2000))
        memory_limit_mb = int(prob.get("memory_limit_mb", 128))

    sample_index: int | None = None
    if input_source == "sample":
        if prob is None:
            return {"error": "problem_id is required when running against a sample input."}, 400
        sample_cases = prob.get("sample_cases") or []
        raw_idx = payload.get("sample_index", 0)
        if isinstance(raw_idx, bool):
            return {"error": "Invalid sample_index."}, 400
        try:
            sample_index = int(raw_idx)
        except (TypeError, ValueError):
            return {"error": "Invalid sample_index."}, 400
        if not (0 <= sample_index < len(sample_cases)):
            return {"error": f"Sample #{sample_index + 1} does not exist for this problem."}, 400
        raw_sample_input = sample_cases[sample_index].get("input", "")
        # Forward the exact raw sample input stored in MongoDB without silent modification.
        stdin = "" if raw_sample_input is None else str(raw_sample_input)
    else:
        # Forward user's custom input strictly verbatim without silent modification.
        stdin = "" if raw_stdin is None else raw_stdin

    if len(stdin.encode("utf-8")) > max_in:
        return {"error": "Input exceeds maximum allowed size."}, 413

    job_key = f"run:{uuid.uuid4().hex}"
    now = utcnow()
    run_doc = {
        "job_key": job_key,
        "user_id": user["_id"],
        "problem_id": problem_oid,
        "language": language,
        "source": source,
        "input_source": input_source,
        "sample_index": sample_index,
        "stdin": stdin,
        "time_limit_ms": time_limit_ms,
        "memory_limit_mb": memory_limit_mb,
        "status": "queued",
        "outcome": None,
        "stdout": "",
        "stderr": "",
        "compile_output": "",
        "message": "",
        "runtime_ms": None,
        "memory_kb": None,
        "created_at": now,
        "completed_at": None,
    }

    # Ultra-fast synchronous path: skips Redis hop, worker wakeup, grading_jobs churn, and client polling.
    sync_enabled = bool(current_app.config.get("SYNC_EXECUTION_ENABLED", False))
    if sync_enabled and time_limit_ms <= 8000 and _SYNC_EXEC_SEM.acquire(blocking=False):
        try:
            try:
                exec_source = wrap_source_for_execution(
                    language,
                    source,
                    prob.get("function_spec") if prob else None,
                    execution_mode=prob.get("execution_mode", "auto") if prob else "auto",
                )
                res = runner.execute(
                    language=language,
                    source_code=exec_source,
                    stdin=stdin,
                    time_limit_ms=time_limit_ms,
                    memory_limit_mb=memory_limit_mb,
                )
                run_doc.update(
                    {
                        "status": "completed",
                        "outcome": res["outcome"],
                        "stdout": res["stdout"],
                        "stderr": res["stderr"],
                        "compile_output": res["compile_output"],
                        "message": res["message"],
                        "runtime_ms": res["runtime_ms"],
                        "memory_kb": res["memory_kb"],
                        "completed_at": utcnow(),
                    }
                )
                ins = db.runs.insert_one(run_doc)
                run_doc["_id"] = ins.inserted_id
                return {"run": serialize_run(run_doc), "job_id": str(run_doc["_id"]), "sync": True}, 200
            except (RunnerPermanentError, RunnerLanguageError) as exc:
                run_doc.update(
                    {
                        "status": "failed",
                        "outcome": "infra_error",
                        "message": str(exc),
                        "completed_at": utcnow(),
                    }
                )
                ins = db.runs.insert_one(run_doc)
                run_doc["_id"] = ins.inserted_id
                return {"run": serialize_run(run_doc), "job_id": str(run_doc["_id"]), "sync": True}, 200
            except RunnerUnavailableError:
                # Transient runner fault: fall through to durable queue for automatic retries.
                pass
        finally:
            _SYNC_EXEC_SEM.release()

    res = db.runs.insert_one(run_doc)
    run_doc["_id"] = res.inserted_id

    job_doc = enqueue_job(
        db=db,
        redis_client=get_redis(),
        namespace=current_app.config["REDIS_NAMESPACE"],
        stream_name=current_app.config["WORKER_STREAM_NAME"],
        job_key=job_key,
        kind="practice_run",
        ref_id=str(run_doc["_id"]),
        max_retries=int(current_app.config.get("WORKER_MAX_RETRIES", 3)),
    )
    _maybe_dispatch_inline_fallback(db, job_key, bool(job_doc.get("enqueued_to_redis")))
    return {"run": serialize_run(run_doc), "job_id": str(run_doc["_id"])}, 202


def get_run(user: dict[str, Any], run_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(run_id)
    if oid is None:
        return {"error": "Run not found."}, 404
    db = get_db()
    doc = db.runs.find_one({"_id": oid})
    if not doc:
        return {"error": "Run not found."}, 404
    if doc["user_id"] != user["_id"] and user.get("role") != "admin":
        return {"error": "Forbidden."}, 403
    return {"run": serialize_run(doc)}, 200


def create_submission(user: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    runner = _get_runner()
    if not runner.is_configured:
        return (
            {
                "error": "Code execution runner is unavailable. Configure ONLINECOMPILER_API_KEY or RUNNER_URL to enable grading.",
                "code": "runner_unavailable",
            },
            503,
        )

    allowed, retry_after = check_rate_limit(f"submit:{user['_id']}", limit=15, window_seconds=60)
    if not allowed:
        return {"error": f"Rate limit exceeded. Retry in {retry_after}s.", "code": "rate_limited"}, 429

    client_request_id = str(payload.get("client_request_id") or "").strip()[:80]
    if not client_request_id:
        client_request_id = uuid.uuid4().hex

    db = get_db()
    existing = db.submissions.find_one({"user_id": user["_id"], "client_request_id": client_request_id})
    if existing:
        return {"submission": serialize_submission(existing), "duplicate": True}, 200

    problem_oid = parse_object_id(payload.get("problem_id"))
    if problem_oid is None:
        return {"error": "Invalid problem_id."}, 400
    prob = db.problems.find_one({"_id": problem_oid}, _PROBLEM_EXEC_PROJECTION)
    if not prob:
        return {"error": "Problem not found."}, 404
    is_public = prob.get("visibility") == "public" and prob.get("status") == "published"
    is_owner = prob.get("owner_id") == user["_id"] or user.get("role") == "admin"
    if not is_public and not is_owner:
        return {"error": "Problem not found."}, 404

    language = str(payload.get("language") or "").strip().lower()
    if language not in prob.get("allowed_languages", list(SUPPORTED_LANGUAGES)):
        return {"error": f"Language '{language}' is not allowed for this problem."}, 400

    source = payload.get("source")
    if not isinstance(source, str) or not source.strip():
        return {"error": "Source code cannot be empty."}, 400
    max_src = int(current_app.config.get("MAX_SOURCE_BYTES", 65536))
    if len(source.encode("utf-8")) > max_src:
        return {"error": "Source code exceeds maximum allowed size."}, 413

    version_doc = db.problem_versions.find_one(
        {"problem_id": problem_oid, "version_number": int(prob.get("latest_version", 1))},
        _VERSION_EXEC_PROJECTION,
    )
    if not version_doc:
        return {"error": "Problem version unavailable."}, 400

    now = utcnow()
    hidden_case_count = int(version_doc.get("hidden_case_count", 0))
    time_limit_ms = int(version_doc.get("time_limit_ms", 1000))
    memory_limit_mb = int(version_doc.get("memory_limit_mb", 128))
    checker_mode = version_doc.get("checker_mode", "exact")
    job_key = f"sub:{user['_id']}:{client_request_id}"
    sub_doc = {
        "user_id": user["_id"],
        "client_request_id": client_request_id,
        "job_key": job_key,
        "scope": "practice",
        "test_id": None,
        "attempt_id": None,
        "problem_id": problem_oid,
        "problem_version_id": version_doc["_id"],
        "version_number": version_doc["version_number"],
        "language": language,
        "source": source,
        "status": "queued",
        "verdict": None,
        "passed_count": 0,
        "total_count": hidden_case_count,
        "case_outcomes": [],
        "error_summary": "",
        "infra_error": False,
        "received_at": now,
        "created_at": now,
        "graded_at": None,
    }
    try:
        res = db.submissions.insert_one(sub_doc)
        sub_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        existing = db.submissions.find_one({"user_id": user["_id"], "client_request_id": client_request_id})
        if existing:
            return {"submission": serialize_submission(existing), "duplicate": True}, 200
        raise

    # Ultra-fast synchronous parallel grading path (after atomic duplicate insert).
    # Falls back transparently to Redis Streams worker for large suites, >5s limits, or transient faults.
    sync_enabled = bool(current_app.config.get("SYNC_EXECUTION_ENABLED", False))
    max_sync_cases = int(current_app.config.get("SYNC_SUBMIT_MAX_CASES", 8))
    concurrency = int(current_app.config.get("RUNNER_SUBMIT_CONCURRENCY", 4))
    if (
        sync_enabled
        and 0 < hidden_case_count <= max_sync_cases
        and time_limit_ms <= 5000
        and _SYNC_EXEC_SEM.acquire(blocking=False)
    ):
        try:
            hidden_cases = list(
                db.problem_hidden_cases.find(
                    {
                        "problem_id": problem_oid,
                        "version_number": version_doc["version_number"],
                    },
                    {"case_index": 1, "input": 1, "expected_output": 1, "_id": 0},
                ).sort("case_index", 1)
            )
            exec_source = wrap_source_for_execution(
                language,
                source,
                version_doc.get("function_spec"),
                execution_mode=version_doc.get("execution_mode", "auto"),
            )
            graded = grade_against_cases(
                runner=runner,
                language=language,
                source_code=exec_source,
                hidden_cases=hidden_cases,
                time_limit_ms=time_limit_ms,
                memory_limit_mb=memory_limit_mb,
                checker_mode=checker_mode,
                checker_config=version_doc.get("checker_config"),
                max_concurrency=concurrency,
                idempotency_key=f"synqora-sub-{sub_doc['_id']}",
            )
            if not (graded["infra_error"] and not graded.get("permanent_error")):
                final_status = "infra_error" if graded["infra_error"] else "graded"
                graded_at = utcnow()
                updates = {
                    "status": final_status,
                    "verdict": graded["verdict"],
                    "passed_count": graded["passed_count"],
                    "total_count": graded["total_count"],
                    "case_outcomes": graded["case_outcomes"],
                    "error_summary": graded["error_summary"],
                    "infra_error": bool(graded["infra_error"]),
                    "graded_at": graded_at,
                }
                db.submissions.update_one({"_id": sub_doc["_id"]}, {"$set": updates})
                sub_doc.update(updates)
                if graded["verdict"] == "accepted":
                    _invalidate_leaderboard_cache()
                return {
                    "submission": serialize_submission(sub_doc),
                    "job_id": str(sub_doc["_id"]),
                    "sync": True,
                }, 200
        except Exception as exc:
            logger.warning("Sync submission fast-path fell back to queue (%s)", exc.__class__.__name__)
        finally:
            _SYNC_EXEC_SEM.release()

    job_doc = enqueue_job(
        db=db,
        redis_client=get_redis(),
        namespace=current_app.config["REDIS_NAMESPACE"],
        stream_name=current_app.config["WORKER_STREAM_NAME"],
        job_key=job_key,
        kind="submission",
        ref_id=str(sub_doc["_id"]),
        max_retries=int(current_app.config.get("WORKER_MAX_RETRIES", 3)),
    )
    _maybe_dispatch_inline_fallback(db, job_key, bool(job_doc.get("enqueued_to_redis")))
    return {"submission": serialize_submission(sub_doc), "job_id": str(sub_doc["_id"])}, 202


def get_submission(user: dict[str, Any], submission_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(submission_id)
    if oid is None:
        return {"error": "Submission not found."}, 404
    db = get_db()
    doc = db.submissions.find_one({"_id": oid})
    if not doc:
        return {"error": "Submission not found."}, 404
    if doc["user_id"] != user["_id"] and user.get("role") != "admin":
        # Allow faculty owner of test to inspect exam submission via report endpoint; not general endpoint.
        return {"error": "Forbidden."}, 403
    return {"submission": serialize_submission(doc)}, 200


def list_user_submissions(
    user: dict[str, Any],
    problem_id: str | None = None,
    verdict: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    db = get_db()
    query: dict[str, Any] = {"user_id": user["_id"], "scope": "practice"}
    if problem_id:
        oid = parse_object_id(problem_id)
        if oid:
            query["problem_id"] = oid
    if verdict and verdict.strip().lower() in {
        "accepted",
        "wrong_answer",
        "compile_error",
        "runtime_error",
        "timeout",
        "memory_limit",
        "infra_error",
        "queued",
    }:
        v = verdict.strip().lower()
        if v == "queued":
            query["status"] = {"$in": ["queued", "grading"]}
        else:
            query["verdict"] = v
    docs = list(
        db.submissions.find(query, {"source": 0})
        .sort("received_at", -1)
        .limit(min(100, max(1, limit)))
    )
    prob_ids = list({d["problem_id"] for d in docs if d.get("problem_id")})
    title_map: dict[Any, str] = {}
    if prob_ids:
        missing_ids = []
        if has_app_context() and not current_app.config.get("TESTING"):
            from backend.services.problem_service import get_public_problems_catalog
            cat = get_public_problems_catalog(db)
            if cat is not None:
                cat_titles = {it["id"]: it["title"] for it in cat[0]}
                for pid in prob_ids:
                    t = cat_titles.get(str(pid))
                    if t:
                        title_map[pid] = t
                    else:
                        missing_ids.append(pid)
            else:
                missing_ids = prob_ids
        else:
            missing_ids = prob_ids
        if missing_ids:
            for p in db.problems.find({"_id": {"$in": missing_ids}}, {"title": 1}):
                title_map[p["_id"]] = p["title"]
    items = []
    for d in docs:
        entry = serialize_submission(d, include_source=False)
        entry["problem_title"] = title_map.get(d.get("problem_id"), "Problem")
        items.append(entry)
    return items


def _invalidate_student_dashboard_cache(user_id: Any) -> None:
    if not user_id:
        return
    try:
        get_redis().delete(redis_key("cache", "dash_student", str(user_id)))
    except Exception:
        pass


def _invalidate_leaderboard_cache() -> None:
    try:
        from flask import current_app
        from backend.cache_utils import cache_delete
        ns = current_app.config.get("REDIS_NAMESPACE", "synqora")
        db_name = current_app.config.get("MONGO_DB", "synqora")
        cache_delete(f"pub:{ns}:{db_name}:leaderboard")
    except Exception:
        pass
    try:
        get_redis().delete(redis_key("cache", "public_leaderboard"))
    except Exception:
        pass


def process_grading_job(
    db,
    job_key: str,
    worker_name: str,
    lease_seconds: int = 60,
    runner: RunnerAdapter | OnlineCompilerAdapter | None = None,
) -> str:
    """Claim and execute a queued practice run or hidden-case submission job."""
    job = claim_job_lease(db, job_key, worker_name, lease_seconds=lease_seconds)
    if not job:
        return "skipped"

    owns_runner = runner is None
    if runner is None:
        runner = _get_runner()

    kind = job["kind"]
    ref_oid = parse_object_id(job["ref_id"])
    now = utcnow()

    try:
        if kind == "practice_run":
            run_doc = db.runs.find_one({"_id": ref_oid})
            if not run_doc:
                mark_job_done(db, job_key)
                return "missing"
            db.runs.update_one({"_id": ref_oid}, {"$set": {"status": "running"}})
            try:
                prob_spec = None
                prob_mode = "auto"
                if run_doc.get("problem_id"):
                    p_meta = db.problems.find_one(
                        {"_id": run_doc["problem_id"]},
                        {"function_spec": 1, "execution_mode": 1},
                    )
                    prob_spec = p_meta.get("function_spec") if p_meta else None
                    prob_mode = p_meta.get("execution_mode", "auto") if p_meta else "auto"
                exec_source = wrap_source_for_execution(
                    run_doc["language"],
                    run_doc["source"],
                    prob_spec,
                    execution_mode=prob_mode,
                )
                res = runner.execute(
                    language=run_doc["language"],
                    source_code=exec_source,
                    stdin=run_doc.get("stdin", ""),
                    time_limit_ms=int(run_doc.get("time_limit_ms", 2000)),
                    memory_limit_mb=int(run_doc.get("memory_limit_mb", 128)),
                )
                db.runs.update_one(
                    {"_id": ref_oid},
                    {
                        "$set": {
                            "status": "completed",
                            "outcome": res["outcome"],
                            "stdout": res["stdout"],
                            "stderr": res["stderr"],
                            "compile_output": res["compile_output"],
                            "message": res["message"],
                            "runtime_ms": res["runtime_ms"],
                            "memory_kb": res["memory_kb"],
                            "completed_at": utcnow(),
                        }
                    },
                )
                mark_job_done(db, job_key)
                return "done"
            except (RunnerPermanentError, RunnerLanguageError) as exc:
                mark_job_retry_or_fail(db, job, str(exc), force_fail=True)
                db.runs.update_one(
                    {"_id": ref_oid},
                    {
                        "$set": {
                            "status": "failed",
                            "outcome": "infra_error",
                            "message": str(exc),
                            "completed_at": utcnow(),
                        }
                    },
                )
                return "failed"
            except RunnerUnavailableError as exc:
                outcome = mark_job_retry_or_fail(db, job, str(exc))
                if outcome == "retry":
                    db.runs.update_one(
                        {"_id": ref_oid},
                        {"$set": {"status": "queued", "message": "Runner temporarily busy; retrying…"}},
                    )
                else:
                    db.runs.update_one(
                        {"_id": ref_oid},
                        {
                            "$set": {
                                "status": "failed",
                                "outcome": "infra_error",
                                "message": str(exc),
                                "completed_at": utcnow(),
                            }
                        },
                    )
                return outcome
            except Exception as exc:
                logger.warning("Unexpected error executing run %s (%s)", ref_oid, exc.__class__.__name__)
                outcome = mark_job_retry_or_fail(db, job, f"unexpected:{exc.__class__.__name__}")
                if outcome == "retry":
                    db.runs.update_one({"_id": ref_oid}, {"$set": {"status": "queued"}})
                else:
                    db.runs.update_one(
                        {"_id": ref_oid},
                        {
                            "$set": {
                                "status": "failed",
                                "outcome": "infra_error",
                                "message": "Execution service encountered an unexpected error.",
                                "completed_at": utcnow(),
                            }
                        },
                    )
                return outcome

        elif kind == "submission":
            sub_doc = db.submissions.find_one({"_id": ref_oid})
            if not sub_doc:
                mark_job_done(db, job_key)
                return "missing"
            db.submissions.update_one({"_id": ref_oid}, {"$set": {"status": "grading"}})

            version_doc = db.problem_versions.find_one({"_id": sub_doc["problem_version_id"]})
            if not version_doc:
                db.submissions.update_one(
                    {"_id": ref_oid},
                    {
                        "$set": {
                            "status": "infra_error",
                            "verdict": "infra_error",
                            "error_summary": "Problem version unavailable.",
                            "infra_error": True,
                            "graded_at": now,
                        }
                    },
                )
                mark_job_done(db, job_key)
                return "failed"

            hidden_cases = list(
                db.problem_hidden_cases.find(
                    {
                        "problem_id": sub_doc["problem_id"],
                        "version_number": version_doc["version_number"],
                    },
                    {"case_index": 1, "input": 1, "expected_output": 1, "_id": 0},
                ).sort("case_index", 1)
            )
            last_renew = [time.monotonic()]

            def _maybe_renew(_idx: int, _tot: int) -> None:
                now_mono = time.monotonic()
                if now_mono - last_renew[0] >= 20.0:
                    last_renew[0] = now_mono
                    renew_job_lease(db, job_key, worker_name, lease_seconds=lease_seconds)

            if has_app_context():
                concurrency = int(
                    current_app.config.get(
                        "RUNNER_SUBMIT_CONCURRENCY",
                        1 if current_app.config.get("TESTING") else 4,
                    )
                )
            else:
                concurrency = 1
            try:
                exec_source = wrap_source_for_execution(
                    sub_doc["language"],
                    sub_doc["source"],
                    version_doc.get("function_spec"),
                    execution_mode=version_doc.get("execution_mode", "auto"),
                )
                graded = grade_against_cases(
                    runner=runner,
                    language=sub_doc["language"],
                    source_code=exec_source,
                    hidden_cases=hidden_cases,
                    time_limit_ms=int(version_doc.get("time_limit_ms", 1000)),
                    memory_limit_mb=int(version_doc.get("memory_limit_mb", 128)),
                    checker_mode=version_doc.get("checker_mode", "exact"),
                    checker_config=version_doc.get("checker_config"),
                    on_progress=_maybe_renew,
                    max_concurrency=concurrency,
                    idempotency_key=f"synqora-sub-{ref_oid}",
                )
            except Exception as exc:
                logger.warning("Unexpected error grading submission %s (%s)", ref_oid, exc.__class__.__name__)
                action = mark_job_retry_or_fail(db, job, f"unexpected:{exc.__class__.__name__}")
                if action == "retry":
                    db.submissions.update_one({"_id": ref_oid}, {"$set": {"status": "queued"}})
                    return "retry"
                db.submissions.update_one(
                    {"_id": ref_oid},
                    {
                        "$set": {
                            "status": "infra_error",
                            "verdict": "infra_error",
                            "error_summary": "Grading service encountered an unexpected error.",
                            "infra_error": True,
                            "graded_at": utcnow(),
                        }
                    },
                )
                return "failed"

            if graded["infra_error"]:
                action = mark_job_retry_or_fail(
                    db,
                    job,
                    graded["error_summary"] or "runner_error",
                    force_fail=bool(graded.get("permanent_error", False)),
                )
                if action == "retry":
                    db.submissions.update_one({"_id": ref_oid}, {"$set": {"status": "queued"}})
                    return "retry"
                # Do not count infrastructure fault as a wrong answer.
                db.submissions.update_one(
                    {"_id": ref_oid},
                    {
                        "$set": {
                            "status": "infra_error",
                            "verdict": "infra_error",
                            "passed_count": graded["passed_count"],
                            "total_count": graded["total_count"],
                            "case_outcomes": graded["case_outcomes"],
                            "error_summary": graded["error_summary"],
                            "infra_error": True,
                            "graded_at": utcnow(),
                        }
                    },
                )
                return "failed"

            db.submissions.update_one(
                {"_id": ref_oid},
                {
                    "$set": {
                        "status": "graded",
                        "verdict": graded["verdict"],
                        "passed_count": graded["passed_count"],
                        "total_count": graded["total_count"],
                        "case_outcomes": graded["case_outcomes"],
                        "error_summary": graded["error_summary"],
                        "infra_error": False,
                        "graded_at": utcnow(),
                    }
                },
            )
            if sub_doc.get("scope", "practice") == "practice":
                _invalidate_student_dashboard_cache(sub_doc.get("user_id"))
                if graded["verdict"] == "accepted":
                    _invalidate_leaderboard_cache()
            mark_job_done(db, job_key)
            return "done"

        mark_job_done(db, job_key)
        return "ignored"
    finally:
        if owns_runner and hasattr(runner, "close"):
            runner.close()
