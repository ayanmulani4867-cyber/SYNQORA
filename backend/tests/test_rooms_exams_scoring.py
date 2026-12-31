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
