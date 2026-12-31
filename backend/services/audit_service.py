"""Audit logging service that strips secrets, OTPs, and raw source code."""

from __future__ import annotations

from typing import Any

from bson import ObjectId
from pymongo.database import Database

from backend.security import iso_utc, utcnow

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "otp",
    "code",
    "secret",
    "token",
    "csrf_token",
    "source",
    "source_code",
    "runner_token",
    "smtp_password",
    "hidden_cases",
    "expected_output",
}


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    clean: dict[str, Any] = {}
    for k, v in metadata.items():
        if str(k).lower() in SENSITIVE_KEYS:
            continue
        if isinstance(v, dict):
            clean[k] = sanitize_metadata(v)
        elif isinstance(v, ObjectId):
            clean[k] = str(v)
        else:
            clean[k] = v
    return clean


def log_audit(
    db: Database,
    actor_id: ObjectId | str | None,
    action: str,
    target_type: str,
    target_id: ObjectId | str | None = None,
    metadata: dict[str, Any] | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    doc = {
        "actor_id": str(actor_id) if actor_id is not None else "system",
        "actor_role": actor_role or ("system" if actor_id is None else "user"),
        "action": action,
        "target_type": target_type,
        "target_id": str(target_id) if target_id is not None else None,
        "metadata": sanitize_metadata(metadata),
        "created_at": utcnow(),
    }
    res = db.audit_logs.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


def serialize_audit(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "actor_id": doc.get("actor_id"),
        "actor_role": doc.get("actor_role"),
        "action": doc.get("action"),
        "target_type": doc.get("target_type"),
        "target_id": doc.get("target_id"),
        "metadata": doc.get("metadata") or {},
        "created_at": iso_utc(doc.get("created_at")),
    }
