"""Phase 04 & 05 tests: problem bank privacy, immutable versions, blank drafts, revisions."""

from __future__ import annotations

from backend.services.problem_service import seed_sum_of_two_integers
from backend.tests.conftest import login_client, make_user


def test_problem_bank_privacy_versions_and_no_starter_code(app):
    make_user(app, "admin@example.com", "admin_u", role="admin")
    make_user(app, "prof@example.com", "prof_u", role="faculty", faculty_status="approved")
    make_user(app, "stud@example.com", "stud_u", role="student")

    admin_c, admin_h = login_client(app, "admin@example.com")
    prof_c, prof_h = login_client(app, "prof@example.com")
    stud_c, _ = login_client(app, "stud@example.com")

    # Reject starter code
    bad = admin_c.post(
        "/api/problems",
        json={
            "title": "Starter Test",
            "topic": "Basics",
            "difficulty": "easy",
            "statement": "Read two numbers and print their sum.",
            "input_format": "Two integers",
            "output_format": "One integer",
            "sample_cases": [{"input": "1 2", "output": "3"}],
            "hidden_cases": [{"input": "3 4", "output": "7"}],
            "starter_code": "print('no')",
        },
        headers=admin_h,
    )
    assert bad.status_code == 400

    # Faculty creates private problem (duplicate client_form_id is idempotent)
    payload = {
        "title": "Secret Faculty Question",
        "topic": "Arrays",
        "difficulty": "medium",
        "statement": "Compute sum of array elements read from stdin.",
        "input_format": "n then n integers",
        "output_format": "single integer",
        "sample_cases": [{"input": "2\n3 4", "output": "7"}],
        "hidden_cases": [{"input": "3\n1 2 3", "output": "6"}],
        "visibility": "public",  # Faculty forced to private server-side
        "client_form_id": "form-123",
    }
    p1 = prof_c.post("/api/problems", json=payload, headers=prof_h)
    assert p1.status_code == 201
    prob = p1.get_json()["problem"]
    assert prob["visibility"] == "private"
    assert "hidden_cases" not in prob

    p_dup = prof_c.post("/api/problems", json=payload, headers=prof_h)
    assert p_dup.status_code == 200
    assert p_dup.get_json()["duplicate"] is True

    # Student cannot guess private problem ID
    assert stud_c.get(f"/api/problems/{prob['id']}").status_code == 404
    assert stud_c.get("/api/problems").get_json()["items"] == []

    # Local seed creates Sum of Two Integers with hidden cases separated
    with app.app_context():
        seeded = seed_sum_of_two_integers()
        assert seeded["seeded"] is True
    pub = stud_c.get(f"/api/problems/{seeded['problem_id']}").get_json()["problem"]
    assert pub["title"] == "Sum of Two Integers"
    assert pub["sample_cases"][0]["input"].strip() == "10 20"
    assert pub["sample_cases"][0]["output"].strip() == "30"
    assert "hidden_cases" not in pub
    assert "starter_code" not in pub

    # Updating creates immutable version 2 while version 1 remains untouched
    upd = admin_c.put(
        f"/api/problems/{seeded['problem_id']}",
        json={"title": "Sum of Two Integers v2"},
        headers=admin_h,
    )
    assert upd.status_code == 200
    assert upd.get_json()["problem"]["latest_version"] == 2
    versions = admin_c.get(f"/api/problems/{seeded['problem_id']}/versions").get_json()["versions"]
    assert len(versions) == 2


def test_blank_drafts_isolation_and_revision_conflicts(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    make_user(app, "a@example.com", "user_a")
    make_user(app, "b@example.com", "user_b")

    ca, ha = login_client(app, "a@example.com")
    cb, _ = login_client(app, "b@example.com")

    # Fresh draft starts completely empty (0 chars)
    d0 = ca.get(f"/api/drafts?problem_id={pid}&language=python").get_json()["draft"]
    assert d0["source"] == ""
    assert d0["revision"] == 0

    # Save rev 1 with Unicode comment
    s1 = ca.put(
        "/api/drafts",
        json={"problem_id": pid, "language": "python", "source": "# नमस्ते\na,b=map(int,input().split())\nprint(a+b)", "base_revision": 0},
        headers=ha,
    )
    assert s1.status_code == 200
    assert s1.get_json()["draft"]["revision"] == 1

    # Stale overwrite rejected (base_revision=0 when server is 1)
    stale = ca.put(
        "/api/drafts",
        json={"problem_id": pid, "language": "python", "source": "stale", "base_revision": 0},
        headers=ha,
    )
    assert stale.status_code == 409
    assert stale.get_json()["code"] == "stale_revision"

    # Switching language stays blank
    d_c = ca.get(f"/api/drafts?problem_id={pid}&language=c").get_json()["draft"]
    assert d_c["source"] == ""

    # Another user stays blank
    db_other = cb.get(f"/api/drafts?problem_id={pid}&language=python").get_json()["draft"]
    assert db_other["source"] == ""

    # Exam context rejected on practice draft API
    bad_ctx = ca.put(
        "/api/drafts",
        json={"context_type": "exam", "context_id": "t1", "problem_id": pid, "language": "python", "source": "x", "base_revision": 0},
        headers=ha,
    )
    assert bad_ctx.status_code == 400


def test_seed_beginner_problems_idempotent_and_gradable(app):
    import pytest
    from backend.services.problem_service import BEGINNER_PROBLEMS, seed_beginner_problems

    # Fails cleanly when no admin exists
    with app.app_context():
        with pytest.raises(RuntimeError):
            seed_beginner_problems()

    admin = make_user(app, "admin2@example.com", "admin", role="admin")
    make_user(app, "stud2@example.com", "stud2", role="student")
    admin_c, admin_h = login_client(app, "admin2@example.com")
    stud_c, stud_h = login_client(app, "stud2@example.com")

    # Pre-existing problem must remain completely untouched
    existing_res = admin_c.post(
        "/api/problems",
        json={
            "title": "Addition of Two Numbers",
            "topic": "Basics",
            "difficulty": "easy",
            "visibility": "public",
            "statement": "Existing production-like problem that must not be modified.",
            "input_format": "Two integers",
            "output_format": "Sum",
            "allowed_languages": ["c", "cpp", "java", "python"],
            "memory_limit_mb": 16,
            "sample_cases": [{"input": "10 20\n", "output": "30"}],
            "hidden_cases": [{"input": "1 2\n", "output": "3"}],
        },
        headers=admin_h,
    )
    assert existing_res.status_code == 201
    existing_id = existing_res.get_json()["problem"]["id"]

    # Non-admin actor rejected
    with app.app_context():
        with pytest.raises(RuntimeError):
            seed_beginner_problems(actor={"role": "student"})

    # First seed creates and publishes all 5 problems
    with app.app_context():
        first = seed_beginner_problems(actor=admin)
    assert len(first) == 5
    assert all(r["created"] is True and r["status"] == "published" for r in first)

    expected_titles = [
        "Add Two Numbers",
        "Subtract Two Numbers",
        "Multiply Two Numbers",
        "Find the Square of a Number",
        "Find the Cube of a Number",
    ]
    assert [r["title"] for r in first] == expected_titles

    # Second seed is strictly idempotent (zero duplicates)
    with app.app_context():
        second = seed_beginner_problems(actor=admin)
    assert all(r["created"] is False for r in second)
    assert [r["problem_id"] for r in second] == [r["problem_id"] for r in first]

    # Existing problem was untouched
    db = app.extensions["mongo_db"]
    assert db.problems.count_documents({}) == 6
    untouched = db.problems.find_one({"_id": db.problems.find_one({"title": "Addition of Two Numbers"})["_id"]})
    assert str(untouched["_id"]) == existing_id
    assert untouched["latest_version"] == 1
    assert untouched["memory_limit_mb"] == 16

    # Students can list, open, run, and submit all 5 problems with hidden cases kept secret
    pub_list = stud_c.get("/api/problems?scope=public&topic=Basic+Programming&difficulty=easy").get_json()
    assert pub_list["total"] == 5

    ops = {
        "Add Two Numbers": lambda vals: vals[0] + vals[1],
        "Subtract Two Numbers": lambda vals: vals[0] - vals[1],
        "Multiply Two Numbers": lambda vals: vals[0] * vals[1],
        "Find the Square of a Number": lambda vals: vals[0] * vals[0],
        "Find the Cube of a Number": lambda vals: vals[0] ** 3,
    }

    class _ExactEvalRunner:
        is_configured = True

        def execute(self, language, source_code, stdin, time_limit_ms, memory_limit_mb):
            vals = [int(x) for x in stdin.strip().split()]
            ans = ops[source_code](vals)
            return {
                "outcome": "ok",
                "stdout": f"{ans}\n",
                "stderr": "",
                "compile_output": "",
                "message": "",
                "runtime_ms": 10,
                "memory_kb": 4096,
            }

    old_sync = app.config.get("SYNC_EXECUTION_ENABLED")
    app.config["SYNC_EXECUTION_ENABLED"] = True
    app.extensions["runner_adapter"] = _ExactEvalRunner()
    try:
        for spec, item in zip(BEGINNER_PROBLEMS, first):
            detail = stud_c.get(f"/api/problems/{item['problem_id']}").get_json()["problem"]
            assert detail["topic"] == "Basic Programming"
            assert detail["difficulty"] == "easy"
            assert detail["allowed_languages"] == ["c", "cpp", "java", "python"]
            assert detail["memory_limit_mb"] == 128
            assert detail["hidden_case_count"] == 5
            assert "hidden_cases" not in detail

            # Verify sample case expected output matches mathematical definition
            s_vals = [int(x) for x in detail["sample_cases"][0]["input"].strip().split()]
            assert str(ops[spec["title"]](s_vals)) == detail["sample_cases"][0]["output"].strip()

            # Verify Run Code on Sample 1
            r = stud_c.post(
                "/api/runs",
                json={
                    "problem_id": item["problem_id"],
                    "language": "python",
                    "source": spec["title"],
                    "input_source": "sample",
                    "sample_index": 0,
                },
                headers=stud_h,
            )
            assert r.status_code == 200
            assert r.get_json()["run"]["stdout"].strip() == detail["sample_cases"][0]["output"].strip()

            # Verify Submit grades 5/5 accepted
            sub = stud_c.post(
                "/api/submissions",
                json={
                    "problem_id": item["problem_id"],
                    "language": "cpp",
                    "source": spec["title"],
                    "client_request_id": f"beg-{item['problem_id']}",
                },
                headers=stud_h,
            )
            assert sub.status_code == 200
            sub_data = sub.get_json()["submission"]
            assert sub_data["verdict"] == "accepted"
            assert sub_data["passed_count"] == 5
            assert sub_data["total_count"] == 5
    finally:
        app.config["SYNC_EXECUTION_ENABLED"] = old_sync


def test_repair_malformed_sample_addition_problem(app):
    from backend.services.problem_service import repair_malformed_sample_addition_problem

    admin = make_user(app, "repadm@example.com", "repadm", role="admin")
    make_user(app, "repstu@example.com", "repstu", role="student")
    admin_c, admin_h = login_client(app, "repadm@example.com")
    stud_c, stud_h = login_client(app, "repstu@example.com")

    bad_res = admin_c.post(
        "/api/problems",
        json={
            "title": "Addition of Two Numbers",
            "topic": "Basics",
            "difficulty": "easy",
            "visibility": "public",
            "statement": "Read two integers and print their sum.",
            "input_format": "Two integers",
            "output_format": "Sum",
            "allowed_languages": ["c", "cpp", "java", "python"],
            "memory_limit_mb": 16,
            "checker_mode": "token",
            "sample_cases": [
                {
                    "input": "Sample 1: Input 10 20 | Output 30\nHidden 1: Input 5 7 | Output 12\nHidden 2: Input -5 10 | Output 5\nHidden 3: Input 0 0 | Output 0\n-5 10\t5\n0 0\t0",
                    "output": "30",
                }
            ],
            "hidden_cases": [{"input": "Hidden 1: Input 5 7 | Output 12", "output": "12"}],
        },
        headers=admin_h,
    )
    assert bad_res.status_code == 201
    pid = bad_res.get_json()["problem"]["id"]
    admin_c.post(f"/api/problems/{pid}/publish", headers=admin_h)

    with app.app_context():
        rep1 = repair_malformed_sample_addition_problem(actor=admin)
        assert rep1["repaired"] is True
        assert rep1["version"] == 2
        rep2 = repair_malformed_sample_addition_problem(actor=admin)
        assert rep2["repaired"] is False
        assert rep2["reason"] == "already_clean"

    # Prior version preserved
    versions = admin_c.get(f"/api/problems/{pid}/versions").get_json()["versions"]
    assert len(versions) == 2

    # Clean sample & 3 hidden cases verified via grading
    pub = stud_c.get(f"/api/problems/{pid}").get_json()["problem"]
    assert pub["sample_cases"][0]["input"] == "10 20\n"
    assert pub["sample_cases"][0]["output"] == "30"
    assert pub["memory_limit_mb"] == 128
    assert pub["hidden_case_count"] == 3

    class _AddRunner:
        is_configured = True

        def execute(self, language, source_code, stdin, time_limit_ms, memory_limit_mb):
            a, b = map(int, stdin.strip().split())
            return {"outcome": "ok", "stdout": f"{a + b}\n", "stderr": "", "compile_output": "", "message": "", "runtime_ms": 5, "memory_kb": 1000}

    old_sync = app.config.get("SYNC_EXECUTION_ENABLED")
    app.config["SYNC_EXECUTION_ENABLED"] = True
    app.extensions["runner_adapter"] = _AddRunner()
    try:
        sub = stud_c.post(
            "/api/submissions",
            json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split());print(a+b)", "client_request_id": "rep-ok-1"},
            headers=stud_h,
        )
        assert sub.status_code == 200
        sdata = sub.get_json()["submission"]
        assert sdata["verdict"] == "accepted"
        assert sdata["passed_count"] == 3
        assert sdata["total_count"] == 3
    finally:
        app.config["SYNC_EXECUTION_ENABLED"] = old_sync


