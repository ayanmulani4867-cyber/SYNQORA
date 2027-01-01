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


def test_redis_first_session_lookup_and_revocation(app):
    from backend.security import _load_session_fast, create_session, revoke_session_by_hash, utcnow

    u = make_user(app, "fast@example.com", "fast_u", role="student")
    orig_testing = app.config["TESTING"]
    try:
        with app.test_request_context("/api/auth/me"):
            sess = create_session(u, transport="cookie")
            token_hash = sess["token_hash"]
            db = app.extensions["mongo_db"]
            app.config["TESTING"] = False

            # Hit must come straight from Redis even if Mongo find_one is not needed.
            class _NoMongo:
                class sessions:
                    @staticmethod
                    def find_one(*_a, **_kw):
                        raise AssertionError("MongoDB should not be queried on Redis session hit")

            resolved = _load_session_fast(_NoMongo(), token_hash, utcnow())
            assert resolved is not None
            assert resolved["user_id"] == u["_id"]
            assert resolved["transport"] == "cookie"
            assert resolved["csrf_token"] == sess["csrf_token"]

            # Revoke deletes Redis key immediately -> subsequent lookup checks Mongo and rejects.
            revoke_session_by_hash(token_hash)
            assert _load_session_fast(db, token_hash, utcnow()) is None
    finally:
        app.config["TESTING"] = orig_testing


def test_public_catalog_cache_and_invalidation(app):
    from backend.services.problem_service import get_public_problems_catalog, _invalidate_public_topics_cache

    orig_testing = app.config["TESTING"]
    try:
        with app.app_context():
            seed_sum_of_two_integers()
            app.config["TESTING"] = False
            _invalidate_public_topics_cache()
            items1, topics1 = get_public_problems_catalog()
            assert len(items1) == 1
            assert "Basics" in topics1

            # Subsequent call serves from in-process TTL cache without hitting Mongo.
            class _NoDb:
                class problems:
                    @staticmethod
                    def find(*_a, **_kw):
                        raise AssertionError("MongoDB should not be queried on public catalog cache hit")

            items2, topics2 = get_public_problems_catalog(db=_NoDb())
            assert items2 == items1 and topics2 == topics1

            # Invalidation clears both in-process and Redis keys.
            _invalidate_public_topics_cache()
            items3, _ = get_public_problems_catalog()
            assert len(items3) == 1
    finally:
        app.config["TESTING"] = orig_testing


def test_singleflight_cache_prevents_stampede_and_emits_server_timing(app):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor
    from backend.cache_utils import cache_delete, cache_get_or_compute

    calls = 0
    lock = threading.Lock()

    def _slow_compute():
        nonlocal calls
        time.sleep(0.05)
        with lock:
            calls += 1
        return {"value": 42}

    key = "test_sf:stampede"
    cache_delete(key)
    try:
        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(lambda _: cache_get_or_compute(key, 5.0, _slow_compute), range(10)))
        assert calls == 1
        assert all(r == {"value": 42} for r in results)
    finally:
        cache_delete(key)

    resp = app.test_client().get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("Server-Timing", "").startswith("app;dur=")


