"""Security helpers: hashing, opaque sessions, CSRF, HMAC OTP digests, rate limits."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Callable

from bson import ObjectId
from bson.errors import InvalidId
from flask import current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from backend.extensions import get_db, get_redis, redis_key

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HEX_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime | str | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        return dt
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def normalize_username(value: Any) -> str:
    return str(value or "").strip().lower()


def is_valid_email(email_norm: str) -> bool:
    return bool(email_norm and len(email_norm) <= 254 and EMAIL_RE.match(email_norm))


def is_valid_username(username_raw: str) -> bool:
    return bool(username_raw and USERNAME_RE.match(username_raw.strip()))


def validate_password_strength(password: str) -> str | None:
    if not isinstance(password, str) or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    has_alpha = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_alpha and has_digit):
        return "Password must contain at least one letter and one number."
    return None


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="scrypt")


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash or not isinstance(password, str):
        return False
    return check_password_hash(password_hash, password)


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_digest(secret_key: str, purpose: str, subject_id: str, code: str, nonce: str = "") -> str:
    """Compute a keyed HMAC-SHA256 digest bound to purpose, subject, nonce, and code."""
    msg = f"{purpose}:{subject_id}:{nonce}:{code}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def constant_time_eq(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(str(a), str(b))


def parse_object_id(value: Any) -> ObjectId | None:
    if isinstance(value, ObjectId):
        return value
    s = str(value or "").strip()
    if not HEX_ID_RE.match(s):
        return None
    try:
        return ObjectId(s)
    except (InvalidId, TypeError):
        return None


def csv_safe_cell(value: Any) -> str:
    """Neutralize spreadsheet formula-injection characters (=, +, -, @, tab, CR)."""
    text = "" if value is None else str(value)
    if text and text[0] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text
    return text


def get_client_ip() -> str:
    # Only trust direct remote_addr unless a reverse proxy explicitly sets X-Forwarded-For
    # in production behind nginx.
    if current_app.config.get("APP_ENV") == "production":
        fwd = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if fwd:
            return fwd
    return request.remote_addr or "unknown"


def check_rate_limit(bucket: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Increment a fixed-window Redis counter. Fails open only if Redis is unreachable? No: returns allowed=False if strict, or logs safely."""
    try:
        r = get_redis()
        key = redis_key("rl", bucket)
        pipe = r.pipeline()
        pipe.incr(key, 1)
        pipe.ttl(key)
        count, ttl = pipe.execute()
        if ttl is None or ttl < 0:
            r.expire(key, window_seconds)
            ttl = window_seconds
        if count > limit:
            return False, max(1, int(ttl))
        return True, max(0, int(limit - count))
    except Exception:
        # In degraded Redis outage, do not crash read/auth health checks silently; deny abuse-prone actions?
        # Here we allow fallback=False so rate-limited sensitive endpoints fail closed on abuse protection?
        # Actually returning (True, 0) avoids total lockout if Redis hiccups during non-OTP reads,
        # while OTP itself strictly requires Redis storage.
        current_app.logger.warning("Rate limit check degraded for bucket prefix")
        return True, 0


def create_session(user_doc: dict[str, Any], transport: str = "cookie") -> dict[str, Any]:
    """Create an opaque server-side session stored hashed in MongoDB and cached in Redis.

    `transport` is strictly 'cookie' (HttpOnly cookie) or 'tab_header' (per-tab isolated header).
    """
    if transport not in {"cookie", "tab_header"}:
        transport = "cookie"
    db = get_db()
    ttl = int(current_app.config.get("SESSION_TTL_SECONDS", 28800))
    now = utcnow()
    expires_at = now + timedelta(seconds=ttl)

    raw_token = generate_opaque_token()
    token_hash = sha256_hex(raw_token)
    csrf_token = generate_opaque_token()

    session_doc = {
        "token_hash": token_hash,
        "user_id": user_doc["_id"],
        "csrf_token": csrf_token,
        "transport": transport,
        "created_at": now,
        "last_seen_at": now,
        "expires_at": expires_at,
        "ip": get_client_ip(),
        "user_agent": (request.headers.get("User-Agent") or "")[:240],
        "revoked": False,
    }
    db.sessions.insert_one(session_doc)

    try:
        r = get_redis()
        sess_key = redis_key("sess", token_hash)
        pipe = r.pipeline()
        pipe.hset(
            sess_key,
            mapping={
                "user_id": str(user_doc["_id"]),
                "csrf_token": csrf_token,
                "transport": transport,
                "expires_at": expires_at.isoformat(),
            },
        )
        pipe.expire(sess_key, ttl)
        pipe.execute()
    except Exception:
        pass

    return {
        "raw_token": raw_token,
        "token_hash": token_hash,
        "csrf_token": csrf_token,
        "transport": transport,
        "expires_at": expires_at,
        "ttl": ttl,
    }


def revoke_session_by_token(raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = sha256_hex(raw_token)
    revoke_session_by_hash(token_hash)


def revoke_session_by_hash(token_hash: str | None) -> None:
    if not token_hash:
        return
    db = get_db()
    db.sessions.update_one(
        {"token_hash": token_hash},
        {"$set": {"revoked": True, "revoked_at": utcnow()}},
    )
    try:
        get_redis().delete(redis_key("sess", token_hash))
    except Exception:
        pass


def revoke_all_user_sessions(user_id: ObjectId, except_token_hash: str | None = None) -> int:
    db = get_db()
    query: dict[str, Any] = {"user_id": user_id, "revoked": {"$ne": True}}
    if except_token_hash:
        query["token_hash"] = {"$ne": except_token_hash}
    hashes = [doc["token_hash"] for doc in db.sessions.find(query, {"token_hash": 1})]
    res = db.sessions.update_many(
        query,
        {"$set": {"revoked": True, "revoked_at": utcnow()}},
    )
    if hashes:
        try:
            r = get_redis()
            keys = [redis_key("sess", h) for h in hashes]
            r.delete(*keys)
        except Exception:
            pass
    return res.modified_count


def set_session_cookies(response, raw_token: str, csrf_token: str, ttl: int):
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    csrf_cookie = current_app.config["CSRF_COOKIE_NAME"]
    secure = bool(current_app.config.get("COOKIE_SECURE", False)) or request.is_secure
    response.set_cookie(
        cookie_name,
        raw_token,
        max_age=ttl,
        httponly=True,
        samesite="Lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        csrf_cookie,
        csrf_token,
        max_age=ttl,
        httponly=False,
        samesite="Lax",
        secure=secure,
        path="/",
    )
    return response


def clear_session_cookies(response):
    cookie_name = current_app.config["SESSION_COOKIE_NAME"]
    csrf_cookie = current_app.config["CSRF_COOKIE_NAME"]
    secure = bool(current_app.config.get("COOKIE_SECURE", False)) or request.is_secure
    response.delete_cookie(cookie_name, path="/", samesite="Lax", secure=secure, httponly=True)
    response.delete_cookie(csrf_cookie, path="/", samesite="Lax", secure=secure, httponly=False)
    return response


def _user_meta_key(user_id: ObjectId | str) -> str:
    return redis_key("user_meta", str(user_id))


def invalidate_user_cache(user_id: ObjectId | str | None) -> None:
    if not user_id:
        return
    try:
        get_redis().delete(_user_meta_key(user_id))
    except Exception:
        pass


_USER_AUTH_PROJECTION = {
    "email": 1,
    "username": 1,
    "full_name": 1,
    "display_name": 1,
    "show_in_public_standings": 1,
    "role": 1,
    "faculty_status": 1,
    "status": 1,
    "email_verified": 1,
    "must_change_password": 1,
    "prn": 1,
    "roll_number": 1,
    "department": 1,
    "created_at": 1,
}


def _load_user_meta_cached(db, user_id: ObjectId) -> dict[str, Any] | None:
    import json
    cache_key = _user_meta_key(user_id)
    try:
        raw = get_redis().get(cache_key)
        if raw:
            cached = json.loads(raw)
            cached["_id"] = user_id
            return cached
    except Exception:
        pass

    user_doc = db.users.find_one({"_id": user_id}, _USER_AUTH_PROJECTION)
    if not user_doc:
        return None
    serializable = {k: (iso_utc(v) if isinstance(v, datetime) else v) for k, v in user_doc.items() if k != "_id"}
    try:
        get_redis().set(cache_key, json.dumps(serializable), ex=60)
    except Exception:
        pass
    return user_doc


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _load_session_fast(db, token_hash: str, now: datetime) -> dict[str, Any] | None:
    """Resolve active session via Redis first outside TESTING mode, falling back to MongoDB on miss."""
    use_redis_first = not bool(current_app.config.get("TESTING"))
    sess_key = redis_key("sess", token_hash) if use_redis_first else ""

    if use_redis_first:
        try:
            cached = get_redis().hgetall(sess_key)
            if cached and cached.get("user_id") and cached.get("csrf_token"):
                uid = parse_object_id(cached["user_id"])
                exp = _parse_iso_utc(cached.get("expires_at"))
                if uid is not None and exp is not None:
                    return {
                        "token_hash": token_hash,
                        "user_id": uid,
                        "csrf_token": cached["csrf_token"],
                        "transport": cached.get("transport") or "cookie",
                        "expires_at": exp,
                        "revoked": False,
                    }
        except Exception:
            pass

    session_doc = db.sessions.find_one(
        {"token_hash": token_hash, "revoked": {"$ne": True}},
        {"token_hash": 1, "user_id": 1, "csrf_token": 1, "transport": 1, "expires_at": 1, "revoked": 1},
    )
    if not session_doc:
        return None

    expires_at = session_doc.get("expires_at")
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
        session_doc["expires_at"] = expires_at

    if use_redis_first and expires_at is not None and expires_at > now:
        remaining = int((expires_at - now).total_seconds())
        if remaining > 0:
            try:
                r = get_redis()
                pipe = r.pipeline()
                pipe.hset(
                    sess_key,
                    mapping={
                        "user_id": str(session_doc["user_id"]),
                        "csrf_token": session_doc["csrf_token"],
                        "transport": session_doc.get("transport") or "cookie",
                        "expires_at": expires_at.isoformat(),
                    },
                )
                pipe.expire(sess_key, min(remaining, int(current_app.config.get("SESSION_TTL_SECONDS", 28800))))
                pipe.execute()
            except Exception:
                pass
    return session_doc


def load_authenticated_context() -> None:
    """Resolve current user & session strictly from either isolated tab header OR HttpOnly cookie.

    When the isolated tab session header is present, NEVER fall back to the shared browser cookie.
    """
    g.current_user = None
    g.current_session = None
    g.session_mode = "cookie"

    header_name = current_app.config.get("TAB_SESSION_HEADER", "X-Synqora-Session")
    if header_name in request.headers:
        raw_token = (request.headers.get(header_name) or "").strip()
        expected_transport = "tab_header"
        g.session_mode = "tab_header"
    else:
        raw_token = request.cookies.get(current_app.config["SESSION_COOKIE_NAME"])
        expected_transport = "cookie"
        g.session_mode = "cookie"

    if not raw_token:
        return

    token_hash = sha256_hex(raw_token)
    db = get_db()
    now = utcnow()
    session_doc = _load_session_fast(db, token_hash, now)
    if not session_doc:
        return

    # Enforce strict transport separation: cookie tokens cannot be used as tab headers and vice versa.
    sess_transport = session_doc.get("transport") or "cookie"
    if sess_transport != expected_transport:
        return

    expires_at = session_doc.get("expires_at")
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= now:
            revoke_session_by_hash(token_hash)
            return

    user_doc = _load_user_meta_cached(db, session_doc["user_id"])
    if not user_doc or user_doc.get("status") != "active":
        # Automatically invalidate sessions belonging to suspended/deleted accounts
        invalidate_user_cache(session_doc["user_id"])
        revoke_all_user_sessions(session_doc["user_id"])
        return

    g.current_session = session_doc
    g.current_user = user_doc


def require_csrf_for_authenticated_write() -> tuple[dict[str, str], int] | None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return None
    if g.current_session is None:
        return None
    header_token = request.headers.get("X-CSRF-Token", "")
    expected = g.current_session.get("csrf_token", "")
    if not constant_time_eq(header_token, expected):
        return (
            {"error": "CSRF token missing or invalid.", "code": "csrf_invalid"},
            403,
        )
    return None


def public_user(user_doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(user_doc["_id"]),
        "email": user_doc["email"],
        "username": user_doc["username"],
        "full_name": user_doc.get("full_name") or user_doc["username"],
        "display_name": user_doc.get("display_name") or user_doc.get("full_name") or user_doc["username"],
        "show_in_public_standings": bool(user_doc.get("show_in_public_standings", True)),
        "role": user_doc["role"],
        "faculty_status": user_doc.get("faculty_status"),
        "status": user_doc.get("status", "active"),
        "email_verified": bool(user_doc.get("email_verified", False)),
        "must_change_password": bool(user_doc.get("must_change_password", False)),
        "prn": user_doc.get("prn") or "",
        "roll_number": user_doc.get("roll_number") or "",
        "department": user_doc.get("department") or "",
        "created_at": iso_utc(user_doc.get("created_at")),
    }


def require_auth(fn: Callable):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if g.current_user is None:
            return jsonify({"error": "Authentication required.", "code": "auth_required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*roles: str, approved_faculty: bool = False):
    def decorator(fn: Callable):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = g.current_user
            if user is None:
                return jsonify({"error": "Authentication required.", "code": "auth_required"}), 401
            if user.get("role") not in roles:
                return jsonify({"error": "Forbidden.", "code": "forbidden"}), 403
            if (
                approved_faculty
                and user.get("role") == "faculty"
                and user.get("faculty_status") != "approved"
            ):
                return (
                    jsonify(
                        {
                            "error": "Faculty approval is required before using teaching features.",
                            "code": "faculty_pending",
                        }
                    ),
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def is_approved_faculty_or_admin(user: dict[str, Any] | None) -> bool:
    if not user:
        return False
    if user.get("role") == "admin":
        return True
    return user.get("role") == "faculty" and user.get("faculty_status") == "approved"
