"""Authenticated draft persistence with strict revision checks and blank defaults."""

from __future__ import annotations

from typing import Any

from flask import current_app

from backend.extensions import get_db
from backend.security import iso_utc, parse_object_id, utcnow
from backend.services.problem_service import SUPPORTED_LANGUAGES


def _validate_context(context_type: str, context_id: str, problem_id: str, language: str) -> tuple[dict[str, Any] | None, str | None]:
    ctype = str(context_type or "practice").strip().lower()
    if ctype not in {"practice", "exam"}:
        return None, "context_type must be practice or exam."
    cid = str(context_id or ("global" if ctype == "practice" else "")).strip()[:64]
    if not cid:
        return None, "context_id is required for exam drafts."
    pid = parse_object_id(problem_id)
    if pid is None:
        return None, "Invalid problem_id."
    lang = str(language or "").strip().lower()
    if lang not in SUPPORTED_LANGUAGES:
        return None, "language must be one of c, cpp, java, python."
    return {"context_type": ctype, "context_id": cid, "problem_id": pid, "language": lang}, None


def get_draft(user: dict[str, Any], context_type: str, context_id: str, problem_id: str, language: str) -> tuple[dict[str, Any], int]:
    ctx, err = _validate_context(context_type, context_id, problem_id, language)
    if err:
        return {"error": err}, 400
    db = get_db()
    # Confirm user may access problem in practice context (prevents probing private drafts).
    if ctx["context_type"] == "practice":
        prob = db.problems.find_one({"_id": ctx["problem_id"]})
        if not prob:
            return {"error": "Problem not found."}, 404
        is_public = prob.get("visibility") == "public" and prob.get("status") == "published"
        is_owner = prob.get("owner_id") == user["_id"] or user.get("role") == "admin"
        if not is_public and not is_owner:
            return {"error": "Problem not found."}, 404

    elif ctx["context_type"] == "exam":
        tid = parse_object_id(ctx["context_id"])
        if tid is None:
            return {"error": "Invalid exam context."}, 400
        test_doc = db.tests.find_one({"_id": tid})
        if not test_doc:
            return {"error": "Test not found."}, 404
        is_host = user.get("role") == "admin" or test_doc.get("owner_id") == user["_id"]
        if not is_host:
            mem = db.test_memberships.find_one({"test_id": tid, "user_id": user["_id"], "status": "active"})
            if not mem:
                return {"error": "Forbidden."}, 403

    doc = db.drafts.find_one({"user_id": user["_id"], **ctx})
    if not doc:
        # New answer ALWAYS starts completely blank (0 source characters).
        return {
            "draft": {
                "problem_id": str(ctx["problem_id"]),
                "context_type": ctx["context_type"],
                "context_id": ctx["context_id"],
                "language": ctx["language"],
                "source": "",
                "revision": 0,
                "updated_at": None,
            }
        }, 200

    return {
        "draft": {
            "problem_id": str(ctx["problem_id"]),
            "context_type": ctx["context_type"],
            "context_id": ctx["context_id"],
            "language": ctx["language"],
            "source": doc.get("source", ""),
            "revision": int(doc.get("revision", 0)),
            "updated_at": iso_utc(doc.get("updated_at")),
        }
    }, 200


def save_draft(user: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    ctx, err = _validate_context(
        payload.get("context_type", "practice"),
        payload.get("context_id", "global"),
        payload.get("problem_id", ""),
        payload.get("language", ""),
    )
    if err:
        return {"error": err}, 400

    # Exam drafts must go through /api/exams/<test_id>/answers which enforces server deadlines and locks.
    if ctx["context_type"] == "exam":
        return {"error": "Use the exam answer endpoint to save formal test responses."}, 400

    source = payload.get("source")
    if not isinstance(source, str):
        return {"error": "source must be a string."}, 400
    max_bytes = int(current_app.config.get("MAX_SOURCE_BYTES", 65536))
    if len(source.encode("utf-8")) > max_bytes:
        return {"error": f"Source exceeds maximum allowed size of {max_bytes} bytes."}, 413

    try:
        base_revision = int(payload.get("base_revision", 0))
    except (TypeError, ValueError):
        return {"error": "base_revision must be an integer."}, 400
    if base_revision < 0:
        return {"error": "base_revision cannot be negative."}, 400

    db = get_db()
    prob = db.problems.find_one({"_id": ctx["problem_id"]})
    if not prob:
        return {"error": "Problem not found."}, 404
    is_public = prob.get("visibility") == "public" and prob.get("status") == "published"
    is_owner = prob.get("owner_id") == user["_id"] or user.get("role") == "admin"
    if not is_public and not is_owner:
        return {"error": "Problem not found."}, 404

    now = utcnow()
    query = {"user_id": user["_id"], **ctx}
    existing = db.drafts.find_one(query)

    if existing is None:
        if base_revision != 0:
            return {
                "error": "Draft revision mismatch.",
                "code": "stale_revision",
                "current_revision": 0,
                "current_source": "",
            }, 409
        doc = {
            "user_id": user["_id"],
            **ctx,
            "source": source,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }
        try:
            db.drafts.insert_one(doc)
        except Exception:
            cur = db.drafts.find_one(query)
            return {
                "error": "Draft was updated concurrently. Reload or retry.",
                "code": "stale_revision",
                "current_revision": int(cur.get("revision", 0)) if cur else 0,
                "current_source": cur.get("source", "") if cur else "",
            }, 409
        return {
            "draft": {
                "problem_id": str(ctx["problem_id"]),
                "context_type": ctx["context_type"],
                "context_id": ctx["context_id"],
                "language": ctx["language"],
                "source": source,
                "revision": 1,
                "updated_at": iso_utc(now),
            }
        }, 200

    updated = db.drafts.find_one_and_update(
        {**query, "revision": base_revision},
        {"$set": {"source": source, "updated_at": now}, "$inc": {"revision": 1}},
        return_document=True,
    )
    if updated is None:
        cur = db.drafts.find_one(query)
        return {
            "error": "A newer revision already exists on the server.",
            "code": "stale_revision",
            "current_revision": int(cur.get("revision", 0)) if cur else 0,
            "current_source": cur.get("source", "") if cur else "",
        }, 409

    return {
        "draft": {
            "problem_id": str(ctx["problem_id"]),
            "context_type": ctx["context_type"],
            "context_id": ctx["context_id"],
            "language": ctx["language"],
            "source": updated["source"],
            "revision": int(updated["revision"]),
            "updated_at": iso_utc(updated.get("updated_at")),
        }
    }, 200


def clear_draft(user: dict[str, Any], context_type: str, context_id: str, problem_id: str, language: str) -> tuple[dict[str, Any], int]:
    ctx, err = _validate_context(context_type, context_id, problem_id, language)
    if err:
        return {"error": err}, 400
    if ctx["context_type"] == "exam":
        return {"error": "Formal exam drafts cannot be deleted through practice API."}, 400
    db = get_db()
    db.drafts.delete_one({"user_id": user["_id"], **ctx})
    return {"cleared": True, "revision": 0, "source": ""}, 200
