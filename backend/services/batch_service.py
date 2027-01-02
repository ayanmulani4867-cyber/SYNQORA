"""Reusable student batch and invite-code management."""

from __future__ import annotations

import secrets
import string
from typing import Any

from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db
from backend.security import is_approved_faculty_or_admin, iso_utc, parse_object_id, utcnow
from backend.services.audit_service import log_audit

INVITE_ALPHABET = string.ascii_uppercase + string.digits


def _generate_batch_code() -> str:
    return "CZB-" + "".join(secrets.choice(INVITE_ALPHABET) for _ in range(6))


def serialize_batch(doc: dict[str, Any], member_count: int = 0) -> dict[str, Any]:
    return {
        "id": str(doc["_id"]),
        "name": doc["name"],
        "description": doc.get("description", ""),
        "invite_code": doc["invite_code"],
        "owner_id": str(doc["owner_id"]),
        "active": bool(doc.get("active", True)),
        "member_count": int(member_count),
        "created_at": iso_utc(doc.get("created_at")),
        "updated_at": iso_utc(doc.get("updated_at")),
    }


def create_batch(actor: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    if not is_approved_faculty_or_admin(actor):
        return {"error": "Only admins and approved faculty may create batches."}, 403
    name = str(payload.get("name") or "").strip()[:120]
    if len(name) < 2:
        return {"error": "Batch name must be at least 2 characters."}, 400
    description = str(payload.get("description") or "").strip()[:400]

    db = get_db()
    now = utcnow()
    for _ in range(10):
        code = _generate_batch_code()
        doc = {
            "name": name,
            "description": description,
            "invite_code": code,
            "owner_id": actor["_id"],
            "active": True,
            "created_at": now,
            "updated_at": now,
        }
        try:
            res = db.batches.insert_one(doc)
            doc["_id"] = res.inserted_id
            log_audit(db, actor["_id"], "batch.created", "batch", doc["_id"], {"name": name}, actor_role=actor["role"])
            return {"batch": serialize_batch(doc, 0)}, 201
        except DuplicateKeyError:
            continue
    return {"error": "Could not allocate a unique invite code. Please retry."}, 503


def list_batches(actor: dict[str, Any]) -> dict[str, Any]:
    db = get_db()
    if actor["role"] == "admin":
        docs = list(db.batches.find({}).sort("created_at", -1).limit(100))
    elif actor["role"] == "faculty" and actor.get("faculty_status") == "approved":
        docs = list(db.batches.find({"owner_id": actor["_id"]}).sort("created_at", -1).limit(100))
    else:
        memberships = list(
            db.batch_memberships.find({"user_id": actor["_id"], "status": "active"}, {"batch_id": 1})
        )
        batch_ids = [m["batch_id"] for m in memberships]
        docs = list(db.batches.find({"_id": {"$in": batch_ids}}).sort("created_at", -1)) if batch_ids else []

    counts_map: dict[Any, int] = {}
    if docs:
        doc_ids = [d["_id"] for d in docs]
        for row in db.batch_memberships.aggregate(
            [
                {"$match": {"batch_id": {"$in": doc_ids}, "status": "active"}},
                {"$group": {"_id": "$batch_id", "count": {"$sum": 1}}},
            ]
        ):
            counts_map[row["_id"]] = int(row["count"])

    return {"items": [serialize_batch(d, counts_map.get(d["_id"], 0)) for d in docs]}


def get_batch_detail(actor: dict[str, Any], batch_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(batch_id)
    if oid is None:
        return {"error": "Batch not found."}, 404
    db = get_db()
    doc = db.batches.find_one({"_id": oid})
    if not doc:
        return {"error": "Batch not found."}, 404

    is_owner_or_admin = actor["role"] == "admin" or doc["owner_id"] == actor["_id"]
    if not is_owner_or_admin:
        is_member = db.batch_memberships.find_one({"batch_id": oid, "user_id": actor["_id"], "status": "active"})
        if not is_member:
            return {"error": "Forbidden."}, 403
        count = db.batch_memberships.count_documents({"batch_id": oid, "status": "active"})
        return {"batch": serialize_batch(doc, count), "members": []}, 200

    memberships = list(db.batch_memberships.find({"batch_id": oid}).sort("joined_at", -1))
    user_ids = [m["user_id"] for m in memberships]
    users_map = {
        u["_id"]: u
        for u in db.users.find(
            {"_id": {"$in": user_ids}},
            {"username": 1, "full_name": 1, "email": 1, "prn": 1, "roll_number": 1},
        )
    } if user_ids else {}
    members = []
    for m in memberships:
        u = users_map.get(m["user_id"])
        if not u:
            continue
        members.append(
            {
                "user_id": str(u["_id"]),
                "username": u["username"],
                "full_name": u.get("full_name") or u["username"],
                "email": u["email"],
                "prn": u.get("prn", ""),
                "roll_number": u.get("roll_number", ""),
                "status": m.get("status", "active"),
                "joined_at": iso_utc(m.get("joined_at")),
            }
        )
    active_count = sum(1 for m in members if m["status"] == "active")
    return {"batch": serialize_batch(doc, active_count), "members": members}, 200


def rotate_batch_code(actor: dict[str, Any], batch_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(batch_id)
    if oid is None:
        return {"error": "Batch not found."}, 404
    db = get_db()
    doc = db.batches.find_one({"_id": oid})
    if not doc:
        return {"error": "Batch not found."}, 404
    if actor["role"] != "admin" and doc["owner_id"] != actor["_id"]:
        return {"error": "Forbidden."}, 403

    for _ in range(10):
        code = _generate_batch_code()
        try:
            db.batches.update_one(
                {"_id": oid},
                {"$set": {"invite_code": code, "updated_at": utcnow()}},
            )
            updated = db.batches.find_one({"_id": oid})
            count = db.batch_memberships.count_documents({"batch_id": oid, "status": "active"})
            return {"batch": serialize_batch(updated, count)}, 200
        except DuplicateKeyError:
            continue
    return {"error": "Unable to rotate invite code right now."}, 503


def join_batch_by_code(actor: dict[str, Any], invite_code: str) -> tuple[dict[str, Any], int]:
    if not actor.get("email_verified"):
        return {"error": "Verify your email before joining a batch."}, 403
    code = str(invite_code or "").strip().upper()
    if not code:
        return {"error": "Enter a batch invite code."}, 400
    db = get_db()
    batch = db.batches.find_one({"invite_code": code, "active": True})
    if not batch:
        return {"error": "Invalid or inactive batch invite code."}, 404

    existing = db.batch_memberships.find_one({"batch_id": batch["_id"], "user_id": actor["_id"]})
    if existing:
        if existing.get("status") == "removed":
            return {"error": "You were removed from this batch. Contact the faculty owner."}, 403
        count = db.batch_memberships.count_documents({"batch_id": batch["_id"], "status": "active"})
        return {"batch": serialize_batch(batch, count), "already_member": True}, 200

    db.batch_memberships.insert_one(
        {
            "batch_id": batch["_id"],
            "user_id": actor["_id"],
            "status": "active",
            "joined_at": utcnow(),
        }
    )
    count = db.batch_memberships.count_documents({"batch_id": batch["_id"], "status": "active"})
    return {"batch": serialize_batch(batch, count), "already_member": False}, 201


def remove_batch_member(actor: dict[str, Any], batch_id: str, member_user_id: str) -> tuple[dict[str, Any], int]:
    bid = parse_object_id(batch_id)
    uid = parse_object_id(member_user_id)
    if bid is None or uid is None:
        return {"error": "Invalid ID."}, 400
    db = get_db()
    batch = db.batches.find_one({"_id": bid})
    if not batch:
        return {"error": "Batch not found."}, 404
    if actor["role"] != "admin" and batch["owner_id"] != actor["_id"]:
        return {"error": "Forbidden."}, 403
    res = db.batch_memberships.update_one(
        {"batch_id": bid, "user_id": uid},
        {"$set": {"status": "removed", "removed_at": utcnow(), "removed_by": str(actor["_id"])}},
    )
    if res.modified_count:
        log_audit(db, actor["_id"], "batch.member_removed", "batch", bid, {"member_id": str(uid)}, actor_role=actor["role"])
    return {"removed": True}, 200


def restore_batch_member(actor: dict[str, Any], batch_id: str, member_user_id: str) -> tuple[dict[str, Any], int]:
    bid = parse_object_id(batch_id)
    uid = parse_object_id(member_user_id)
    if bid is None or uid is None:
        return {"error": "Invalid ID."}, 400
    db = get_db()
    batch = db.batches.find_one({"_id": bid})
    if not batch:
        return {"error": "Batch not found."}, 404
    if actor["role"] != "admin" and batch["owner_id"] != actor["_id"]:
        return {"error": "Forbidden."}, 403
    existing = db.batch_memberships.find_one({"batch_id": bid, "user_id": uid})
    if not existing:
        return {"error": "Member not found in this batch."}, 404
    if existing.get("status") != "active":
        db.batch_memberships.update_one(
            {"_id": existing["_id"]},
            {
                "$set": {"status": "active", "restored_at": utcnow(), "restored_by": str(actor["_id"])},
                "$unset": {"removed_at": "", "removed_by": ""},
            },
        )
        log_audit(db, actor["_id"], "batch.member_restored", "batch", bid, {"member_id": str(uid)}, actor_role=actor["role"])
    count = db.batch_memberships.count_documents({"batch_id": bid, "status": "active"})
    return {"restored": True, "member_count": count}, 200


def add_batch_member(actor: dict[str, Any], batch_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    bid = parse_object_id(batch_id)
    if bid is None:
        return {"error": "Batch not found."}, 404
    db = get_db()
    batch = db.batches.find_one({"_id": bid})
    if not batch:
        return {"error": "Batch not found."}, 404
    if actor["role"] != "admin" and batch["owner_id"] != actor["_id"]:
        return {"error": "Forbidden."}, 403

    raw_ident = str(
        payload.get("identifier")
        or payload.get("email")
        or payload.get("username")
        or ""
    ).strip()
    if not raw_ident or len(raw_ident) > 160:
        return {"error": "Enter a valid student email or username."}, 400

    ident_low = raw_ident.lower()
    user_doc = db.users.find_one(
        {"$or": [{"email": ident_low}, {"username": ident_low}]},
        {"username": 1, "full_name": 1, "email": 1, "role": 1, "disabled": 1},
    )
    if not user_doc:
        # Case-insensitive fallback if legacy records have mixed case.
        import re
        pat = {"$regex": f"^{re.escape(raw_ident)}$", "$options": "i"}
        user_doc = db.users.find_one(
            {"$or": [{"email": pat}, {"username": pat}]},
            {"username": 1, "full_name": 1, "email": 1, "role": 1, "disabled": 1},
        )
    if not user_doc:
        return {"error": "No registered account found with that email or username."}, 404
    if user_doc.get("disabled"):
        return {"error": "That account is currently disabled."}, 400

    uid = user_doc["_id"]
    now = utcnow()
    existing = db.batch_memberships.find_one({"batch_id": bid, "user_id": uid})
    if existing:
        if existing.get("status") == "removed":
            db.batch_memberships.update_one(
                {"_id": existing["_id"]},
                {
                    "$set": {"status": "active", "restored_at": now, "restored_by": str(actor["_id"])},
                    "$unset": {"removed_at": "", "removed_by": ""},
                },
            )
            log_audit(db, actor["_id"], "batch.member_restored", "batch", bid, {"member_id": str(uid)}, actor_role=actor["role"])
            count = db.batch_memberships.count_documents({"batch_id": bid, "status": "active"})
            return {
                "added": True,
                "restored": True,
                "already_member": False,
                "member": {
                    "user_id": str(uid),
                    "username": user_doc["username"],
                    "full_name": user_doc.get("full_name") or user_doc["username"],
                    "email": user_doc["email"],
                    "status": "active",
                },
                "member_count": count,
            }, 200
        count = db.batch_memberships.count_documents({"batch_id": bid, "status": "active"})
        return {
            "added": False,
            "restored": False,
            "already_member": True,
            "member": {
                "user_id": str(uid),
                "username": user_doc["username"],
                "full_name": user_doc.get("full_name") or user_doc["username"],
                "email": user_doc["email"],
                "status": "active",
            },
            "member_count": count,
        }, 200

    db.batch_memberships.insert_one(
        {
            "batch_id": bid,
            "user_id": uid,
            "status": "active",
            "joined_at": now,
            "added_by": str(actor["_id"]),
        }
    )
    log_audit(db, actor["_id"], "batch.member_added", "batch", bid, {"member_id": str(uid)}, actor_role=actor["role"])
    count = db.batch_memberships.count_documents({"batch_id": bid, "status": "active"})
    return {
        "added": True,
        "restored": False,
        "already_member": False,
        "member": {
            "user_id": str(uid),
            "username": user_doc["username"],
            "full_name": user_doc.get("full_name") or user_doc["username"],
            "email": user_doc["email"],
            "status": "active",
        },
        "member_count": count,
    }, 201
