"""Timed exam lifecycle, strict mode enforcement, heartbeats, and conditional atomic finalization."""

from __future__ import annotations

import hashlib
from datetime import timedelta, timezone
from typing import Any

from flask import current_app
from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db, get_redis
from backend.security import constant_time_eq, iso_utc, parse_object_id, utcnow
from backend.services.audit_service import log_audit
from backend.services.problem_service import SUPPORTED_LANGUAGES
from backend.services.queue_service import enqueue_job
from backend.services.test_service import can_manage_test

HEARTBEAT_FLAG_SECONDS = 15
HEARTBEAT_FINALIZE_SECONDS = 60


def _ensure_utc(dt):
    if dt is None:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _session_binding_hash(session_doc: dict[str, Any] | None) -> str:
    if not session_doc:
        return ""
    return hashlib.sha256(str(session_doc.get("token_hash", "")).encode("utf-8")).hexdigest()


def start_test(actor: dict[str, Any] | None, test_id: str, scheduled: bool = False) -> tuple[dict[str, Any], int]:
    """One owner-authorized (or idempotent scheduled) transition waiting -> running with shared UTC deadline."""
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404
    if not scheduled and not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    now = utcnow()
    deadline = now + timedelta(minutes=int(test_doc.get("duration_minutes", 60)))
    updated = db.tests.find_one_and_update(
        {"_id": oid, "state": "waiting"},
        {
            "$set": {
                "state": "running",
                "started_at": now,
                "deadline_at": deadline,
                "updated_at": now,
            }
        },
        return_document=True,
    )
    if updated is None:
        # Idempotent if already running
        cur = db.tests.find_one({"_id": oid})
        if cur and cur.get("state") == "running":
            return {
                "test_id": str(oid),
                "state": "running",
                "started_at": iso_utc(cur.get("started_at")),
                "deadline_at": iso_utc(cur.get("deadline_at")),
                "already_started": True,
            }, 200
        return {"error": f"Test cannot be started from state '{cur.get('state') if cur else 'unknown'}'."}, 409

    log_audit(
        db,
        actor["_id"] if actor else None,
        "test.started_scheduled" if scheduled else "test.started",
        "test",
        oid,
        {"deadline_at": iso_utc(deadline)},
        actor_role=actor["role"] if actor else "system",
    )
    return {
        "test_id": str(oid),
        "state": "running",
        "started_at": iso_utc(now),
        "deadline_at": iso_utc(deadline),
        "already_started": False,
    }, 200


def cancel_test(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403
    if test_doc.get("state") in {"completed", "cancelled"}:
        return {"error": "Test is already finished."}, 409

    now = utcnow()
    db.tests.update_one(
        {"_id": oid},
        {"$set": {"state": "cancelled", "locked": True, "ended_at": now, "updated_at": now}, "$unset": {"active_join_code": ""}},
    )
    # Finalize any open attempts cleanly
    open_attempts = list(db.test_attempts.find({"test_id": oid, "state": "active"}))
    for att in open_attempts:
        finalize_attempt(db, att["_id"], reason="test_cancelled", actor_id=actor["_id"])
    log_audit(db, actor["_id"], "test.cancelled", "test", oid, {}, actor_role=actor["role"])
    return {"test_id": str(oid), "state": "cancelled"}, 200


def get_exam_status(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    """Authenticated waiting-room & active-exam polling endpoint returning authoritative server UTC time."""
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404

    is_host = can_manage_test(actor, test_doc)
    mem = db.test_memberships.find_one({"test_id": oid, "user_id": actor["_id"], "status": "active"})
    if not is_host and not mem:
        return {"error": "Forbidden."}, 403

    now = utcnow()
    deadline = _ensure_utc(test_doc.get("deadline_at"))
    remaining_s = max(0, int((deadline - now).total_seconds())) if deadline and test_doc.get("state") == "running" else None

    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})
    payload = {
        "test_id": str(oid),
        "title": test_doc["title"],
        "state": test_doc["state"],
        "server_time": iso_utc(now),
        "started_at": iso_utc(test_doc.get("started_at")),
        "deadline_at": iso_utc(deadline),
        "remaining_seconds": remaining_s,
        "duration_minutes": int(test_doc.get("duration_minutes", 60)),
        "strict_mode": True,
        "scoring_mode": test_doc.get("scoring_mode", "partial"),
        "rules_accepted": bool(mem and mem.get("rules_accepted_at")),
        "attempt_state": attempt.get("state") if attempt else None,
        "attempt_id": str(attempt["_id"]) if attempt else None,
        "finalize_reason": attempt.get("finalize_reason") if attempt else None,
    }
    if test_doc.get("state") == "running":
        payload["question_count"] = len(test_doc.get("questions", []))
    return payload, 200


def accept_rules(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    updated = db.test_memberships.find_one_and_update(
        {"test_id": oid, "user_id": actor["_id"], "status": "active"},
        {"$set": {"rules_accepted_at": utcnow()}},
        return_document=True,
    )
    if not updated:
        return {"error": "Join this test before accepting rules."}, 403
    return {"accepted": True, "rules_accepted_at": iso_utc(updated.get("rules_accepted_at"))}, 200


def start_or_resume_attempt(actor: dict[str, Any], session_doc: dict[str, Any], test_id: str, fullscreen_supported: bool = True) -> tuple[dict[str, Any], int]:
    """Create or resume one student attempt bound to a single active session."""
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404

    mem = db.test_memberships.find_one({"test_id": oid, "user_id": actor["_id"], "status": "active"})
    if not mem:
        return {"error": "You are not enrolled in this test room."}, 403
    if not mem.get("rules_accepted_at"):
        return {"error": "Accept the strict-mode examination rules before starting."}, 400
    if test_doc.get("state") != "running":
        return {"error": "The exam has not started yet or has already ended."}, 409

    now = utcnow()
    deadline = _ensure_utc(test_doc.get("deadline_at"))
    if deadline and now >= deadline:
        return {"error": "The exam deadline has already passed."}, 403

    bind_hash = _session_binding_hash(session_doc)
    existing = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})

    if existing:
        if existing.get("state") != "active":
            return {
                "error": "Your attempt has already been finalized.",
                "code": "attempt_finalized",
                "attempt": _serialize_attempt(existing, test_doc, db),
                "receipt": existing.get("receipt"),
            }, 409
        # Strict single-session policy: refuse a second editor/session on reload.
        if existing.get("session_binding_hash") and not constant_time_eq(existing["session_binding_hash"], bind_hash):
            return {
                "error": "This attempt is already bound to another active session. A second editor cannot be opened.",
                "code": "session_conflict",
            }, 409
        db.test_attempts.update_one(
            {"_id": existing["_id"]},
            {"$set": {"last_heartbeat_at": now, "updated_at": now}},
        )
        return {"attempt": _serialize_attempt(existing, test_doc, db), "resumed": True}, 200

    # First attempt (or replacement number after audited faculty grant)
    prev_count = db.test_attempts.count_documents({"test_id": oid, "user_id": actor["_id"]})
    attempt_doc = {
        "test_id": oid,
        "user_id": actor["_id"],
        "attempt_number": prev_count + 1,
        "is_current": True,
        "state": "active",
        "session_binding_hash": bind_hash,
        "fullscreen_supported": bool(fullscreen_supported),
        "started_at": now,
        "deadline_at": deadline,
        "last_heartbeat_at": now,
        "disconnect_flagged": False,
        "blur_count": 0,
        "answers": {},
        "finalize_reason": None,
        "finalized_at": None,
        "elapsed_server_seconds": None,
        "receipt": None,
        "created_at": now,
        "updated_at": now,
    }
    try:
        res = db.test_attempts.insert_one(attempt_doc)
        attempt_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        existing = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})
        if existing:
            if existing.get("state") != "active":
                return {
                    "error": "Your attempt has already been finalized.",
                    "code": "attempt_finalized",
                    "attempt": _serialize_attempt(existing, test_doc, db),
                    "receipt": existing.get("receipt"),
                }, 409
            if existing.get("session_binding_hash") and not constant_time_eq(existing["session_binding_hash"], bind_hash):
                return {
                    "error": "This attempt is already bound to another active session. A second editor cannot be opened.",
                    "code": "session_conflict",
                }, 409
            return {"attempt": _serialize_attempt(existing, test_doc, db), "resumed": True}, 200
        raise

    db.exam_events.insert_one(
        {
            "test_id": oid,
            "attempt_id": attempt_doc["_id"],
            "user_id": actor["_id"],
            "event_type": "attempt_started",
            "detail": f"fullscreen_supported={bool(fullscreen_supported)}",
            "created_at": now,
        }
    )
    return {"attempt": _serialize_attempt(attempt_doc, test_doc, db), "resumed": False}, 201


def _serialize_attempt(attempt_doc: dict[str, Any], test_doc: dict[str, Any], db) -> dict[str, Any]:
    """Return attempt with question snapshots (NEVER hidden test cases)."""
    questions_out = []
    for q in test_doc.get("questions", []):
        ver = db.problem_versions.find_one({"_id": q["version_id"]})
        if not ver:
            continue
        ans = (attempt_doc.get("answers") or {}).get(str(q["problem_id"])) or {}
        questions_out.append(
            {
                "problem_id": str(q["problem_id"]),
                "version_id": str(q["version_id"]),
                "version_number": int(q["version_number"]),
                "title": ver["title"],
                "topic": ver.get("topic", ""),
                "difficulty": ver.get("difficulty", "easy"),
                "marks": float(q.get("marks", 0)),
                "statement": ver["statement"],
                "input_format": ver["input_format"],
                "output_format": ver["output_format"],
                "constraints": ver.get("constraints", ""),
                "allowed_languages": ver.get("allowed_languages", list(SUPPORTED_LANGUAGES)),
                "time_limit_ms": ver.get("time_limit_ms", 1000),
                "memory_limit_mb": ver.get("memory_limit_mb", 128),
                "sample_cases": ver.get("sample_cases", []),
                "saved_answer": {
                    "language": ans.get("language", ver.get("allowed_languages", ["python"])[0]),
                    "source": ans.get("source", ""),
                    "revision": int(ans.get("revision", 0)),
                    "updated_at": iso_utc(ans.get("updated_at")),
                },
            }
        )
    now = utcnow()
    deadline = _ensure_utc(attempt_doc.get("deadline_at") or test_doc.get("deadline_at"))
    return {
        "id": str(attempt_doc["_id"]),
        "test_id": str(test_doc["_id"]),
        "test_title": test_doc["title"],
        "attempt_number": int(attempt_doc.get("attempt_number", 1)),
        "state": attempt_doc["state"],
        "server_time": iso_utc(now),
        "started_at": iso_utc(attempt_doc.get("started_at")),
        "deadline_at": iso_utc(deadline),
        "remaining_seconds": max(0, int((deadline - now).total_seconds())) if deadline else 0,
        "scoring_mode": test_doc.get("scoring_mode", "partial"),
        "strict_mode": True,
        "disconnect_flagged": bool(attempt_doc.get("disconnect_flagged", False)),
        "blur_count": int(attempt_doc.get("blur_count", 0)),
        "finalize_reason": attempt_doc.get("finalize_reason"),
        "finalized_at": iso_utc(attempt_doc.get("finalized_at")),
        "receipt": attempt_doc.get("receipt"),
        "questions": questions_out,
    }


def save_exam_answer(actor: dict[str, Any], session_doc: dict[str, Any], test_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Save an exam answer with server-clock, active-state, session-binding, and revision checks."""
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})
    if not attempt:
        return {"error": "No active attempt found."}, 404

    if attempt.get("state") != "active":
        return {"error": "Attempt is finalized. Further edits are rejected.", "code": "attempt_finalized"}, 409

    now = utcnow()
    deadline = _ensure_utc(attempt.get("deadline_at"))
    if deadline and now > deadline:
        finalize_attempt(db, attempt["_id"], reason="time_expired", actor_id=actor["_id"])
        return {"error": "Time expired. Attempt has been finalized.", "code": "time_expired"}, 409

    bind_hash = _session_binding_hash(session_doc)
    if attempt.get("session_binding_hash") and not constant_time_eq(attempt["session_binding_hash"], bind_hash):
        return {"error": "Session conflict. Use the original browser session.", "code": "session_conflict"}, 409

    problem_id = str(payload.get("problem_id") or "").strip()
    test_doc = db.tests.find_one({"_id": oid})
    valid_q_ids = {str(q["problem_id"]) for q in (test_doc.get("questions", []) if test_doc else [])}
    if problem_id not in valid_q_ids:
        return {"error": "Question does not belong to this test."}, 400

    language = str(payload.get("language") or "").strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        return {"error": "Unsupported language."}, 400

    source = payload.get("source")
    if not isinstance(source, str):
        return {"error": "source must be a string."}, 400
    max_bytes = int(current_app.config.get("MAX_SOURCE_BYTES", 65536))
    if len(source.encode("utf-8")) > max_bytes:
        return {"error": "Source exceeds maximum allowed size."}, 413

    try:
        base_revision = int(payload.get("base_revision", 0))
    except (TypeError, ValueError):
        return {"error": "base_revision must be an integer."}, 400

    rev_field = f"answers.{problem_id}.revision"
    query: dict[str, Any] = {
        "_id": attempt["_id"],
        "state": "active",
    }
    if base_revision == 0:
        query["$or"] = [{rev_field: {"$exists": False}}, {rev_field: 0}]
    else:
        query[rev_field] = base_revision

    updated = db.test_attempts.find_one_and_update(
        query,
        {
            "$set": {
                f"answers.{problem_id}.language": language,
                f"answers.{problem_id}.source": source,
                f"answers.{problem_id}.updated_at": now,
                "last_heartbeat_at": now,
                "updated_at": now,
            },
            "$inc": {rev_field: 1},
        },
        return_document=True,
    )
    if updated is None:
        cur = db.test_attempts.find_one({"_id": attempt["_id"]})
        if not cur or cur.get("state") != "active":
            return {"error": "Attempt was finalized before this save arrived.", "code": "attempt_finalized"}, 409
        cur_ans = (cur.get("answers") or {}).get(problem_id) or {}
        return {
            "error": "Stale answer revision rejected.",
            "code": "stale_revision",
            "current_revision": int(cur_ans.get("revision", 0)),
        }, 409

    saved = updated["answers"][problem_id]
    return {
        "saved": {
            "problem_id": problem_id,
            "language": saved["language"],
            "revision": int(saved["revision"]),
            "saved_at": iso_utc(saved["updated_at"]),
            "server_time": iso_utc(now),
        }
    }, 200


def record_heartbeat(actor: dict[str, Any], session_doc: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})
    if not attempt:
        return {"error": "Attempt not found."}, 404
    now = utcnow()
    if attempt.get("state") != "active":
        return {"state": attempt["state"], "finalize_reason": attempt.get("finalize_reason"), "server_time": iso_utc(now)}, 200

    deadline = _ensure_utc(attempt.get("deadline_at"))
    if deadline and now >= deadline:
        finalize_attempt(db, attempt["_id"], reason="time_expired", actor_id=actor["_id"])
        return {"state": "finalizing", "finalize_reason": "time_expired", "server_time": iso_utc(now)}, 200

    bind_hash = _session_binding_hash(session_doc)
    if attempt.get("session_binding_hash") and not constant_time_eq(attempt["session_binding_hash"], bind_hash):
        return {"error": "Session conflict.", "code": "session_conflict"}, 409

    db.test_attempts.update_one(
        {"_id": attempt["_id"], "state": "active"},
        {"$set": {"last_heartbeat_at": now, "disconnect_flagged": False, "updated_at": now}},
    )
    return {
        "state": "active",
        "server_time": iso_utc(now),
        "remaining_seconds": max(0, int((deadline - now).total_seconds())) if deadline else 0,
    }, 200


def record_strict_event(actor: dict[str, Any], test_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Handle strict-mode browser events (idempotent keepalive endpoint).

    - visibility_hidden & fullscreen_exit -> immediately finalize via atomic conditional update.
    - window_blur -> ambiguous; log for review without ending the attempt.
    """
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": actor["_id"], "is_current": True})
    if not attempt:
        return {"error": "Attempt not found."}, 404

    event_type = str(payload.get("event_type") or "").strip().lower()
    allowed_events = {"visibility_hidden", "fullscreen_exit", "window_blur", "clipboard_blocked"}
    if event_type not in allowed_events:
        return {"error": "Unsupported event_type."}, 400

    now = utcnow()
    detail = str(payload.get("detail") or "")[:200]
    db.exam_events.insert_one(
        {
            "test_id": oid,
            "attempt_id": attempt["_id"],
            "user_id": actor["_id"],
            "event_type": event_type,
            "detail": detail,
            "created_at": now,
        }
    )

    if event_type in {"visibility_hidden", "fullscreen_exit"}:
        result = finalize_attempt(db, attempt["_id"], reason=event_type, actor_id=actor["_id"])
        return {
            "event_recorded": True,
            "finalized": True,
            "finalize_reason": result["finalize_reason"],
            "won_transition": result["won_transition"],
            "receipt": result["receipt"],
        }, 200

    if event_type == "window_blur":
        db.test_attempts.update_one({"_id": attempt["_id"]}, {"$inc": {"blur_count": 1}})

    return {"event_recorded": True, "finalized": False}, 200


def finalize_attempt(db, attempt_id, reason: str, actor_id=None, redis_client=None, namespace: str | None = None, stream_name: str | None = None) -> dict[str, Any]:
    """Single atomic conditional active -> finalizing transition so exactly ONE reason wins."""
    now = utcnow()
    oid = parse_object_id(attempt_id)
    existing = db.test_attempts.find_one({"_id": oid})
    if not existing:
        raise ValueError("Attempt not found.")

    started_at = _ensure_utc(existing.get("started_at")) or now
    deadline_at = _ensure_utc(existing.get("deadline_at"))
    effective_end = min(now, deadline_at) if deadline_at else now
    elapsed_seconds = max(0, int((effective_end - started_at).total_seconds()))

    receipt_preview = {
        "attempt_id": str(existing["_id"]),
        "test_id": str(existing["test_id"]),
        "reason": reason,
        "finalized_at": iso_utc(now),
        "elapsed_server_seconds": elapsed_seconds,
        "saved_questions": len([k for k, v in (existing.get("answers") or {}).items() if (v or {}).get("source", "").strip()]),
    }

    updated = db.test_attempts.find_one_and_update(
        {"_id": oid, "state": "active"},
        {
            "$set": {
                "state": "finalizing",
                "finalize_reason": reason,
                "finalized_at": now,
                "elapsed_server_seconds": elapsed_seconds,
                "frozen_answers": existing.get("answers") or {},
                "receipt": receipt_preview,
                "updated_at": now,
            }
        },
        return_document=True,
    )

    if updated is None:
        # Another reason already won the race (e.g., expiry vs tab switch vs manual finish).
        cur = db.test_attempts.find_one({"_id": oid})
        return {
            "won_transition": False,
            "state": cur.get("state"),
            "finalize_reason": cur.get("finalize_reason"),
            "receipt": cur.get("receipt"),
        }

    # Log event for host visibility
    db.exam_events.insert_one(
        {
            "test_id": updated["test_id"],
            "attempt_id": updated["_id"],
            "user_id": updated["user_id"],
            "event_type": "attempt_finalized",
            "detail": f"reason={reason}",
            "created_at": now,
        }
    )

    # Queue grading for the latest eligible frozen answer per problem in the test.
    test_doc = db.tests.find_one({"_id": updated["test_id"]})
    if test_doc:
        rc = redis_client
        ns = namespace
        sn = stream_name
        if rc is None:
            try:
                rc = get_redis()
                ns = current_app.config["REDIS_NAMESPACE"]
                sn = current_app.config["WORKER_STREAM_NAME"]
            except Exception:
                rc = None

        frozen = updated.get("frozen_answers") or {}
        for q in test_doc.get("questions", []):
            pid_str = str(q["problem_id"])
            ans = frozen.get(pid_str) or {}
            source = ans.get("source", "")
            language = ans.get("language", "python")
            if not isinstance(source, str) or not source.strip():
                # Missing answer receives zero with no runner job needed.
                continue
            job_key = f"exam:{updated['_id']}:{pid_str}"
            sub_doc = {
                "user_id": updated["user_id"],
                "client_request_id": job_key,
                "job_key": job_key,
                "scope": "exam",
                "test_id": updated["test_id"],
                "attempt_id": updated["_id"],
                "problem_id": q["problem_id"],
                "problem_version_id": q["version_id"],
                "version_number": int(q["version_number"]),
                "language": language,
                "source": source,
                "status": "queued",
                "verdict": None,
                "passed_count": 0,
                "total_count": 0,
                "case_outcomes": [],
                "error_summary": "",
                "infra_error": False,
                "received_at": now,
                "created_at": now,
                "graded_at": None,
            }
            try:
                res = db.submissions.insert_one(sub_doc)
                sub_id = str(res.inserted_id)
            except DuplicateKeyError:
                existing_sub = db.submissions.find_one({"job_key": job_key})
                sub_id = str(existing_sub["_id"]) if existing_sub else None
            if sub_id and rc is not None and ns and sn:
                enqueue_job(
                    db=db,
                    redis_client=rc,
                    namespace=ns,
                    stream_name=sn,
                    job_key=job_key,
                    kind="submission",
                    ref_id=sub_id,
                    max_retries=3,
                )

    db.test_attempts.update_one({"_id": oid}, {"$set": {"state": "finalized", "updated_at": utcnow()}})
    return {
        "won_transition": True,
        "state": "finalized",
        "finalize_reason": reason,
        "receipt": receipt_preview,
    }


def get_host_live_monitor(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    now = utcnow()
    deadline = _ensure_utc(test_doc.get("deadline_at"))
    attempts = list(db.test_attempts.find({"test_id": oid, "is_current": True}))
    user_ids = [a["user_id"] for a in attempts]
    users_map = {u["_id"]: u for u in db.users.find({"_id": {"$in": user_ids}})}

    attempted_count = len(attempts)
    submitted_count = sum(1 for a in attempts if a.get("state") in {"finalizing", "finalized"})
    active_count = 0
    flagged_count = 0
    rows = []
    for a in attempts:
        hb = _ensure_utc(a.get("last_heartbeat_at"))
        hb_age = int((now - hb).total_seconds()) if hb else None
        flagged = a.get("state") == "active" and hb_age is not None and hb_age >= HEARTBEAT_FLAG_SECONDS
        if a.get("state") == "active":
            active_count += 1
        if flagged:
            flagged_count += 1
        u = users_map.get(a["user_id"]) or {}
        rows.append(
            {
                "attempt_id": str(a["_id"]),
                "user_id": str(a["user_id"]),
                "name": u.get("full_name") or u.get("username") or "Unknown",
                "state": a["state"],
                "finalize_reason": a.get("finalize_reason"),
                "heartbeat_age_seconds": hb_age,
                "disconnect_flagged": flagged,
                "blur_count": int(a.get("blur_count", 0)),
                "saved_questions": len([k for k, v in (a.get("answers") or {}).items() if (v or {}).get("source", "").strip()]),
            }
        )

    events = list(db.exam_events.find({"test_id": oid}).sort("created_at", -1).limit(50))
    return {
        "test_id": str(oid),
        "state": test_doc["state"],
        "server_time": iso_utc(now),
        "deadline_at": iso_utc(deadline),
        "remaining_seconds": max(0, int((deadline - now).total_seconds())) if deadline and test_doc.get("state") == "running" else 0,
        "joined_count": int(test_doc.get("joined_count", 0)),
        "attempted_count": attempted_count,
        "active_count": active_count,
        "submitted_count": submitted_count,
        "flagged_count": flagged_count,
        "participants": rows,
        "recent_events": [
            {
                "id": str(e["_id"]),
                "user_id": str(e["user_id"]),
                "attempt_id": str(e["attempt_id"]),
                "event_type": e["event_type"],
                "detail": e.get("detail", ""),
                "created_at": iso_utc(e.get("created_at")),
            }
            for e in events
        ],
    }, 200


def grant_replacement_attempt(actor: dict[str, Any], test_id: str, attempt_id: str, reason: str) -> tuple[dict[str, Any], int]:
    """Audited replacement attempt authorized by faculty owner or admin after review (no automatic retry)."""
    tid = parse_object_id(test_id)
    aid = parse_object_id(attempt_id)
    if tid is None or aid is None:
        return {"error": "Invalid ID."}, 400
    clean_reason = str(reason or "").strip()[:300]
    if len(clean_reason) < 5:
        return {"error": "Provide a review reason (at least 5 characters) to authorize a replacement attempt."}, 400

    db = get_db()
    test_doc = db.tests.find_one({"_id": tid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403
    if test_doc.get("state") != "running":
        return {"error": "Replacement attempts can only be granted while the test is running."}, 409

    old_att = db.test_attempts.find_one({"_id": aid, "test_id": tid, "is_current": True})
    if not old_att or old_att.get("state") == "active":
        return {"error": "Only a finalized current attempt may be replaced after review."}, 400

    db.test_attempts.update_one(
        {"_id": aid},
        {"$set": {"is_current": False, "replaced_at": utcnow(), "replaced_by": str(actor["_id"]), "replacement_reason": clean_reason}},
    )
    log_audit(
        db,
        actor["_id"],
        "exam.replacement_granted",
        "attempt",
        aid,
        {"test_id": str(tid), "student_id": str(old_att["user_id"]), "reason": clean_reason},
        actor_role=actor["role"],
    )
    return {"granted": True, "previous_attempt_id": str(aid)}, 200


def run_exam_sweeps(db, redis_client=None, namespace: str | None = None, stream_name: str | None = None) -> dict[str, int]:
    """Worker background sweep: scheduled starts, overdue attempts, and >60s heartbeat disconnects."""
    now = utcnow()
    stats = {"scheduled_started": 0, "overdue_finalized": 0, "disconnected_finalized": 0, "flagged": 0}

    # 1. Scheduled start check
    due_tests = list(
        db.tests.find({"state": "waiting", "scheduled_start_at": {"$lte": now, "$ne": None}})
    )
    for t in due_tests:
        deadline = now + timedelta(minutes=int(t.get("duration_minutes", 60)))
        upd = db.tests.find_one_and_update(
            {"_id": t["_id"], "state": "waiting"},
            {"$set": {"state": "running", "started_at": now, "deadline_at": deadline, "updated_at": now}},
        )
        if upd:
            stats["scheduled_started"] += 1

    # 2. Overdue active attempts past deadline
    overdue = list(db.test_attempts.find({"state": "active", "deadline_at": {"$lte": now}}))
    for att in overdue:
        res = finalize_attempt(db, att["_id"], reason="time_expired", redis_client=redis_client, namespace=namespace, stream_name=stream_name)
        if res["won_transition"]:
            stats["overdue_finalized"] += 1

    # 3. Disconnect flagging (>15s) and finalization (>60s)
    flag_cutoff = now - timedelta(seconds=HEARTBEAT_FLAG_SECONDS)
    kill_cutoff = now - timedelta(seconds=HEARTBEAT_FINALIZE_SECONDS)

    stats["flagged"] = db.test_attempts.update_many(
        {"state": "active", "last_heartbeat_at": {"$lte": flag_cutoff}, "disconnect_flagged": {"$ne": True}},
        {"$set": {"disconnect_flagged": True}},
    ).modified_count

    stale_hb = list(db.test_attempts.find({"state": "active", "last_heartbeat_at": {"$lte": kill_cutoff}}))
    for att in stale_hb:
        res = finalize_attempt(
            db, att["_id"], reason="disconnect_timeout", redis_client=redis_client, namespace=namespace, stream_name=stream_name
        )
        if res["won_transition"]:
            stats["disconnected_finalized"] += 1

    return stats
