"""Authentication, pending registration OTP, password reset, and faculty approval service."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any

from flask import current_app
from pymongo.errors import DuplicateKeyError

from backend.extensions import get_db, get_redis, redis_key
from backend.security import (
    constant_time_eq,
    generate_otp_code,
    hash_password,
    invalidate_user_cache,
    is_valid_email,
    is_valid_username,
    iso_utc,
    normalize_email,
    normalize_username,
    otp_digest,
    parse_object_id,
    public_user,
    revoke_all_user_sessions,
    utcnow,
    validate_password_strength,
    verify_password,
)
from backend.services.audit_service import log_audit
from backend.services.mail_service import MailDeliveryError, send_email

OTP_TTL_SECONDS = 300
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


def _issue_otp(purpose: str, subject_id: str, email: str) -> None:
    """Generate a 6-digit OTP, store keyed HMAC digest in Redis, send by SMTP.

    Replaces any previously issued OTP immediately. Never logs the OTP.
    """
    r = get_redis()
    secret = current_app.config["SECRET_KEY"]

    cooldown_key = redis_key("otp_cd", purpose, subject_id)
    if r.exists(cooldown_key):
        ttl = max(1, int(r.ttl(cooldown_key) or OTP_RESEND_COOLDOWN_SECONDS))
        raise ValueError(f"Please wait {ttl} seconds before requesting another code.")

    code = generate_otp_code()
    nonce = secrets.token_hex(8)
    digest = otp_digest(secret, purpose, subject_id, code, nonce)

    otp_key = redis_key("otp", purpose, subject_id)
    r.hset(
        otp_key,
        mapping={
            "digest": digest,
            "nonce": nonce,
            "attempts": "0",
        },
    )
    r.expire(otp_key, OTP_TTL_SECONDS)

    subject = (
        "SYNQORA — Verify your email address"
        if purpose == "register"
        else "SYNQORA — Password reset code"
    )
    body = (
        f"Your SYNQORA verification code is: {code}\n\n"
        f"This code expires in 5 minutes and can be used once.\n"
        f"If you did not request this, you can safely ignore this email."
    )

    try:
        send_email(email, subject, body)
    except MailDeliveryError:
        r.delete(otp_key)
        raise

    r.set(cooldown_key, "1", ex=OTP_RESEND_COOLDOWN_SECONDS)


def _verify_otp(purpose: str, subject_id: str, code: str) -> tuple[bool, str]:
    raw_code = str(code or "").strip()
    if not (len(raw_code) == 6 and raw_code.isdigit()):
        return False, "Enter the 6-digit verification code."

    r = get_redis()
    otp_key = redis_key("otp", purpose, subject_id)
    data = r.hgetall(otp_key)
    if not data or not data.get("digest"):
        return False, "Verification code has expired or was not found."

    attempts = int(data.get("attempts") or "0")
    if attempts >= OTP_MAX_ATTEMPTS:
        r.delete(otp_key)
        return False, "Maximum verification attempts exceeded. Request a new code."

    secret = current_app.config["SECRET_KEY"]
    expected = otp_digest(secret, purpose, subject_id, raw_code, data.get("nonce", ""))
    if not constant_time_eq(expected, data.get("digest")):
        new_attempts = attempts + 1
        if new_attempts >= OTP_MAX_ATTEMPTS:
            r.delete(otp_key)
            return False, "Invalid code. Maximum attempts reached; request a new code."
        r.hset(otp_key, "attempts", str(new_attempts))
        return False, f"Invalid code. {OTP_MAX_ATTEMPTS - new_attempts} attempt(s) remaining."

    # Single-use consumption: atomically remove before returning success.
    deleted = r.delete(otp_key)
    if deleted != 1:
        return False, "Verification code was already used."
    return True, "ok"


def register_applicant(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    email_norm = normalize_email(payload.get("email"))
    username_raw = str(payload.get("username") or "").strip()
    username_norm = normalize_username(username_raw)
    full_name = str(payload.get("full_name") or "").strip()[:100]
    password = payload.get("password") or ""
    requested_role = str(payload.get("role") or "student").strip().lower()
    department = str(payload.get("department") or "").strip()[:100]
    prn = str(payload.get("prn") or "").strip()[:40]
    roll_number = str(payload.get("roll_number") or "").strip()[:40]

    # Block role escalation server-side: admin can only be created via CLI.
    if requested_role not in {"student", "faculty"}:
        return {"error": "Role must be either student or faculty."}, 400
    if not is_valid_email(email_norm):
        return {"error": "Enter a valid email address."}, 400
    if not is_valid_username(username_raw):
        return {
            "error": "Username must be 3–32 characters using letters, numbers, '.', '_' or '-'."
        }, 400
    pw_error = validate_password_strength(password)
    if pw_error:
        return {"error": pw_error}, 400
    if not full_name:
        full_name = username_raw

    db = get_db()
    if db.users.find_one({"$or": [{"email_norm": email_norm}, {"username_norm": username_norm}]}):
        return {"error": "An account with this email or username already exists."}, 409

    now = utcnow()
    pending_doc = {
        "email": email_norm,
        "email_norm": email_norm,
        "username": username_raw,
        "username_norm": username_norm,
        "full_name": full_name,
        "password_hash": hash_password(password),
        "role": requested_role,
        "department": department,
        "prn": prn,
        "roll_number": roll_number,
        "created_at": now,
        "expires_at": now + timedelta(hours=24),
    }

    existing_pending = db.pending_registrations.find_one(
        {"$or": [{"email_norm": email_norm}, {"username_norm": username_norm}]}
    )
    if existing_pending:
        # Refresh only if matching same email; prevent hijacking another pending username.
        if existing_pending["email_norm"] != email_norm:
            return {"error": "That username is currently reserved by another registration."}, 409
        subject_id = str(existing_pending["_id"])
        db.pending_registrations.update_one(
            {"_id": existing_pending["_id"]},
            {
                "$set": {
                    "username": username_raw,
                    "username_norm": username_norm,
                    "full_name": full_name,
                    "password_hash": pending_doc["password_hash"],
                    "role": requested_role,
                    "department": department,
                    "prn": prn,
                    "roll_number": roll_number,
                    "expires_at": pending_doc["expires_at"],
                }
            },
        )
    else:
        try:
            res = db.pending_registrations.insert_one(pending_doc)
            subject_id = str(res.inserted_id)
        except DuplicateKeyError:
            return {"error": "An account registration for this email or username already exists."}, 409

    try:
        _issue_otp("register", subject_id, email_norm)
    except ValueError as exc:
        return {"error": str(exc)}, 429
    except MailDeliveryError as exc:
        return {"error": str(exc), "code": "mail_unavailable"}, 503

    return (
        {
            "message": "Verification code sent. Enter the 6-digit code to activate your account.",
            "email": email_norm,
            "role": requested_role,
            "expires_in_seconds": OTP_TTL_SECONDS,
            "resend_cooldown_seconds": OTP_RESEND_COOLDOWN_SECONDS,
        },
        201,
    )


def verify_registration(email: str, code: str) -> tuple[dict[str, Any], int]:
    email_norm = normalize_email(email)
    if not is_valid_email(email_norm):
        return {"error": "Enter a valid email address."}, 400

    db = get_db()
    pending = db.pending_registrations.find_one({"email_norm": email_norm})
    if not pending:
        # Handle duplicate final verification request safely if already activated.
        existing = db.users.find_one({"email_norm": email_norm})
        if existing and existing.get("email_verified"):
            return (
                {
                    "message": "Account is already verified. You can sign in.",
                    "already_verified": True,
                    "user": public_user(existing),
                },
                200,
            )
        return {"error": "No pending registration found for this email."}, 404

    ok, msg = _verify_otp("register", str(pending["_id"]), code)
    if not ok:
        return {"error": msg}, 400

    now = utcnow()
    user_doc = {
        "email": pending["email"],
        "email_norm": pending["email_norm"],
        "username": pending["username"],
        "username_norm": pending["username_norm"],
        "full_name": pending["full_name"],
        "display_name": pending["full_name"],
        "show_in_public_standings": True,
        "password_hash": pending["password_hash"],
        "role": pending["role"],
        "faculty_status": "pending" if pending["role"] == "faculty" else None,
        "faculty_rejection_reason": None,
        "status": "active",
        "email_verified": True,
        "department": pending.get("department", ""),
        "prn": pending.get("prn", ""),
        "roll_number": pending.get("roll_number", ""),
        "created_at": now,
        "verified_at": now,
    }
    try:
        res = db.users.insert_one(user_doc)
        user_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        existing = db.users.find_one({"email_norm": email_norm})
        db.pending_registrations.delete_one({"_id": pending["_id"]})
        if existing:
            return (
                {
                    "message": "Account is already verified. You can sign in.",
                    "already_verified": True,
                    "user": public_user(existing),
                },
                200,
            )
        return {"error": "Username or email was already claimed."}, 409

    db.pending_registrations.delete_one({"_id": pending["_id"]})
    log_audit(
        db,
        user_doc["_id"],
        "auth.email_verified",
        "user",
        user_doc["_id"],
        {"role": user_doc["role"], "faculty_status": user_doc["faculty_status"]},
        actor_role=user_doc["role"],
    )
    return (
        {
            "message": (
                "Email verified. Your faculty account is pending admin approval before teaching features unlock."
                if user_doc["role"] == "faculty"
                else "Email verified. Your account is now active."
            ),
            "user": public_user(user_doc),
        },
        200,
    )


def resend_registration_otp(email: str) -> tuple[dict[str, Any], int]:
    email_norm = normalize_email(email)
    if not is_valid_email(email_norm):
        return {"error": "Enter a valid email address."}, 400

    db = get_db()
    pending = db.pending_registrations.find_one({"email_norm": email_norm})
    if not pending:
        # Avoid account enumeration with neutral response.
        return {
            "message": "If a pending registration exists for that email, a new verification code has been sent."
        }, 200

    try:
        _issue_otp("register", str(pending["_id"]), email_norm)
    except ValueError as exc:
        return {"error": str(exc)}, 429
    except MailDeliveryError as exc:
        return {"error": str(exc), "code": "mail_unavailable"}, 503

    return {
        "message": "If a pending registration exists for that email, a new verification code has been sent.",
        "expires_in_seconds": OTP_TTL_SECONDS,
        "resend_cooldown_seconds": OTP_RESEND_COOLDOWN_SECONDS,
    }, 200


def authenticate_user(identifier: str, password: str) -> tuple[dict[str, Any] | None, str | None, int]:
    ident = normalize_email(identifier)
    if not ident or not password:
        return None, "Invalid credentials.", 401

    db = get_db()
    user = db.users.find_one({"$or": [{"email_norm": ident}, {"username_norm": ident}]})
    if not user or not verify_password(user.get("password_hash", ""), password):
        return None, "Invalid credentials.", 401

    if user.get("status") != "active":
        return None, "Your account is suspended. Contact an administrator.", 403

    db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": utcnow()}})
    return user, None, 200


def request_password_reset(email: str) -> tuple[dict[str, Any], int]:
    email_norm = normalize_email(email)
    neutral = {
        "message": "If an active account exists for that email, a password reset code has been sent."
    }
    if not is_valid_email(email_norm):
        return neutral, 200

    db = get_db()
    user = db.users.find_one({"email_norm": email_norm, "status": "active"})
    if not user:
        return neutral, 200

    try:
        _issue_otp("reset", str(user["_id"]), email_norm)
    except ValueError as exc:
        return {"error": str(exc)}, 429
    except MailDeliveryError as exc:
        return {"error": str(exc), "code": "mail_unavailable"}, 503

    return neutral, 200


def reset_password(email: str, code: str, new_password: str) -> tuple[dict[str, Any], int]:
    email_norm = normalize_email(email)
    if not is_valid_email(email_norm):
        return {"error": "Invalid email or verification code."}, 400
    pw_error = validate_password_strength(new_password)
    if pw_error:
        return {"error": pw_error}, 400

    db = get_db()
    user = db.users.find_one({"email_norm": email_norm, "status": "active"})
    if not user:
        return {"error": "Invalid email or verification code."}, 400

    ok, msg = _verify_otp("reset", str(user["_id"]), code)
    if not ok:
        return {"error": msg}, 400

    db.users.update_one(
        {"_id": user["_id"]},
        {"$set": {"password_hash": hash_password(new_password), "password_updated_at": utcnow()}},
    )
    invalidate_user_cache(user["_id"])
    revoke_all_user_sessions(user["_id"])
    log_audit(
        db,
        user["_id"],
        "auth.password_reset",
        "user",
        user["_id"],
        {},
        actor_role=user["role"],
    )
    return {"message": "Password updated. Please sign in with your new password."}, 200


def list_faculty_requests(status_filter: str = "pending") -> list[dict[str, Any]]:
    db = get_db()
    query: dict[str, Any] = {"role": "faculty"}
    if status_filter in {"pending", "approved", "rejected"}:
        query["faculty_status"] = status_filter
    docs = db.users.find(query, {"password_hash": 0}).sort("created_at", -1).limit(200)
    results = []
    for doc in docs:
        item = public_user(doc)
        item["faculty_rejection_reason"] = doc.get("faculty_rejection_reason")
        item["faculty_reviewed_at"] = iso_utc(doc.get("faculty_reviewed_at"))
        results.append(item)
    return results


def decide_faculty_request(
    admin_user: dict[str, Any], target_id: str, approve: bool, reason: str = ""
) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(target_id)
    if oid is None:
        return {"error": "Invalid user ID."}, 400

    db = get_db()
    user = db.users.find_one({"_id": oid, "role": "faculty"})
    if not user:
        return {"error": "Faculty account not found."}, 404

    clean_reason = str(reason or "").strip()[:300]
    if not approve and not clean_reason:
        return {"error": "A rejection reason is required."}, 400

    new_status = "approved" if approve else "rejected"
    db.users.update_one(
        {"_id": oid},
        {
            "$set": {
                "faculty_status": new_status,
                "faculty_rejection_reason": None if approve else clean_reason,
                "faculty_reviewed_at": utcnow(),
                "faculty_reviewed_by": str(admin_user["_id"]),
            }
        },
    )
    invalidate_user_cache(oid)
    log_audit(
        db,
        admin_user["_id"],
        "admin.faculty_approved" if approve else "admin.faculty_rejected",
        "user",
        oid,
        {"reason": clean_reason} if clean_reason else {},
        actor_role="admin",
    )
    updated = db.users.find_one({"_id": oid}, {"password_hash": 0})
    payload = public_user(updated)
    payload["faculty_rejection_reason"] = updated.get("faculty_rejection_reason")
    return {"user": payload}, 200


def set_user_suspension(
    admin_user: dict[str, Any], target_id: str, suspend: bool, reason: str = ""
) -> tuple[dict[str, Any], int]:
    oid = parse_object_id(target_id)
    if oid is None:
        return {"error": "Invalid user ID."}, 400
    if oid == admin_user["_id"] and suspend:
        return {"error": "You cannot suspend your own administrator account."}, 400

    db = get_db()
    user = db.users.find_one({"_id": oid})
    if not user:
        return {"error": "User not found."}, 404

    new_status = "suspended" if suspend else "active"
    db.users.update_one(
        {"_id": oid},
        {
            "$set": {
                "status": new_status,
                "suspension_reason": str(reason or "").strip()[:300] if suspend else None,
                "updated_at": utcnow(),
            }
        },
    )
    invalidate_user_cache(oid)
    revoked_count = revoke_all_user_sessions(oid) if suspend else 0
    log_audit(
        db,
        admin_user["_id"],
        "admin.user_suspended" if suspend else "admin.user_reinstated",
        "user",
        oid,
        {"revoked_sessions": revoked_count, "reason": str(reason or "").strip()[:300]},
        actor_role="admin",
    )
    updated = db.users.find_one({"_id": oid}, {"password_hash": 0})
    return {"user": public_user(updated), "revoked_sessions": revoked_count}, 200


def update_profile(user_doc: dict[str, Any], payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    updates: dict[str, Any] = {}
    if "full_name" in payload:
        full_name = str(payload.get("full_name") or "").strip()[:100]
        if not full_name:
            return {"error": "Full name cannot be empty."}, 400
        updates["full_name"] = full_name
    if "display_name" in payload:
        updates["display_name"] = str(payload.get("display_name") or "").strip()[:60]
    if "show_in_public_standings" in payload:
        updates["show_in_public_standings"] = bool(payload.get("show_in_public_standings"))
    if "prn" in payload:
        updates["prn"] = str(payload.get("prn") or "").strip()[:40]
    if "roll_number" in payload:
        updates["roll_number"] = str(payload.get("roll_number") or "").strip()[:40]
    if "department" in payload:
        updates["department"] = str(payload.get("department") or "").strip()[:100]

    if not updates:
        return {"user": public_user(user_doc)}, 200

    updates["updated_at"] = utcnow()
    db = get_db()
    db.users.update_one({"_id": user_doc["_id"]}, {"$set": updates})
    invalidate_user_cache(user_doc["_id"])
    updated = db.users.find_one({"_id": user_doc["_id"]}, {"password_hash": 0})
    return {"user": public_user(updated)}, 200


def change_user_password(
    user_doc: dict[str, Any], current_password: str, new_password: str
) -> tuple[dict[str, Any] | None, str | None, int]:
    """Verify current password, enforce strength and non-reuse, clear must_change_password."""
    db = get_db()
    # Fetch fresh user doc from MongoDB because g.current_user omits password_hash.
    fresh = db.users.find_one({"_id": user_doc["_id"]})
    if not fresh or not current_password or not verify_password(fresh.get("password_hash", ""), current_password):
        return None, "Current password is incorrect.", 401
    pw_err = validate_password_strength(new_password)
    if pw_err:
        return None, pw_err, 400
    if verify_password(fresh.get("password_hash", ""), new_password):
        return None, "New password must be different from the current password.", 400

    now = utcnow()
    db.users.update_one(
        {"_id": fresh["_id"]},
        {
            "$set": {
                "password_hash": hash_password(new_password),
                "must_change_password": False,
                "password_updated_at": now,
                "updated_at": now,
            }
        },
    )
    invalidate_user_cache(fresh["_id"])
    revoke_all_user_sessions(fresh["_id"])
    log_audit(
        db,
        fresh["_id"],
        "auth.password_changed",
        "user",
        fresh["_id"],
        {"cleared_bootstrap_flag": bool(fresh.get("must_change_password", False))},
        actor_role=fresh["role"],
    )
    updated = db.users.find_one({"_id": user_doc["_id"]})
    return updated, None, 200


def ensure_bootstrap_admin(db, config: dict[str, Any]) -> dict[str, Any]:
    """Idempotently provision the initial administrator account from protected environment variables.

    Never hardcodes credentials, never duplicates an existing admin/username/email,
    never stores plaintext passwords, and always marks must_change_password=True on creation.
    """
    username = str(config.get("BOOTSTRAP_ADMIN_USERNAME") or "").strip()
    password = str(config.get("BOOTSTRAP_ADMIN_PASSWORD") or "")
    raw_email = str(config.get("BOOTSTRAP_ADMIN_EMAIL") or "").strip()
    full_name = str(config.get("BOOTSTRAP_ADMIN_FULL_NAME") or "SYNQORA Administrator").strip()[:100]

    if not username or not password:
        return {"created": False, "reason": "env_not_configured"}

    if not is_valid_username(username):
        return {"created": False, "reason": "invalid_username"}

    email_norm = normalize_email(raw_email)
    if not email_norm or not is_valid_email(email_norm):
        return {"created": False, "reason": "invalid_or_missing_email"}

    pw_err = validate_password_strength(password)
    if pw_err:
        return {"created": False, "reason": "weak_password"}

    username_norm = normalize_username(username)
    # Do not duplicate if the username, email, or a matching bootstrap admin already exists.
    existing = db.users.find_one(
        {
            "$or": [
                {"username_norm": username_norm},
                {"email_norm": email_norm},
            ]
        }
    )
    if existing:
        return {"created": False, "reason": "already_exists", "user_id": str(existing["_id"])}

    # Also skip if any administrator account was already provisioned via bootstrap.
    if db.users.find_one({"role": "admin", "bootstrapped": True}):
        return {"created": False, "reason": "admin_already_bootstrapped"}

    now = utcnow()
    doc = {
        "email": email_norm,
        "email_norm": email_norm,
        "username": username,
        "username_norm": username_norm,
        "full_name": full_name or username,
        "display_name": full_name or username,
        "show_in_public_standings": False,
        "password_hash": hash_password(password),
        "role": "admin",
        "faculty_status": None,
        "status": "active",
        "email_verified": True,
        "must_change_password": True,
        "bootstrapped": True,
        "created_at": now,
        "verified_at": now,
    }
    try:
        res = db.users.insert_one(doc)
    except DuplicateKeyError:
        return {"created": False, "reason": "already_exists_race"}

    log_audit(
        db,
        res.inserted_id,
        "admin.bootstrap_created",
        "user",
        res.inserted_id,
        {"username_norm": username_norm},
        actor_role="system",
    )
    return {"created": True, "reason": "created", "user_id": str(res.inserted_id)}
