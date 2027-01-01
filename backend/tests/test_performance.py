"""Performance, compression, caching, projection, and index regression tests."""

from __future__ import annotations

import gzip
import json

from backend.extensions import redis_key
from backend.services.problem_service import seed_sum_of_two_integers
from backend.tests.conftest import login_client, make_user


def test_gzip_compression_and_auth_breach_exclusion(app):
    make_user(app, "alice@example.com", "alice_u", role="student")
    with app.app_context():
        for i in range(4):
            seed_sum_of_two_integers() if i == 0 else None
        db = app.extensions["mongo_db"]
        base = db.problems.find_one({"visibility": "public"})
        extra = []
        for i in range(10):
            d = {k: v for k, v in base.items() if k != "_id"}
            d["title"] = f"Extra Problem {i}"
            d["slug"] = f"extra-{i}"
            extra.append(d)
        db.problems.insert_many(extra)

    c, _ = login_client(app, "alice@example.com")
    r_probs = c.get("/api/problems?scope=public&limit=12", headers={"Accept-Encoding": "gzip"})
    assert r_probs.status_code == 200
    assert r_probs.headers.get("Content-Encoding") == "gzip"
    assert "Accept-Encoding" in r_probs.headers.get("Vary", "")
    decoded = json.loads(gzip.decompress(r_probs.get_data()))
    assert len(decoded["items"]) == 11
    # List summary must omit bulky problem statements/samples.
    assert "statement" not in decoded["items"][0]
    assert "sample_cases" not in decoded["items"][0]

    # Detail endpoint still returns full problem fields.
    pid = decoded["items"][0]["id"]
    detail = c.get(f"/api/problems/{pid}").get_json()["problem"]
    assert "statement" in detail and "sample_cases" in detail

    # /api/auth/* responses must NOT be gzip-compressed (BREACH defense).
    r_me = c.get("/api/auth/me", headers={"Accept-Encoding": "gzip"})
    assert r_me.status_code == 200
    assert r_me.headers.get("Content-Encoding") != "gzip"


def test_user_meta_redis_cache_never_stores_password_hash_and_invalidates(app):
    make_user(app, "admin@example.com", "admin_u", role="admin")
    stu = make_user(app, "bob@example.com", "bob_u", role="student")

    bob_c, _ = login_client(app, "bob@example.com")
    assert bob_c.get("/api/auth/me").get_json()["user"]["username"] == "bob_u"

    with app.app_context():
        raw = app.extensions["redis_client"].get(redis_key("user_meta", str(stu["_id"])))
        assert raw is not None
        assert "password_hash" not in raw

    # Admin suspends Bob -> user_meta cache & sessions must invalidate immediately.
    adm_c, adm_csrf = login_client(app, "admin@example.com")
    assert adm_c.post(f"/api/admin/users/{stu['_id']}/suspend", json={"reason": "test"}, headers=adm_csrf).status_code == 200
    assert bob_c.get("/api/auth/me").get_json()["authenticated"] is False


def test_hot_queries_use_compound_indexes_without_in_memory_sort(app):
    db = app.extensions["mongo_db"]
    u = make_user(app, "idx@example.com", "idx_u")
    p_exp = db.problems.find({"visibility": "public", "status": "published"}).sort("updated_at", -1).limit(12).explain()
    s_exp = db.submissions.find({"user_id": u["_id"], "scope": "practice"}).sort("received_at", -1).limit(30).explain()
    assert "SORT" not in json.dumps(p_exp["queryPlanner"]["winningPlan"])
    assert "IXSCAN" in json.dumps(p_exp["queryPlanner"]["winningPlan"])
    assert "SORT" not in json.dumps(s_exp["queryPlanner"]["winningPlan"])
    assert "IXSCAN" in json.dumps(s_exp["queryPlanner"]["winningPlan"])
