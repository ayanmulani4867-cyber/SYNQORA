"""Phase 03 tests: OTP verification, role gates, CSRF, password reset, suspension."""

from __future__ import annotations

from backend.extensions import redis_key
from backend.services.mail_service import MailDeliveryError
from backend.tests.conftest import login_client, make_user


def test_register_verify_resend_and_duplicate_final(app, client, mailbox):
    # Role escalation to admin must be rejected server-side.
    bad = client.post(
        "/api/auth/register",
        json={"email": "bad@example.com", "username": "badadmin", "password": "Password1", "role": "admin"},
    )
    assert bad.status_code == 400

    # Valid student registration stays out of users collection until OTP verified.
    res = client.post(
        "/api/auth/register",
        json={"email": "Student1@Example.com", "username": "student_one", "password": "Password1", "role": "student"},
    )
    assert res.status_code == 201
    assert app.extensions["mongo_db"].users.count_documents({"email_norm": "student1@example.com"}) == 0
    assert len(mailbox) == 1
    first_otp = mailbox[0]["otp"]
    assert len(first_otp) == 6

    # Immediate resend must hit 60s cooldown.
    cd = client.post("/api/auth/resend", json={"email": "student1@example.com"})
    assert cd.status_code == 429

    # Wrong OTP fails and decrements attempts.
    wrong_otp = "000000" if first_otp != "000000" else "999999"
    w = client.post("/api/auth/verify", json={"email": "student1@example.com", "code": wrong_otp})
    assert w.status_code == 400

    # Valid OTP activates once.
    ok = client.post("/api/auth/verify", json={"email": "student1@example.com", "code": first_otp})
    assert ok.status_code == 200
    assert ok.get_json()["user"]["role"] == "student"

    # Duplicate final verification request is handled safely (idempotent).
    dup = client.post("/api/auth/verify", json={"email": "student1@example.com", "code": first_otp})
    assert dup.status_code == 200
    assert dup.get_json()["already_verified"] is True

    # Duplicate registration returns 409.
    dup_reg = client.post(
        "/api/auth/register",
        json={"email": "student1@example.com", "username": "other_name", "password": "Password1"},
    )
    assert dup_reg.status_code == 409


def test_otp_attempt_cap_and_expiry_and_mail_failure(app, client, mailbox):
    res = client.post(
        "/api/auth/register",
        json={"email": "cap@example.com", "username": "cap_user", "password": "Password1"},
    )
    assert res.status_code == 201
    real_otp = mailbox[-1]["otp"]
    bad_otp = "111111" if real_otp != "111111" else "222222"

    for _ in range(5):
        r = client.post("/api/auth/verify", json={"email": "cap@example.com", "code": bad_otp})
        assert r.status_code == 400

    # Even real OTP fails once 5 attempts invalidated the key.
    locked = client.post("/api/auth/verify", json={"email": "cap@example.com", "code": real_otp})
    assert locked.status_code == 400

    # Simulate mail failure on registration -> returns 503 and stores no active OTP.
    def _fail(_to, _subj, _body):
        raise MailDeliveryError("SMTP unavailable")

    app.extensions["mail_transport"] = _fail
    mf = client.post(
        "/api/auth/register",
        json={"email": "mailfail@example.com", "username": "mailfail_u", "password": "Password1"},
    )
    assert mf.status_code == 503
    assert app.extensions["mongo_db"].users.count_documents({"email_norm": "mailfail@example.com"}) == 0


def test_pending_faculty_gate_admin_approval_and_csrf(app, mailbox):
    make_user(app, "admin@example.com", "admin_u", role="admin")
    client = app.test_client()
    r = client.post(
        "/api/auth/register",
        json={"email": "prof@example.com", "username": "prof_u", "password": "Password1", "role": "faculty"},
    )
    assert r.status_code == 201
    otp = mailbox[-1]["otp"]
    assert client.post("/api/auth/verify", json={"email": "prof@example.com", "code": otp}).status_code == 200

    fac_client, fac_csrf = login_client(app, "prof@example.com", "Password1")
    # Missing CSRF rejected on authenticated write
    no_csrf = fac_client.post("/api/batches", json={"name": "Batch X"})
    assert no_csrf.status_code == 403

    # Pending faculty blocked from creating batches/tests/problems
    blocked = fac_client.post("/api/batches", json={"name": "Batch X"}, headers=fac_csrf)
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "faculty_pending"

    # Admin approves faculty
    admin_client, admin_csrf = login_client(app, "admin@example.com")
    queue = admin_client.get("/api/admin/faculty-requests?status=pending").get_json()["items"]
    assert len(queue) == 1
    req_id = queue[0]["id"]
    appr = admin_client.post(f"/api/admin/faculty-requests/{req_id}/approve", headers=admin_csrf)
    assert appr.status_code == 200
    assert appr.get_json()["user"]["faculty_status"] == "approved"

    # Now faculty can create a batch
    ok = fac_client.post("/api/batches", json={"name": "SE-A"}, headers=fac_csrf)
    assert ok.status_code == 201

    # Audit log recorded the approval
    logs = admin_client.get("/api/admin/audit-logs").get_json()["items"]
    assert any(l["action"] == "admin.faculty_approved" for l in logs)


def test_password_reset_and_suspension_revokes_sessions(app, mailbox):
    make_user(app, "admin@example.com", "admin_u", role="admin")
    u = make_user(app, "alice@example.com", "alice_u", password="Password1")

    alice_c, alice_csrf = login_client(app, "alice@example.com", "Password1")
    assert alice_c.get("/api/auth/me").get_json()["authenticated"] is True

    # Forgot password returns neutral 200 even for nonexistent accounts
    anon = app.test_client()
    assert anon.post("/api/auth/forgot-password", json={"email": "nobody@example.com"}).status_code == 200
    assert anon.post("/api/auth/forgot-password", json={"email": "alice@example.com"}).status_code == 200
    reset_otp = mailbox[-1]["otp"]

    # Reset revokes existing session
    rr = anon.post(
        "/api/auth/reset-password",
        json={"email": "alice@example.com", "code": reset_otp, "new_password": "NewPassword2"},
    )
    assert rr.status_code == 200
    assert alice_c.get("/api/auth/me").get_json()["authenticated"] is False

    # Sign in with new password, then admin suspends -> session immediately revoked
    alice_c2, _ = login_client(app, "alice@example.com", "NewPassword2")
    admin_c, admin_csrf = login_client(app, "admin@example.com")
    susp = admin_c.post(f"/api/admin/users/{u['_id']}/suspend", json={"reason": "Policy"}, headers=admin_csrf)
    assert susp.status_code == 200
    assert susp.get_json()["revoked_sessions"] >= 1
    assert alice_c2.get("/api/auth/me").get_json()["authenticated"] is False
