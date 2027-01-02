"""Phase 08–12 tests: rooms, last-seat race, timed exams, strict mode, scoring ties, exports, dashboards."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

from backend.security import utcnow
from backend.services.exam_service import finalize_attempt, run_exam_sweeps
from backend.services.problem_service import seed_sum_of_two_integers
from backend.services.scoring_service import assign_competition_ranks, compute_question_score, round_two
from backend.tests.conftest import login_client, make_user


def test_rooms_last_seat_race_lock_rotate_and_batch_restriction(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]

    make_user(app, "prof@example.com", "prof_u", role="faculty", faculty_status="approved")
    make_user(app, "s1@example.com", "stud_1")
    make_user(app, "s2@example.com", "stud_2")

    prof_c, prof_h = login_client(app, "prof@example.com")
    c1, h1 = login_client(app, "s1@example.com")
    c2, h2 = login_client(app, "s2@example.com")

    # Create room with seat_limit = 1
    tr = prof_c.post(
        "/api/tests",
        json={
            "title": "Single Seat Race",
            "duration_minutes": 15,
            "seat_limit": 1,
            "scoring_mode": "partial",
            "questions": [{"problem_id": pid, "marks": 20}],
            "publish_now": True,
        },
        headers=prof_h,
    )
    assert tr.status_code == 200
    test_obj = tr.get_json()["test"]
    code = test_obj["active_join_code"]
    assert len(code) == 6 and code.isdigit()

    # Simultaneous requests for the single remaining seat -> exactly ONE 201 and ONE 409!
    def _join(client_and_h):
        c, h = client_and_h
        return c.post("/api/tests/join", json={"code": code}, headers=h).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(_join, [(c1, h1), (c2, h2)]))
    assert statuses == [201, 409]

    # Duplicate join by winner returns existing membership idempotently
    winner_c, winner_h = (c1, h1) if c1.get(f"/api/tests/{test_obj['id']}").status_code == 200 else (c2, h2)
    dup = winner_c.post("/api/tests/join", json={"code": code}, headers=winner_h)
    assert dup.status_code == 200
    assert dup.get_json()["already_joined"] is True
    # Questions remain HIDDEN while test is in waiting state
    assert "questions" not in winner_c.get(f"/api/tests/{test_obj['id']}").get_json()["test"]

    # Rotate code invalidates previous code
    rot = prof_c.post(f"/api/tests/{test_obj['id']}/rotate-code", headers=prof_h)
    assert rot.status_code == 200
    new_code = rot.get_json()["test"]["active_join_code"]
    assert new_code != code
    assert c2.post("/api/tests/join", json={"code": code}, headers=h2).status_code == 404

    # Lock invalidates active code
    assert prof_c.post(f"/api/tests/{test_obj['id']}/lock", headers=prof_h).status_code == 200
    assert c2.post("/api/tests/join", json={"code": new_code}, headers=h2).status_code == 404


def test_timed_exam_strict_mode_race_and_replacement(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    make_user(app, "prof@example.com", "prof_u", role="faculty", faculty_status="approved")
    s1 = make_user(app, "s1@example.com", "stud_1")

    prof_c, prof_h = login_client(app, "prof@example.com")
    c1, h1 = login_client(app, "s1@example.com")

    test_obj = prof_c.post(
        "/api/tests",
        json={
            "title": "Strict Exam",
            "duration_minutes": 10,
            "seat_limit": 5,
            "questions": [{"problem_id": pid, "marks": 20}],
            "publish_now": True,
        },
        headers=prof_h,
    ).get_json()["test"]
    tid = test_obj["id"]
    assert c1.post("/api/tests/join", json={"code": test_obj["active_join_code"]}, headers=h1).status_code == 201
    assert prof_c.post(f"/api/tests/{tid}/start", headers=prof_h).status_code == 200

    # Accept rules & start attempt
    assert c1.post(f"/api/exams/{tid}/accept-rules", headers=h1).status_code == 200
    att_res = c1.post(f"/api/exams/{tid}/attempt", json={"fullscreen_supported": True}, headers=h1)
    assert att_res.status_code == 201
    att_id = att_res.get_json()["attempt"]["id"]
    # Blank start guarantee
    assert att_res.get_json()["attempt"]["questions"][0]["saved_answer"]["source"] == ""

    # Second session is refused
    c1_dup, h1_dup = login_client(app, "s1@example.com")
    assert c1_dup.post(f"/api/exams/{tid}/attempt", headers=h1_dup).status_code == 409

    # Save revision 1
    sv1 = c1.put(
        f"/api/exams/{tid}/answers",
        json={"problem_id": pid, "language": "python", "source": "print(30)", "base_revision": 0},
        headers=h1,
    )
    assert sv1.status_code == 200
    assert sv1.get_json()["saved"]["revision"] == 1

    # Window blur is ambiguous -> logged, does NOT finalize
    bl = c1.post(f"/api/exams/{tid}/events", json={"event_type": "window_blur"}, headers=h1)
    assert bl.status_code == 200
    assert bl.get_json()["finalized"] is False

    # Concurrent visibility_hidden + manual_finish race -> EXACTLY ONE reason wins!
    db = app.extensions["mongo_db"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(finalize_attempt, db, att_id, "visibility_hidden")
        f2 = pool.submit(finalize_attempt, db, att_id, "manual_finish")
        results = [f1.result(), f2.result()]
    winners = [r for r in results if r["won_transition"]]
    assert len(winners) == 1
    assert winners[0]["finalize_reason"] in {"visibility_hidden", "manual_finish"}

    # Further edits rejected after finalization
    late = c1.put(
        f"/api/exams/{tid}/answers",
        json={"problem_id": pid, "language": "python", "source": "print(99)", "base_revision": 1},
        headers=h1,
    )
    assert late.status_code == 409

    # Audited replacement allows a second attempt
    rep = prof_c.post(
        f"/api/tests/{tid}/attempts/{att_id}/grant-replacement",
        json={"reason": "Verified browser crash in lab"},
        headers=prof_h,
    )
    assert rep.status_code == 200
    att2 = c1.post(f"/api/exams/{tid}/attempt", headers=h1)
    assert att2.status_code == 201
    assert att2.get_json()["attempt"]["attempt_number"] == 2

    # Disconnect timeout sweep (>60s without heartbeat) finalizes automatically
    db.test_attempts.update_one(
        {"_id": __import__("bson").ObjectId(att2.get_json()["attempt"]["id"])},
        {"$set": {"last_heartbeat_at": utcnow() - timedelta(seconds=75)}},
    )
    sweep = run_exam_sweeps(db)
    assert sweep["disconnected_finalized"] == 1


def test_decimal_scoring_ties_exports_and_dashboard_privacy(app):
    # Partial vs full-only: 20 marks, 8/10 cases -> 16.00 partial, 0.00 full
    assert round_two(compute_question_score(Decimal("20"), 8, 10, "partial")) == Decimal("16.00")
    assert round_two(compute_question_score(Decimal("20"), 8, 10, "full")) == Decimal("0.00")

    # Competition ranks: 1, 1, 3
    ranked = assign_competition_ranks(
        [
            {"total_score": "20.00", "elapsed_server_seconds": 120},
            {"total_score": "20.00", "elapsed_server_seconds": 120},
            {"total_score": "16.00", "elapsed_server_seconds": 90},
        ]
    )
    assert [r["rank"] for r in ranked] == [1, 1, 3]

    # End-to-end export formula escaping & student dashboard privacy
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    make_user(app, "prof@example.com", "prof_u", role="faculty", faculty_status="approved")
    s1 = make_user(app, "eq@example.com", "eq_student")
    app.extensions["mongo_db"].users.update_one({"_id": s1["_id"]}, {"$set": {"full_name": "=CMD|' /C calc'!A0"}})

    prof_c, prof_h = login_client(app, "prof@example.com")
    c1, h1 = login_client(app, "eq@example.com")
    test_obj = prof_c.post(
        "/api/tests",
        json={"title": "Report Test", "duration_minutes": 10, "seat_limit": 5, "questions": [{"problem_id": pid, "marks": 20}], "publish_now": True},
        headers=prof_h,
    ).get_json()["test"]
    tid = test_obj["id"]
    c1.post("/api/tests/join", json={"code": test_obj["active_join_code"]}, headers=h1)
    prof_c.post(f"/api/tests/{tid}/start", headers=prof_h)
    c1.post(f"/api/exams/{tid}/accept-rules", headers=h1)
    c1.post(f"/api/exams/{tid}/attempt", headers=h1)
    c1.post(f"/api/exams/{tid}/finish", headers=h1)

    # Publish result v1
    pub = prof_c.post(f"/api/tests/{tid}/results", json={"release_to_students": True}, headers=prof_h)
    assert pub.status_code == 201
    assert pub.get_json()["result"]["result_version"] == 1

    csv_resp = prof_c.get(f"/api/tests/{tid}/results/export?format=csv")
    assert csv_resp.status_code == 200
    assert "'=CMD" in csv_resp.get_data(as_text=True)

    xlsx_resp = prof_c.get(f"/api/tests/{tid}/results/export?format=xlsx")
    assert xlsx_resp.status_code == 200 and len(xlsx_resp.data) > 500

    pdf_resp = prof_c.get(f"/api/tests/{tid}/results/export?format=pdf")
    assert pdf_resp.status_code == 200 and pdf_resp.data.startswith(b"%PDF")

    # Dashboard: solve same public question twice -> solved=1, accepted=2
    db = app.extensions["mongo_db"]
    from bson import ObjectId
    for idx in range(2):
        db.submissions.insert_one(
            {
                "user_id": s1["_id"],
                "client_request_id": f"dash-{idx}",
                "job_key": f"dash-job-{idx}",
                "scope": "practice",
                "problem_id": ObjectId(pid),
                "verdict": "accepted",
                "status": "graded",
                "received_at": utcnow(),
                "graded_at": utcnow(),
            }
        )
    # Private exam accepted submission must NOT count toward public leaderboard solved_count
    db.submissions.insert_one(
        {
            "user_id": s1["_id"],
            "client_request_id": "priv-1",
            "job_key": "priv-job-1",
            "scope": "exam",
            "problem_id": ObjectId(pid),
            "verdict": "accepted",
            "status": "graded",
            "received_at": utcnow(),
            "graded_at": utcnow(),
        }
    )
    dash = c1.get("/api/dashboard/student").get_json()
    assert dash["metrics"]["problems_solved"] == 1
    assert dash["metrics"]["accepted_submissions"] == 2


def test_exam_run_submit_and_inline_finalize_preservation(app, monkeypatch):
    """Students can Run Code & Submit per question inside an active exam without ending the test."""
    from backend.services.runner_adapter import OnlineCompilerAdapter

    class _MockResp:
        def __init__(self, data):
            self.status_code = 200
            self._data = data
            self.headers = {}

        def json(self):
            return self._data

    class _MockSess:
        def post(self, url, headers=None, json=None, timeout=None):
            code = json["code"]
            if url.endswith("/api/run-tests/"):
                tests_out = []
                for t in json["tests"]:
                    if "WRONG" in code:
                        tests_out.append({"verdict": "wrong_answer", "hidden": False, "time": "0.01", "memory": "10000", "output": "0\n", "error": "", "truncated": False})
                    else:
                        a, b = map(int, t["input"].split())
                        tests_out.append({"verdict": "accepted", "hidden": False, "time": "0.01", "memory": "10000", "output": f"{a + b}\n", "error": "", "truncated": False})
                return _MockResp({"verdict": tests_out[0]["verdict"], "compile_error": None, "tests": tests_out})
            a, b = map(int, json["input"].split())
            return _MockResp({"status": "success", "exit_code": 0, "time": "0.02", "memory": "10000", "output": f"{a + b}\n", "error": ""})

    monkeypatch.setitem(app.config, "SYNC_EXECUTION_ENABLED", True)
    app.extensions["runner_adapter"] = OnlineCompilerAdapter(api_key="exam-test-key", session=_MockSess())

    make_user(app, "host@example.com", "host_u", role="faculty", faculty_status="approved")
    make_user(app, "stu@example.com", "stu_u")
    host_c, host_h = login_client(app, "host@example.com")
    stu_c, stu_h = login_client(app, "stu@example.com")

    # Create a PRIVATE problem (not accessible via public /api/runs).
    prob = host_c.post(
        "/api/problems",
        json={
            "title": "Exam Private Sum",
            "topic": "Basics",
            "difficulty": "easy",
            "visibility": "private",
            "statement": "Read two integers and print their sum.",
            "input_format": "Two integers",
            "output_format": "One integer",
            "allowed_languages": ["python"],
            "execution_mode": "stdin",
            "checker_mode": "token",
            "sample_cases": [{"input": "10 20\n", "output": "30"}],
            "hidden_cases": [{"input": "1 2\n", "output": "3"}, {"input": "-5 8\n", "output": "3"}],
        },
        headers=host_h,
    ).get_json()["problem"]
    pid = prob["id"]
    assert host_c.post(f"/api/problems/{pid}/publish", headers=host_h).status_code == 200

    test_obj = host_c.post(
        "/api/tests",
        json={"title": "Live Exam Run", "duration_minutes": 15, "seat_limit": 5, "questions": [{"problem_id": pid, "marks": 20}], "publish_now": True},
        headers=host_h,
    ).get_json()["test"]
    tid = test_obj["id"]
    stu_c.post("/api/tests/join", json={"code": test_obj["active_join_code"]}, headers=stu_h)
    host_c.post(f"/api/tests/{tid}/start", headers=host_h)
    stu_c.post(f"/api/exams/{tid}/accept-rules", headers=stu_h)
    stu_c.post(f"/api/exams/{tid}/attempt", headers=stu_h)

    # 1. Run Code on sample input works on private problem
    run_sample = stu_c.post(
        f"/api/exams/{tid}/run",
        json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "input_source": "sample", "sample_index": 0},
        headers=stu_h,
    )
    assert run_sample.status_code == 200
    assert run_sample.get_json()["run"]["stdout"].strip() == "30"

    # 2. Run Code on custom input works verbatim
    run_custom = stu_c.post(
        f"/api/exams/{tid}/run",
        json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "input_source": "custom", "stdin": "42 58"},
        headers=stu_h,
    )
    assert run_custom.status_code == 200
    assert run_custom.get_json()["run"]["stdout"].strip() == "100"

    # 3. Submit WRONG answer (does NOT finish exam)
    sub1 = stu_c.post(
        f"/api/exams/{tid}/submit",
        json={"problem_id": pid, "language": "python", "source": "# WRONG\nprint(0)"},
        headers=stu_h,
    )
    assert sub1.status_code == 200
    assert sub1.get_json()["submission"]["verdict"] == "wrong_answer"

    # 4. Re-submit CORRECT answer (upserts single scope=exam row, hides hidden data)
    good_src = "a,b=map(int,input().split())\nprint(a+b)"
    sub2 = stu_c.post(
        f"/api/exams/{tid}/submit",
        json={"problem_id": pid, "language": "python", "source": good_src},
        headers=stu_h,
    )
    assert sub2.status_code == 200
    sub2_json = sub2.get_json()["submission"]
    assert sub2_json["verdict"] == "accepted"
    assert sub2_json["passed_count"] == 2
    assert sub2_json["total_count"] == 2
    assert "expected_output" not in str(sub2_json)

    db = app.extensions["mongo_db"]
    assert db.submissions.count_documents({"test_id": __import__("bson").ObjectId(tid), "scope": "exam"}) == 1

    # 5. Resume attempt still active and includes latest_submission
    att_check = stu_c.post(f"/api/exams/{tid}/attempt", headers=stu_h).get_json()["attempt"]
    assert att_check["state"] == "active"
    assert att_check["questions"][0]["latest_submission"]["verdict"] == "accepted"

    # 6. Finish Test preserves the already-graded accepted submission (no reset to queued!)
    fin = stu_c.post(f"/api/exams/{tid}/finish", headers=stu_h)
    assert fin.status_code == 200
    saved_sub = db.submissions.find_one({"test_id": __import__("bson").ObjectId(tid), "scope": "exam"})
    assert saved_sub["status"] == "graded" and saved_sub["verdict"] == "accepted"

    # 7. After finalization, /run and /submit are rejected with 409
    assert stu_c.post(f"/api/exams/{tid}/run", json={"problem_id": pid, "language": "python", "source": good_src}, headers=stu_h).status_code == 409
    assert stu_c.post(f"/api/exams/{tid}/submit", json={"problem_id": pid, "language": "python", "source": good_src}, headers=stu_h).status_code == 409

    # 8. Host live preview shows 20.00 / 20.00 with zero pending_infra_count
    res_preview = host_c.get(f"/api/tests/{tid}/results").get_json()
    assert res_preview["result"]["pending_infra_count"] == 0
    assert res_preview["result"]["rows"][0]["total_score"] == "20.00"
    assert res_preview["result"]["rows"][0]["pending_infra_error"] is False

    # 9. Simulate stale published snapshot (v1 saved with pending_infra_count=1) -> stale_snapshot=True
    db.test_results.insert_one({
        "test_id": __import__("bson").ObjectId(tid),
        "test_title": test_obj["title"],
        "result_version": 1,
        "is_current": True,
        "scoring_mode": "partial",
        "max_marks": "20.00",
        "pending_infra_count": 1,
        "rows": [],
        "published_by": "host",
        "published_at": utcnow(),
        "released": True,
    })
    res_stale = host_c.get(f"/api/tests/{tid}/results").get_json()
    assert res_stale["stale_snapshot"] is True
    assert res_stale["live_pending_count"] == 0


def test_batch_add_remove_and_readd_permissions(app):
    """Faculty/admin can add students by email/username, remove them, and re-add them."""
    make_user(app, "fac1@example.com", "fac_one", role="faculty", faculty_status="approved")
    make_user(app, "fac2@example.com", "fac_two", role="faculty", faculty_status="approved")
    s1 = make_user(app, "batchstu@example.com", "batch_stu")

    f1_c, f1_h = login_client(app, "fac1@example.com")
    f2_c, f2_h = login_client(app, "fac2@example.com")
    s1_c, s1_h = login_client(app, "batchstu@example.com")

    batch = f1_c.post("/api/batches", json={"name": "CS-A", "description": "Intro"}, headers=f1_h).get_json()["batch"]
    bid = batch["id"]

    # Unauthorized faculty and students cannot add or restore members.
    assert f2_c.post(f"/api/batches/{bid}/members", json={"identifier": "batchstu@example.com"}, headers=f2_h).status_code == 403
    assert s1_c.post(f"/api/batches/{bid}/members", json={"identifier": "batchstu@example.com"}, headers=s1_h).status_code == 403

    # Unknown account returns 404.
    assert f1_c.post(f"/api/batches/{bid}/members", json={"identifier": "nobody@example.com"}, headers=f1_h).status_code == 404

    # Add student directly by email -> 201 active.
    add_res = f1_c.post(f"/api/batches/{bid}/members", json={"identifier": "batchstu@example.com"}, headers=f1_h)
    assert add_res.status_code == 201
    assert add_res.get_json()["added"] is True
    assert add_res.get_json()["member_count"] == 1

    # Duplicate add is idempotent.
    dup = f1_c.post(f"/api/batches/{bid}/members", json={"identifier": "batch_stu"}, headers=f1_h)
    assert dup.status_code == 200 and dup.get_json()["already_member"] is True

    # Remove student -> status removed, student cannot self-rejoin by code.
    rem = f1_c.delete(f"/api/batches/{bid}/members/{s1['_id']}", headers=f1_h)
    assert rem.status_code == 200
    assert s1_c.post("/api/batches/join", json={"code": batch["invite_code"]}, headers=s1_h).status_code == 403

    # Another faculty cannot restore.
    assert f2_c.post(f"/api/batches/{bid}/members/{s1['_id']}/restore", headers=f2_h).status_code == 403

    # Owner faculty re-adds student via restore endpoint.
    rst = f1_c.post(f"/api/batches/{bid}/members/{s1['_id']}/restore", headers=f1_h)
    assert rst.status_code == 200
    assert rst.get_json()["restored"] is True
    assert rst.get_json()["member_count"] == 1

    # Removing again and adding via email restores cleanly too.
    assert f1_c.delete(f"/api/batches/{bid}/members/{s1['_id']}", headers=f1_h).status_code == 200
    readd = f1_c.post(f"/api/batches/{bid}/members", json={"identifier": "BATCHSTU@EXAMPLE.COM"}, headers=f1_h)
    assert readd.status_code == 200
    assert readd.get_json()["restored"] is True
    assert readd.get_json()["member_count"] == 1


