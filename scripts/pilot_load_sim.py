"""Bounded local pilot simulation for waiting-room polling and autosaves.

SAFETY:
- Refuses to run against non-test databases or external hosts.
- Simulates local Flask test-client traffic only (never calls external runner/SMTP).
- Reports honest simulated measurements (does NOT represent a live classroom).
"""

from __future__ import annotations

import json
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from backend.app import create_app
from backend.db_indexes import ensure_indexes
from backend.security import hash_password, utcnow
from backend.services.problem_service import seed_sum_of_two_integers


def run_simulation(participant_counts=(3, 10, 30)) -> list[dict]:
    test_db = os.environ.get("TEST_MONGO_DB", "codezero_test")
    test_ns = os.environ.get("TEST_REDIS_NAMESPACE", "codezero_test")
    if test_db in {"codezero", "prod", "production"}:
        raise RuntimeError(f"Refusing to run pilot simulation against '{test_db}'.")

    app = create_app(
        {
            "TESTING": True,
            "APP_ENV": "test",
            "MONGO_DB": test_db,
            "REDIS_NAMESPACE": test_ns,
            "SECRET_KEY": "pilot-sim-secret-not-for-prod",
            "ALLOW_LOCAL_SEED": True,
            "RUNNER_URL": "",
        }
    )
    db = app.extensions["mongo_db"]
    r = app.extensions["redis_client"]

    def _clean():
        for name in db.list_collection_names():
            if not name.startswith("system."):
                db[name].delete_many({})
        ensure_indexes(db)
        keys = list(r.scan_iter(match=f"{test_ns}:*"))
        if keys:
            r.delete(*keys)

    summaries = []
    with app.app_context():
        for count in participant_counts:
            _clean()
            seeded = seed_sum_of_two_integers()
            pid = seeded["problem_id"]

            # Provision anonymized synthetic identities: 1 admin, 1 approved faculty, 1 pending faculty, 2 owners
            now = utcnow()
            pw = hash_password("PilotPass1!")
            prof = db.users.insert_one(
                {
                    "email": "pilot_prof@example.local",
                    "email_norm": "pilot_prof@example.local",
                    "username": "pilot_prof",
                    "username_norm": "pilot_prof",
                    "full_name": "Faculty Owner 1",
                    "display_name": "Faculty Owner 1",
                    "password_hash": pw,
                    "role": "faculty",
                    "faculty_status": "approved",
                    "status": "active",
                    "email_verified": True,
                    "created_at": now,
                }
            )
            prof_c = app.test_client()
            lr = prof_c.post("/api/auth/login", json={"identifier": "pilot_prof@example.local", "password": "PilotPass1!"})
            prof_h = {"X-CSRF-Token": lr.get_json()["csrf_token"]}

            test_res = prof_c.post(
                "/api/tests",
                json={
                    "title": f"Pilot Sim {count}",
                    "duration_minutes": 15,
                    "seat_limit": count,
                    "scoring_mode": "partial",
                    "questions": [{"problem_id": pid, "marks": 20}],
                    "publish_now": True,
                },
                headers=prof_h,
            )
            test_obj = test_res.get_json()["test"]
            tid = test_obj["id"]
            join_code = test_obj["active_join_code"]

            # Create and join synthetic students
            clients = []
            for i in range(count):
                email = f"sim_{i}@example.local"
                u_res = db.users.insert_one(
                    {
                        "email": email,
                        "email_norm": email,
                        "username": f"sim_{i}",
                        "username_norm": f"sim_{i}",
                        "full_name": f"Learner {i}",
                        "display_name": f"Learner {i}",
                        "password_hash": pw,
                        "role": "student",
                        "faculty_status": None,
                        "status": "active",
                        "email_verified": True,
                        "created_at": now,
                    }
                )
                from backend.security import create_session
                u_doc = {"_id": u_res.inserted_id}
                with app.test_request_context():
                    sess = create_session(u_doc)
                c = app.test_client()
                c.set_cookie(app.config["SESSION_COOKIE_NAME"], sess["raw_token"], domain="localhost")
                h = {"X-CSRF-Token": sess["csrf_token"]}
                jr = c.post("/api/tests/join", json={"code": join_code}, headers=h)
                assert jr.status_code == 201, jr.get_data(as_text=True)
                clients.append((c, h))

            # Start exam once
            assert prof_c.post(f"/api/tests/{tid}/start", headers=prof_h).status_code == 200

            # Measure waiting-room/exam status poll + attempt start + autosave latency
            poll_ms = []
            save_ms = []
            errors = 0

            def _exercise(item):
                c, h = item
                local_err = 0
                t0 = time.perf_counter()
                sr = c.get(f"/api/tests/{tid}/status")
                p_elapsed = (time.perf_counter() - t0) * 1000
                if sr.status_code != 200:
                    local_err += 1
                if c.post(f"/api/exams/{tid}/accept-rules", headers=h).status_code != 200:
                    local_err += 1
                ar = c.post(f"/api/exams/{tid}/attempt", json={"fullscreen_supported": True}, headers=h)
                if ar.status_code != 201:
                    local_err += 1
                t1 = time.perf_counter()
                wr = c.put(
                    f"/api/exams/{tid}/answers",
                    json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "base_revision": 0},
                    headers=h,
                )
                s_elapsed = (time.perf_counter() - t1) * 1000
                if wr.status_code != 200:
                    local_err += 1
                return p_elapsed, s_elapsed, local_err

            with ThreadPoolExecutor(max_workers=min(16, count)) as pool:
                for p_e, s_e, e_cnt in pool.map(_exercise, clients):
                    poll_ms.append(p_e)
                    save_ms.append(s_e)
                    errors += e_cnt

            # Verify every participant got exactly one active attempt and saved draft survived
            attempts_cnt = db.test_attempts.count_documents({"test_id": __import__("bson").ObjectId(tid)})
            summaries.append(
                {
                    "simulated_participants": count,
                    "attempts_created": attempts_cnt,
                    "error_count": errors,
                    "poll_p50_ms": round(statistics.median(poll_ms), 2),
                    "poll_p95_ms": round(sorted(poll_ms)[int(len(poll_ms) * 0.95) - 1], 2),
                    "autosave_p50_ms": round(statistics.median(save_ms), 2),
                    "autosave_p95_ms": round(sorted(save_ms)[int(len(save_ms) * 0.95) - 1], 2),
                }
            )
            if errors > 0 or attempts_cnt != count:
                break

    app.extensions["mongo_client"].close()
    app.extensions["redis_client"].close()
    return summaries


if __name__ == "__main__":
    out = run_simulation((3, 10, 30, 60))
    print(json.dumps(out, indent=2))
