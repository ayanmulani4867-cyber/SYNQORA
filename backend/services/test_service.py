"""Test room creation, secure 6-digit join codes, atomic capacity guard, and roster controls."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db, get_redis, redis_key
from backend.security import (
    check_rate_limit,
    get_client_ip,
    is_approved_faculty_or_admin,
    iso_utc,
    parse_object_id,
    utcnow,
)
from backend.services.audit_service import log_audit

TEST_STATES = ("draft", "waiting", "running", "grading", "completed", "cancelled")
JOIN_CODE_TTL_SECONDS = 3600


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _generate_join_code() -> str:
    """Secure 6-digit code string preserving leading zeros (000000–999999)."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _reserve_join_code(db, test_id, ttl_seconds: int) -> str:
    """Reserve a unique 6-digit join code via Redis SET NX EX + unique MongoDB active_join_code."""
    r = get_redis()
    ttl = max(300, min(86400 * 7, int(ttl_seconds)))
    for _ in range(25):
        code = _generate_join_code()
        key = redis_key("join_code", code)
        reserved = False
        try:
            reserved = bool(r.set(key, str(test_id), nx=True, ex=ttl))
        except Exception:
            reserved = True  # MongoDB unique index remains authoritative if Redis is down.
        if not reserved:
            continue
        try:
            db.tests.update_one(
                {"_id": test_id},
                {
                    "$set": {
                        "active_join_code": code,
                        "join_code_expires_at": utcnow() + timedelta(seconds=ttl),
                        "updated_at": utcnow(),
                    }
                },
            )
            return code
        except DuplicateKeyError:
            try:
                r.delete(key)
            except Exception:
                pass
            continue
    raise RuntimeError("Could not allocate a unique 6-digit join code.")


def _invalidate_join_code(db, test_doc: dict[str, Any]) -> None:
    old_code = test_doc.get("active_join_code")
    if old_code:
        try:
            get_redis().delete(redis_key("join_code", old_code))
        except Exception:
            pass
    db.tests.update_one(
        {"_id": test_doc["_id"]},
        {"$unset": {"active_join_code": "", "join_code_expires_at": ""}, "$set": {"updated_at": utcnow()}},
    )


def can_manage_test(actor: dict[str, Any] | None, test_doc: dict[str, Any]) -> bool:
    if not actor:
        return False
    if actor.get("role") == "admin":
        return True
    if actor.get("role") == "faculty" and actor.get("faculty_status") == "approved":
        return test_doc.get("owner_id") == actor["_id"]
    return False


def serialize_test(doc: dict[str, Any], include_host_fields: bool = False, include_questions: bool = False) -> dict[str, Any]:
    out = {
        "id": str(doc["_id"]),
        "title": doc["title"],
        "description": doc.get("description", ""),
        "visibility": doc.get("visibility", "private"),
        "state": doc.get("state", "draft"),
        "duration_minutes": int(doc.get("duration_minutes", 60)),
        "seat_limit": int(doc.get("seat_limit", 60)),
        "joined_count": int(doc.get("joined_count", 0)),
        "locked": bool(doc.get("locked", False)),
        "allow_late_entry": bool(doc.get("allow_late_entry", False)),
        "require_prn": bool(doc.get("require_prn", False)),
        "require_roll_number": bool(doc.get("require_roll_number", False)),
        "scoring_mode": doc.get("scoring_mode", "partial"),
        "result_visibility": doc.get("result_visibility", "private"),
        "public_ranking_enabled": bool(doc.get("public_ranking_enabled", False)),
        "strict_mode": True,
        "batch_id": str(doc["batch_id"]) if doc.get("batch_id") else None,
        "max_marks": float(sum(float(q.get("marks", 0)) for q in doc.get("questions", []))),
        "question_count": len(doc.get("questions", [])),
        "scheduled_start_at": iso_utc(doc.get("scheduled_start_at")),
        "started_at": iso_utc(doc.get("started_at")),
        "deadline_at": iso_utc(doc.get("deadline_at")),
        "ended_at": iso_utc(doc.get("ended_at")),
        "created_at": iso_utc(doc.get("created_at")),
    }
    if include_host_fields:
        out["owner_id"] = str(doc.get("owner_id", ""))
        out["active_join_code"] = doc.get("active_join_code")
        out["join_code_expires_at"] = iso_utc(doc.get("join_code_expires_at"))
    if include_questions:
        out["questions"] = [
            {
                "problem_id": str(q["problem_id"]),
                "version_id": str(q["version_id"]),
                "version_number": int(q["version_number"]),
                "title": q.get("title", ""),
                "marks": float(q.get("marks", 0)),
            }
            for q in doc.get("questions", [])
        ]
    return out


def create_test(actor: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    if not is_approved_faculty_or_admin(actor):
        return {"error": "Approved faculty or admin privileges are required to create tests."}, 403

    title = str(payload.get("title") or "").strip()[:140]
    if len(title) < 3:
        return {"error": "Test title must be at least 3 characters."}, 400
    description = str(payload.get("description") or "").strip()[:1000]

    try:
        duration_minutes = int(payload.get("duration_minutes", 60))
        seat_limit = int(payload.get("seat_limit", 60))
    except (TypeError, ValueError):
        return {"error": "Duration and seat limit must be valid integers."}, 400
    if not (1 <= duration_minutes <= 360):
        return {"error": "Duration must be between 1 and 360 minutes."}, 400
    if not (1 <= seat_limit <= 500):
        return {"error": "Seat limit must be between 1 and 500."}, 400

    scoring_mode = str(payload.get("scoring_mode") or "partial").strip().lower()
    if scoring_mode not in {"partial", "full"}:
        return {"error": "Scoring mode must be partial or full."}, 400

    result_visibility = str(payload.get("result_visibility") or "private").strip().lower()
    if result_visibility not in {"private", "released", "public"}:
        return {"error": "Invalid result_visibility."}, 400

    visibility = str(payload.get("visibility") or "private").strip().lower()
    if actor["role"] != "admin":
        visibility = "private"
    elif visibility not in {"public", "private"}:
        visibility = "private"

    db = get_db()
    batch_oid = None
    if payload.get("batch_id"):
        batch_oid = parse_object_id(payload.get("batch_id"))
        if batch_oid is None:
            return {"error": "Invalid batch_id."}, 400
        batch = db.batches.find_one({"_id": batch_oid})
        if not batch or (actor["role"] != "admin" and batch["owner_id"] != actor["_id"]):
            return {"error": "Selected batch not found or unauthorized."}, 404

    raw_questions = payload.get("questions") or []
    if not isinstance(raw_questions, list) or not raw_questions:
        return {"error": "Add at least one problem to the test."}, 400

    questions: list[dict[str, Any]] = []
    seen_pids: set[str] = set()
    for q in raw_questions:
        pid = parse_object_id(q.get("problem_id"))
        if pid is None:
            return {"error": "Invalid problem_id in questions."}, 400
        if str(pid) in seen_pids:
            return {"error": "Duplicate problem in test."}, 400
        seen_pids.add(str(pid))

        prob = db.problems.find_one({"_id": pid})
        if not prob:
            return {"error": "One of the selected problems does not exist."}, 404
        is_allowed = (
            actor["role"] == "admin"
            or prob["owner_id"] == actor["_id"]
            or (prob.get("visibility") == "public" and prob.get("status") == "published")
        )
        if not is_allowed:
            return {"error": "You cannot include another owner's private problem."}, 403

        if q.get("version_id"):
            vid = parse_object_id(q.get("version_id"))
            ver = db.problem_versions.find_one({"_id": vid, "problem_id": pid}) if vid else None
        else:
            ver = db.problem_versions.find_one(
                {"problem_id": pid, "version_number": int(prob.get("latest_version", 1))}
            )
        if not ver:
            return {"error": f"Problem '{prob['title']}' has no valid version."}, 400
        if int(ver.get("hidden_case_count", 0)) < 1:
            return {
                "error": f"Problem '{prob['title']}' has zero hidden test cases and cannot be used in a test."
            }, 400

        try:
            marks = float(q.get("marks", 10))
        except (TypeError, ValueError):
            return {"error": "Question marks must be a number."}, 400
        if marks <= 0 or marks > 1000:
            return {"error": "Question marks must be greater than 0 and at most 1000."}, 400

        questions.append(
            {
                "problem_id": pid,
                "version_id": ver["_id"],
                "version_number": int(ver["version_number"]),
                "title": ver["title"],
                "marks": marks,
            }
        )

    scheduled_start_at = _parse_iso_dt(payload.get("scheduled_start_at"))
    now = utcnow()
    test_doc = {
        "title": title,
        "description": description,
        "owner_id": actor["_id"],
        "visibility": visibility,
        "state": "draft",
        "duration_minutes": duration_minutes,
        "seat_limit": seat_limit,
        "joined_count": 0,
        "locked": False,
        "allow_late_entry": bool(payload.get("allow_late_entry", False)),
        "require_prn": bool(payload.get("require_prn", False)),
        "require_roll_number": bool(payload.get("require_roll_number", False)),
        "scoring_mode": scoring_mode,
        "result_visibility": result_visibility,
        "public_ranking_enabled": bool(payload.get("public_ranking_enabled", result_visibility == "public")),
        "strict_mode": True,
        "batch_id": batch_oid,
        "questions": questions,
        "scheduled_start_at": scheduled_start_at,
        "started_at": None,
        "deadline_at": None,
        "ended_at": None,
        "join_window_minutes": max(15, min(10080, int(payload.get("join_window_minutes", 120) or 120))),
        "created_at": now,
        "updated_at": now,
    }
    res = db.tests.insert_one(test_doc)
    test_doc["_id"] = res.inserted_id

    if payload.get("publish_now", False):
        return publish_test_room(actor, str(test_doc["_id"]))

    log_audit(db, actor["_id"], "test.created", "test", test_doc["_id"], {"title": title}, actor_role=actor["role"])
    return {"test": serialize_test(test_doc, include_host_fields=True, include_questions=True)}, 201


def publish_test_room(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404
    if not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403
    if not test_doc.get("questions"):
        return {"error": "Add at least one valid question before publishing."}, 400
    for q in test_doc["questions"]:
        ver = db.problem_versions.find_one({"_id": q["version_id"]})
        if not ver or int(ver.get("hidden_case_count", 0)) < 1:
            return {"error": f"Question '{q.get('title', '')}' has zero hidden test cases."}, 400

    ttl_s = int(test_doc.get("join_window_minutes", 120)) * 60
    if test_doc.get("state") == "draft":
        db.tests.update_one(
            {"_id": oid},
            {"$set": {"state": "waiting", "locked": False, "updated_at": utcnow()}},
        )
    _reserve_join_code(db, oid, ttl_s)
    updated = db.tests.find_one({"_id": oid})
    log_audit(db, actor["_id"], "test.published", "test", oid, {}, actor_role=actor["role"])
    return {"test": serialize_test(updated, include_host_fields=True, include_questions=True)}, 200


def rotate_test_code(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404
    if not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403
    if test_doc.get("state") not in {"waiting", "running"}:
        return {"error": "Join codes can only be rotated for active waiting/running tests."}, 400

    _invalidate_join_code(db, test_doc)
    ttl_s = int(test_doc.get("join_window_minutes", 120)) * 60
    _reserve_join_code(db, oid, ttl_s)
    updated = db.tests.find_one({"_id": oid})
    log_audit(db, actor["_id"], "test.code_rotated", "test", oid, {}, actor_role=actor["role"])
    return {"test": serialize_test(updated, include_host_fields=True, include_questions=True)}, 200


def set_test_lock(actor: dict[str, Any], test_id: str, locked: bool) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc:
        return {"error": "Test not found."}, 404
    if not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    db.tests.update_one({"_id": oid}, {"$set": {"locked": locked, "updated_at": utcnow()}})
    if locked:
        _invalidate_join_code(db, test_doc)
    elif test_doc.get("state") in {"waiting", "running"} and not test_doc.get("active_join_code"):
        _reserve_join_code(db, oid, int(test_doc.get("join_window_minutes", 120)) * 60)
    updated = db.tests.find_one({"_id": oid})
    log_audit(db, actor["_id"], "test.locked" if locked else "test.unlocked", "test", oid, {}, actor_role=actor["role"])
    return {"test": serialize_test(updated, include_host_fields=True, include_questions=True)}, 200


def join_test_by_code(actor: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    if not actor.get("email_verified"):
        return {"error": "Verify your email address before joining a test."}, 403

    ip = get_client_ip()
    r = get_redis()
    u_key = redis_key("rl", f"join_u_bad:{actor['_id']}")
    i_key = redis_key("rl", f"join_ip_bad:{ip}")
    try:
        if int(r.get(u_key) or 0) >= 10:
            return {"error": f"Too many invalid join attempts. Retry in {max(1, int(r.ttl(u_key) or 300))}s.", "code": "rate_limited"}, 429
        if int(r.get(i_key) or 0) >= 30:
            return {"error": f"Too many invalid join attempts from this network. Retry in {max(1, int(r.ttl(i_key) or 300))}s.", "code": "rate_limited"}, 429
    except Exception:
        pass

    def _record_invalid():
        check_rate_limit(f"join_u_bad:{actor['_id']}", limit=10, window_seconds=300)
        check_rate_limit(f"join_ip_bad:{ip}", limit=30, window_seconds=300)

    # Preserve leading zeros! Accept exact 6-digit string.
    code = str(payload.get("code") or "").strip()
    if not (len(code) == 6 and code.isdigit()):
        _record_invalid()
        return {"error": "Enter the 6-digit test join code."}, 400

    db = get_db()
    test_doc = db.tests.find_one({"active_join_code": code})
    if not test_doc:
        _record_invalid()
        return {"error": "Invalid, expired, or locked join code."}, 404

    now = utcnow()
    expires_at = test_doc.get("join_code_expires_at")
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            return {"error": "This join code has expired."}, 410

    if test_doc.get("locked"):
        return {"error": "This room is currently locked by the host."}, 403

    if test_doc.get("state") not in {"waiting", "running"}:
        return {"error": "This test room is not open for joining."}, 409

    # Late entry check if already started
    if test_doc.get("state") == "running" and not test_doc.get("allow_late_entry"):
        existing_mem = db.test_memberships.find_one({"test_id": test_doc["_id"], "user_id": actor["_id"]})
        if not existing_mem:
            return {"error": "This test has already started and late entry is disabled."}, 403

    # Batch-only restriction check
    if test_doc.get("batch_id"):
        bm = db.batch_memberships.find_one(
            {"batch_id": test_doc["batch_id"], "user_id": actor["_id"], "status": "active"}
        )
        if not bm:
            return {"error": "This test is restricted to enrolled members of its batch."}, 403

    # Optional PRN / roll number check
    prn = str(payload.get("prn") or actor.get("prn") or "").strip()[:40]
    roll_number = str(payload.get("roll_number") or actor.get("roll_number") or "").strip()[:40]
    if test_doc.get("require_prn") and not prn:
        return {"error": "PRN is required to join this test."}, 400
    if test_doc.get("require_roll_number") and not roll_number:
        return {"error": "Roll number is required to join this test."}, 400

    # Check existing membership BEFORE reserving a seat
    existing = db.test_memberships.find_one({"test_id": test_doc["_id"], "user_id": actor["_id"]})
    if existing:
        if existing.get("status") == "removed":
            return {"error": "You were removed from this room. Host approval is required to rejoin."}, 403
        return {
            "test": serialize_test(test_doc, include_host_fields=False, include_questions=False),
            "membership": {
                "id": str(existing["_id"]),
                "status": existing["status"],
                "prn": existing.get("prn", ""),
                "roll_number": existing.get("roll_number", ""),
                "joined_at": iso_utc(existing.get("joined_at")),
            },
            "already_joined": True,
        }, 200

    # Atomic capacity guard: only increment if joined_count < seat_limit and unlocked/open.
    reserved = db.tests.find_one_and_update(
        {
            "_id": test_doc["_id"],
            "active_join_code": code,
            "locked": {"$ne": True},
            "state": {"$in": ["waiting", "running"]},
            "joined_count": {"$lt": int(test_doc.get("seat_limit", 60))},
        },
        {"$inc": {"joined_count": 1}, "$set": {"updated_at": now}},
        return_document=True,
    )
    if reserved is None:
        return {"error": "This test room is full or no longer accepting joins."}, 409

    mem_doc = {
        "test_id": test_doc["_id"],
        "user_id": actor["_id"],
        "status": "active",
        "prn": prn,
        "roll_number": roll_number,
        "joined_at": now,
        "rules_accepted_at": None,
    }
    try:
        res = db.test_memberships.insert_one(mem_doc)
        mem_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        # Roll back duplicate seat increment safely.
        db.tests.update_one({"_id": test_doc["_id"]}, {"$inc": {"joined_count": -1}})
        existing = db.test_memberships.find_one({"test_id": test_doc["_id"], "user_id": actor["_id"]})
        if existing and existing.get("status") == "removed":
            return {"error": "You were removed from this room."}, 403
        return {
            "test": serialize_test(reserved, include_host_fields=False, include_questions=False),
            "membership": {
                "id": str(existing["_id"]),
                "status": existing["status"],
                "joined_at": iso_utc(existing.get("joined_at")),
            },
            "already_joined": True,
        }, 200

    return {
        "test": serialize_test(reserved, include_host_fields=False, include_questions=False),
        "membership": {
            "id": str(mem_doc["_id"]),
            "status": mem_doc["status"],
            "prn": prn,
            "roll_number": roll_number,
            "joined_at": iso_utc(now),
        },
        "already_joined": False,
    }, 201


def list_tests_for_user(actor: dict[str, Any], scope: str = "mine") -> dict[str, Any]:
    db = get_db()
    if scope == "managed" and is_approved_faculty_or_admin(actor):
        query = {} if actor["role"] == "admin" else {"owner_id": actor["_id"]}
        docs = list(db.tests.find(query).sort("created_at", -1).limit(100))
        return {
            "items": [serialize_test(d, include_host_fields=True, include_questions=True) for d in docs]
        }

    # Student / participant view: joined tests + public waiting/running tests
    joined = list(db.test_memberships.find({"user_id": actor["_id"], "status": "active"}))
    joined_ids = [m["test_id"] for m in joined]
    docs = list(
        db.tests.find(
            {
                "$or": [
                    {"_id": {"$in": joined_ids}},
                    {"visibility": "public", "state": {"$in": ["waiting", "running"]}},
                ]
            }
        ).sort("created_at", -1)
    )
    items = []
    for d in docs:
        entry = serialize_test(d, include_host_fields=can_manage_test(actor, d), include_questions=False)
        entry["joined"] = d["_id"] in joined_ids
        items.append(entry)
    return {"items": items}


def get_test_detail(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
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
        return {"error": "Test not found."}, 404

    # Keep questions HIDDEN from students until test state is running!
    include_questions = is_host or test_doc.get("state") in {"running", "grading", "completed"}
    payload = serialize_test(test_doc, include_host_fields=is_host, include_questions=include_questions)
    if mem:
        payload["membership"] = {
            "status": mem["status"],
            "prn": mem.get("prn", ""),
            "roll_number": mem.get("roll_number", ""),
            "rules_accepted_at": iso_utc(mem.get("rules_accepted_at")),
        }
    return {"test": payload, "is_host": is_host}, 200


def get_test_roster(actor: dict[str, Any], test_id: str) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(test_id)
    if oid is None:
        return {"error": "Test not found."}, 404
    db = get_db()
    test_doc = db.tests.find_one({"_id": oid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    memberships = list(db.test_memberships.find({"test_id": oid}).sort("joined_at", -1))
    user_ids = [m["user_id"] for m in memberships]
    users_map = {
        u["_id"]: u
        for u in db.users.find(
            {"_id": {"$in": user_ids}},
            {"username": 1, "full_name": 1, "email": 1, "prn": 1, "roll_number": 1},
        )
    } if user_ids else {}
    roster = []
    for m in memberships:
        u = users_map.get(m["user_id"])
        if not u:
            continue
        roster.append(
            {
                "user_id": str(u["_id"]),
                "username": u["username"],
                "full_name": u.get("full_name") or u["username"],
                "email": u["email"],
                "prn": m.get("prn") or u.get("prn", ""),
                "roll_number": m.get("roll_number") or u.get("roll_number", ""),
                "status": m.get("status", "active"),
                "rules_accepted": bool(m.get("rules_accepted_at")),
                "joined_at": iso_utc(m.get("joined_at")),
            }
        )
    return {"roster": roster, "joined_count": int(test_doc.get("joined_count", 0)), "seat_limit": int(test_doc.get("seat_limit", 60))}, 200


def remove_test_member(actor: dict[str, Any], test_id: str, target_user_id: str) -> tuple[dict[str, Any], int]:
    tid = parse_object_id(test_id)
    uid = parse_object_id(target_user_id)
    if tid is None or uid is None:
        return {"error": "Invalid ID."}, 400
    db = get_db()
    test_doc = db.tests.find_one({"_id": tid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    updated = db.test_memberships.find_one_and_update(
        {"test_id": tid, "user_id": uid, "status": "active"},
        {"$set": {"status": "removed", "removed_at": utcnow(), "removed_by": str(actor["_id"])}},
    )
    if updated:
        db.tests.update_one({"_id": tid, "joined_count": {"$gt": 0}}, {"$inc": {"joined_count": -1}})
        log_audit(db, actor["_id"], "test.member_removed", "test", tid, {"member_id": str(uid)}, actor_role=actor["role"])
    return {"removed": bool(updated)}, 200


def approve_rejoin_member(actor: dict[str, Any], test_id: str, target_user_id: str) -> tuple[dict[str, Any], int]:
    tid = parse_object_id(test_id)
    uid = parse_object_id(target_user_id)
    if tid is None or uid is None:
        return {"error": "Invalid ID."}, 400
    db = get_db()
    test_doc = db.tests.find_one({"_id": tid})
    if not test_doc or not can_manage_test(actor, test_doc):
        return {"error": "Forbidden."}, 403

    reserved = db.tests.find_one_and_update(
        {"_id": tid, "joined_count": {"$lt": int(test_doc.get("seat_limit", 60))}},
        {"$inc": {"joined_count": 1}},
    )
    if not reserved:
        return {"error": "Room is at capacity."}, 409

    updated = db.test_memberships.find_one_and_update(
        {"test_id": tid, "user_id": uid, "status": "removed"},
        {"$set": {"status": "active", "reapproved_at": utcnow()}},
    )
    if not updated:
        db.tests.update_one({"_id": tid}, {"$inc": {"joined_count": -1}})
        return {"error": "Removed member record not found."}, 404
    log_audit(db, actor["_id"], "test.member_reapproved", "test", tid, {"member_id": str(uid)}, actor_role=actor["role"])
    return {"reapproved": True}, 200
