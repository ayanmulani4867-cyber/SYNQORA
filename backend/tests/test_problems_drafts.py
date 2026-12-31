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
