"""Pytest configuration using isolated codezero_test DB and codezero_test: Redis namespace."""

from __future__ import annotations

import os
import re
import pytest

from backend.app import create_app
from backend.db_indexes import ensure_indexes
from backend.security import hash_password, normalize_email, normalize_username, utcnow

OTP_RE = re.compile(r"\b(\d{6})\b")


@pytest.fixture(scope="session")
def _base_app():
    test_db = os.environ.get("TEST_MONGO_DB", "codezero_test")
    test_ns = os.environ.get("TEST_REDIS_NAMESPACE", "codezero_test")
    if test_db in {"codezero", "prod", "production"}:
        raise RuntimeError(f"Refusing to run tests against non-test DB '{test_db}'.")

    application = create_app(
        {
            "TESTING": True,
            "APP_ENV": "test",
            "MONGO_DB": test_db,
            "REDIS_NAMESPACE": test_ns,
            "SECRET_KEY": "pytest-secret-key-not-for-production",
            "COOKIE_SECURE": False,
            "ALLOW_LOCAL_SEED": True,
            "RUNNER_URL": "",
            "RUNNER_TOKEN": "",
        }
    )
    ensure_indexes(application.extensions["mongo_db"])
    yield application
    application.extensions["mongo_client"].close()
    application.extensions["redis_client"].close()


@pytest.fixture()
def app(_base_app):
    test_ns = _base_app.config["REDIS_NAMESPACE"]
    db = _base_app.extensions["mongo_db"]
    for name in db.list_collection_names():
        if not name.startswith("system."):
            db[name].delete_many({})

    r = _base_app.extensions["redis_client"]
    keys = list(r.scan_iter(match=f"{test_ns}:*"))
    if keys:
        r.delete(*keys)

    # Reset per-test mutable extensions (runner fixture & local mail capture hook).
    _base_app.extensions.pop("runner_adapter", None)
    mailbox: list[dict[str, str]] = []

    def _capture(to_addr: str, subject: str, body: str) -> None:
        m = OTP_RE.search(body)
        mailbox.append({"to": to_addr, "subject": subject, "body": body, "otp": m.group(1) if m else ""})

    _base_app.extensions["mail_transport"] = _capture
    _base_app.extensions["test_mailbox"] = mailbox

    yield _base_app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def mailbox(app):
    return app.extensions["test_mailbox"]


def make_user(app, email: str, username: str, password: str = "Passw0rd1!", role: str = "student", faculty_status=None, status: str = "active"):
    db = app.extensions["mongo_db"]
    now = utcnow()
    doc = {
        "email": normalize_email(email),
        "email_norm": normalize_email(email),
        "username": username,
        "username_norm": normalize_username(username),
        "full_name": username.title(),
        "display_name": username.title(),
        "show_in_public_standings": True,
        "password_hash": hash_password(password),
        "role": role,
        "faculty_status": faculty_status,
        "status": status,
        "email_verified": True,
        "created_at": now,
        "verified_at": now,
    }
    res = db.users.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


def login_client(app, email: str, password: str = "Passw0rd1!"):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"identifier": email, "password": password})
    assert r.status_code == 200, r.get_data(as_text=True)
    csrf = r.get_json()["csrf_token"]
    return c, {"X-CSRF-Token": csrf}
