"""Comprehensive tests for multi-user authentication & session isolation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from backend.extensions import redis_key
from backend.security import sha256_hex, utcnow
from backend.services.auth_service import ensure_bootstrap_admin
from backend.tests.conftest import login_client, make_user


def test_multi_user_cookie_sessions_are_fully_independent(app):
    make_user(app, "alice@example.com", "alice_u", role="student")
    make_user(app, "bob@example.com", "bob_u", role="student")

    alice_c, alice_csrf = login_client(app, "alice@example.com")
    bob_c, bob_csrf = login_client(app, "bob@example.com")

    # Both remain independently authenticated across repeated refreshes.
    for _ in range(2):
        me_a = alice_c.get("/api/auth/me")
        me_b = bob_c.get("/api/auth/me")
        assert me_a.status_code == 200
        assert me_b.status_code == 200
        assert me_a.get_json()["user"]["username"] == "alice_u"
        assert me_b.get_json()["user"]["username"] == "bob_u"
        assert me_a.get_json()["session_mode"] == "cookie"
        assert me_b.get_json()["session_mode"] == "cookie"

        # Cache-isolation headers must be present on all API responses.
        assert me_a.headers.get("Cache-Control") == "no-store, private"
        assert me_a.headers.get("Pragma") == "no-cache"
        vary_tokens = {v.strip() for v in me_a.headers.get("Vary", "").split(",")}
        assert "Cookie" in vary_tokens
        assert "X-Synqora-Session" in vary_tokens

    # Logging out A must NOT affect B.
    out_a = alice_c.post("/api/auth/logout", headers=alice_csrf)
    assert out_a.status_code == 200
    assert alice_c.get("/api/auth/me").get_json()["authenticated"] is False
    assert bob_c.get("/api/auth/me").get_json()["user"]["username"] == "bob_u"

    # Re-login A, then logging out B must NOT affect A.
    alice_c2, _ = login_client(app, "alice@example.com")
    out_b = bob_c.post("/api/auth/logout", headers=bob_csrf)
    assert out_b.status_code == 200
    assert bob_c.get("/api/auth/me").get_json()["authenticated"] is False
    assert alice_c2.get("/api/auth/me").get_json()["user"]["username"] == "alice_u"


def test_same_browser_isolated_tab_session_strict_separation(app):
    make_user(app, "alice@example.com", "alice_u", role="student")
    make_user(app, "bob@example.com", "bob_u", role="student")

    # Simulate a shared browser jar holding Alice's HttpOnly cookie.
    shared_browser, alice_csrf = login_client(app, "alice@example.com")
    alice_cookie_val = next(
        c.value for c in shared_browser._cookies.values() if c.key == app.config["SESSION_COOKIE_NAME"]
    )

    # Tab 2 logs in as Bob with isolated=True (must NOT overwrite Alice's cookie).
    r_bob = shared_browser.post(
        "/api/auth/login",
        json={"identifier": "bob@example.com", "password": "Passw0rd1!", "isolated": True},
        headers=alice_csrf,
    )
    assert r_bob.status_code == 200
    bob_data = r_bob.get_json()
    assert bob_data["session_mode"] == "tab_header"
    assert bob_data["user"]["username"] == "bob_u"
    bob_token = bob_data["session_token"]
    bob_headers = {"X-Synqora-Session": bob_token, "X-CSRF-Token": bob_data["csrf_token"]}

    # Refreshing Tab 1 (no header) still returns Alice; Tab 2 (header) returns Bob.
    assert shared_browser.get("/api/auth/me").get_json()["user"]["username"] == "alice_u"
    me_bob = shared_browser.get("/api/auth/me", headers={"X-Synqora-Session": bob_token}).get_json()
    assert me_bob["user"]["username"] == "bob_u"
    assert me_bob["session_mode"] == "tab_header"

    # Cross-transport replay MUST be rejected.
    replay_cookie_as_header = shared_browser.get(
        "/api/auth/me", headers={"X-Synqora-Session": alice_cookie_val}
    )
    assert replay_cookie_as_header.get_json()["authenticated"] is False

    bob_as_cookie_client = app.test_client()
    bob_as_cookie_client.set_cookie(app.config["SESSION_COOKIE_NAME"], bob_token)
    assert bob_as_cookie_client.get("/api/auth/me").get_json()["authenticated"] is False

    # Invalid X-Synqora-Session header MUST NOT fall back to Alice's valid cookie.
    bad_hdr = shared_browser.get("/api/auth/me", headers={"X-Synqora-Session": "forged-invalid-token"})
    assert bad_hdr.get_json()["authenticated"] is False
    assert bad_hdr.get_json()["session_mode"] == "tab_header"

    # /api/auth/csrf in tab_header mode must not overwrite shared CSRF cookie.
    csrf_resp = shared_browser.get("/api/auth/csrf", headers={"X-Synqora-Session": bob_token})
    assert csrf_resp.status_code == 200
    assert csrf_resp.get_json()["csrf_token"] == bob_data["csrf_token"]
    assert "Set-Cookie" not in csrf_resp.headers

    # Logging out isolated Tab 2 revokes ONLY Bob and leaves Alice's cookie intact.
    out_bob = shared_browser.post("/api/auth/logout", headers=bob_headers)
    assert out_bob.status_code == 200
    assert "Set-Cookie" not in out_bob.headers
    assert shared_browser.get("/api/auth/me", headers={"X-Synqora-Session": bob_token}).get_json()["authenticated"] is False
    assert shared_browser.get("/api/auth/me").get_json()["user"]["username"] == "alice_u"


def test_session_fixation_invalid_and_expired_sessions(app):
    make_user(app, "alice@example.com", "alice_u", role="student")
    make_user(app, "bob@example.com", "bob_u", role="student")

    c, csrf_a = login_client(app, "alice@example.com")
    old_cookie_token = next(
        ck.value for ck in c._cookies.values() if ck.key == app.config["SESSION_COOKIE_NAME"]
    )
    old_hash = sha256_hex(old_cookie_token)

    # Re-logging in via cookie mode on the same jar MUST revoke old_cookie_token in Mongo & Redis.
    r2 = c.post(
        "/api/auth/login",
        json={"identifier": "bob@example.com", "password": "Passw0rd1!"},
        headers=csrf_a,
    )
    assert r2.status_code == 200
    assert c.get("/api/auth/me").get_json()["user"]["username"] == "bob_u"

    db = app.extensions["mongo_db"]
    old_doc = db.sessions.find_one({"token_hash": old_hash})
    assert old_doc is not None and old_doc["revoked"] is True
    with app.app_context():
        assert app.extensions["redis_client"].exists(redis_key("sess", old_hash)) == 0

    # Replaying the revoked old cookie returns unauthenticated / 401.
    replay = app.test_client()
    replay.set_cookie(app.config["SESSION_COOKIE_NAME"], old_cookie_token)
    assert replay.get("/api/auth/me").get_json()["authenticated"] is False
    assert replay.get("/api/dashboard/student").status_code == 401

    # Expired session is rejected and purged from Redis.
    bob_token = next(
        ck.value for ck in c._cookies.values() if ck.key == app.config["SESSION_COOKIE_NAME"]
    )
    bob_hash = sha256_hex(bob_token)
    db.sessions.update_one(
        {"token_hash": bob_hash},
        {"$set": {"expires_at": utcnow() - timedelta(minutes=5)}},
    )
    assert c.get("/api/auth/me").get_json()["authenticated"] is False
    assert c.get("/api/dashboard/student").status_code == 401
    assert db.sessions.find_one({"token_hash": bob_hash})["revoked"] is True
    with app.app_context():
        assert app.extensions["redis_client"].exists(redis_key("sess", bob_hash)) == 0


def test_authorization_idor_and_private_topic_isolation(app):
    make_user(app, "admin@example.com", "admin_u", role="admin")
    fac_a = make_user(app, "faca@example.com", "fac_a", role="faculty", faculty_status="approved")
    fac_b = make_user(app, "facb@example.com", "fac_b", role="faculty", faculty_status="approved")
    stu_a = make_user(app, "stua@example.com", "stu_a", role="student")
    stu_b = make_user(app, "stub@example.com", "stu_b", role="student")

    fa_c, fa_csrf = login_client(app, "faca@example.com")
    fb_c, fb_csrf = login_client(app, "facb@example.com")
    sa_c, sa_csrf = login_client(app, "stua@example.com")
    sb_c, sb_csrf = login_client(app, "stub@example.com")
    adm_c, adm_csrf = login_client(app, "admin@example.com")

    # Normal user & faculty denied admin API.
    assert sa_c.get("/api/admin/users").status_code == 403
    assert fa_c.get("/api/admin/users").status_code == 403
    assert adm_c.get("/api/admin/users").status_code == 200

    # Faculty A creates a private problem with a unique secret topic.
    p_res = fa_c.post(
        "/api/problems",
        json={
            "title": "Faculty A Secret Problem",
            "statement": "Solve secret.",
            "input_format": "One integer",
            "output_format": "One integer",
            "difficulty": "easy",
            "topic": "secret-topic-alpha-99",
            "allowed_languages": ["python"],
            "sample_cases": [{"input": "1", "output": "1"}],
            "hidden_cases": [{"input": "2", "output": "2"}],
            "visibility": "private",
        },
        headers=fa_csrf,
    )
    assert p_res.status_code == 201, p_res.get_data(as_text=True)
    prob_id = p_res.get_json()["problem"]["id"]

    # Faculty B and students cannot see Faculty A's private problem OR its topic name.
    assert fb_c.get(f"/api/problems/{prob_id}").status_code in {403, 404}
    assert sa_c.get(f"/api/problems/{prob_id}").status_code in {403, 404}
    fb_list = fb_c.get("/api/problems?scope=mine").get_json()
    assert "secret-topic-alpha-99" not in fb_list.get("topics", [])
    pub_list = sa_c.get("/api/problems").get_json()
    assert "secret-topic-alpha-99" not in pub_list.get("topics", [])

    # Seed a published public problem so both students can write independent practice drafts.
    from backend.services.problem_service import seed_sum_of_two_integers
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pub_prob_id = seeded["problem_id"]

    assert sa_c.put(
        "/api/drafts",
        json={
            "context_type": "practice",
            "context_id": "global",
            "problem_id": pub_prob_id,
            "language": "python",
            "source": "print('ALICE_PRIVATE_DRAFT')",
            "base_revision": 0,
        },
        headers=sa_csrf,
    ).status_code == 200

    # Student B gets blank draft (never Student A's draft).
    sb_draft = sb_c.get(
        f"/api/drafts?context_type=practice&context_id=global&problem_id={pub_prob_id}&language=python"
    ).get_json()["draft"]
    assert sb_draft["source"] == ""

    # Exam draft isolation: non-member student cannot read exam drafts.
    t_res = fa_c.post(
        "/api/tests",
        json={
            "title": "Private Exam",
            "questions": [{"problem_id": prob_id, "marks": 10}],
            "duration_minutes": 30,
            "scoring_mode": "partial",
            "publish_now": True,
        },
        headers=fa_csrf,
    )
    assert t_res.status_code in {200, 201}, t_res.get_data(as_text=True)
    test_id = t_res.get_json()["test"]["id"]
    denied_exam_draft = sb_c.get(
        f"/api/drafts?context_type=exam&context_id={test_id}&problem_id={prob_id}&language=python"
    )
    assert denied_exam_draft.status_code == 403

    # Also verify private batch isolation.
    b_res = fa_c.post("/api/batches", json={"name": "Batch Alpha"}, headers=fa_csrf)
    assert b_res.status_code == 201
    batch_id = b_res.get_json()["batch"]["id"]
    assert fb_c.get(f"/api/batches/{batch_id}").status_code in {403, 404}
    assert sa_c.get(f"/api/batches/{batch_id}").status_code in {403, 404}

    assert str(fac_a["_id"]) != str(fac_b["_id"])
    assert str(stu_a["_id"]) != str(stu_b["_id"])
    assert adm_c.get("/api/admin/audit-logs").status_code == 200


def test_bootstrap_admin_idempotent_and_force_password_change(app):
    db = app.extensions["mongo_db"]
    cfg = {
        "BOOTSTRAP_ADMIN_USERNAME": "rootadmin",
        "BOOTSTRAP_ADMIN_EMAIL": "rootadmin@example.com",
        "BOOTSTRAP_ADMIN_PASSWORD": "InitTest99!Password",
        "BOOTSTRAP_ADMIN_FULL_NAME": "SYNQORA Root Admin",
    }

    first = ensure_bootstrap_admin(db, cfg)
    second = ensure_bootstrap_admin(db, cfg)
    assert first["created"] is True
    assert second["created"] is False
    assert second["reason"] == "already_exists"
    assert db.users.count_documents({"role": "admin"}) == 1

    admin_doc = db.users.find_one({"username_norm": "rootadmin"})
    assert admin_doc is not None
    assert admin_doc["must_change_password"] is True
    assert "InitTest99!Password" not in admin_doc["password_hash"]
    assert admin_doc["password_hash"].startswith("scrypt:")

    # Admin logs in -> must_change_password is True -> blocked from protected APIs until rotated.
    adm_c, adm_csrf = login_client(app, "rootadmin", "InitTest99!Password")
    old_token = next(
        ck.value for ck in adm_c._cookies.values() if ck.key == app.config["SESSION_COOKIE_NAME"]
    )
    me = adm_c.get("/api/auth/me").get_json()
    assert me["authenticated"] is True
    assert me["user"]["must_change_password"] is True

    blocked = adm_c.get("/api/admin/users")
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == "password_change_required"

    # Reusing the same password must be rejected.
    reuse = adm_c.post(
        "/api/auth/change-password",
        json={"current_password": "InitTest99!Password", "new_password": "InitTest99!Password"},
        headers=adm_csrf,
    )
    assert reuse.status_code == 400

    # Valid password change rotates session, revokes old session, clears flag, and unlocks admin API.
    changed = adm_c.post(
        "/api/auth/change-password",
        json={"current_password": "InitTest99!Password", "new_password": "RotatedAdmin88!New"},
        headers=adm_csrf,
    )
    assert changed.status_code == 200
    assert changed.get_json()["user"]["must_change_password"] is False

    replay_old = app.test_client()
    replay_old.set_cookie(app.config["SESSION_COOKIE_NAME"], old_token)
    assert replay_old.get("/api/auth/me").get_json()["authenticated"] is False

    assert adm_c.get("/api/admin/users").status_code == 200


def test_simultaneous_users_concurrent_requests_no_leakage(app):
    users = [
        make_user(app, f"user{i}@example.com", f"user_{i}", role="student")
        for i in range(10)
    ]

    def _run_user_flow(idx: int):
        email = f"user{idx}@example.com"
        expected_username = f"user_{idx}"
        c, csrf = login_client(app, email)
        for _ in range(3):
            me = c.get("/api/auth/me").get_json()
            assert me["authenticated"] is True
            assert me["user"]["username"] == expected_username
            dash = c.get("/api/dashboard/student")
            assert dash.status_code == 200
        # Test isolated tab login in parallel too
        iso = app.test_client()
        r = iso.post(
            "/api/auth/login",
            json={"identifier": email, "password": "Passw0rd1!", "isolated": True},
        )
        assert r.status_code == 200
        tok = r.get_json()["session_token"]
        me_iso = iso.get("/api/auth/me", headers={"X-Synqora-Session": tok}).get_json()
        assert me_iso["user"]["username"] == expected_username
        iso.post(
            "/api/auth/logout",
            headers={"X-Synqora-Session": tok, "X-CSRF-Token": r.get_json()["csrf_token"]},
        )
        # Original cookie session remains unaffected.
        assert c.get("/api/auth/me").get_json()["user"]["username"] == expected_username
        c.post("/api/auth/logout", headers=csrf)
        return expected_username

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_run_user_flow, range(len(users))))
    assert sorted(results) == sorted(f"user_{i}" for i in range(10))
