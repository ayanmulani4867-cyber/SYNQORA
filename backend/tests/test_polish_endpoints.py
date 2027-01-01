"""Regression tests for contest CRUD, role filter, audit search, submission titles/verdict filter, and numeric runner sort."""

from __future__ import annotations

from bson import ObjectId

from backend.security import utcnow
from backend.services.problem_service import seed_sum_of_two_integers
from backend.services.runner_adapter import RunnerAdapter
from backend.tests.conftest import login_client, make_user


def test_admin_contest_delete_role_filter_and_audit_search(app):
    make_user(app, "admin@example.com", "adm_u", role="admin")
    make_user(app, "stu@example.com", "stu_u", role="student")
    make_user(app, "fac@example.com", "fac_u", role="faculty", faculty_status="pending")

    c, h = login_client(app, "admin@example.com")

    # Role filter returns only students
    stu_only = c.get("/api/admin/users?role=student").get_json()["items"]
    assert len(stu_only) == 1 and stu_only[0]["role"] == "student"

    # Bad contest duration returns 400 instead of 500
    bad = c.post("/api/admin/contests", json={"title": "Weekly", "duration_minutes": "abc"}, headers=h)
    assert bad.status_code == 400

    # Create and delete contest + verify audit search
    created = c.post("/api/admin/contests", json={"title": "Winter Contest", "duration_minutes": 90}, headers=h)
    assert created.status_code == 201
    cid = created.get_json()["contest"]["id"]
    assert c.delete(f"/api/admin/contests/{cid}", headers=h).status_code == 200
    assert c.get("/api/contests").get_json()["items"] == []

    audits = c.get("/api/admin/audit-logs?q=contest_deleted").get_json()["items"]
    assert len(audits) == 1 and audits[0]["action"] == "admin.contest_deleted"


def test_submission_history_problem_title_and_verdict_filter(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    stu = make_user(app, "s@example.com", "stu_s")
    db = app.extensions["mongo_db"]
    db.submissions.insert_many(
        [
            {
                "user_id": stu["_id"],
                "client_request_id": "sub-1",
                "job_key": "sub-job-1",
                "scope": "practice",
                "problem_id": ObjectId(pid),
                "language": "python",
                "status": "graded",
                "verdict": "accepted",
                "passed_count": 3,
                "total_count": 3,
                "received_at": utcnow(),
                "graded_at": utcnow(),
            },
            {
                "user_id": stu["_id"],
                "client_request_id": "sub-2",
                "job_key": "sub-job-2",
                "scope": "practice",
                "problem_id": ObjectId(pid),
                "language": "python",
                "status": "graded",
                "verdict": "wrong_answer",
                "passed_count": 0,
                "total_count": 3,
                "received_at": utcnow(),
                "graded_at": utcnow(),
            },
        ]
    )
    c, _ = login_client(app, "s@example.com")
    all_subs = c.get("/api/submissions").get_json()["items"]
    assert len(all_subs) == 2
    assert all_subs[0]["problem_title"] == "Sum of Two Integers"

    ac_only = c.get("/api/submissions?verdict=accepted").get_json()["items"]
    assert len(ac_only) == 1 and ac_only[0]["verdict"] == "accepted"


def test_runner_numeric_version_sort():
    class _Sess:
        def get(self, *_args, **_kwargs):
            class _R:
                def raise_for_status(self): pass
                def json(self):
                    return [
                        {"id": 50, "name": "C (GCC 9.2.0)"},
                        {"id": 103, "name": "C (GCC 14.1.0)"},
                        {"id": 71, "name": "Python (3.8.1)"},
                        {"id": 109, "name": "Python (3.12.2)"},
                    ]
            return _R()

    adapter = RunnerAdapter("http://fixture-runner.local", session=_Sess())
    langs = adapter.discover_languages()
    assert langs["c"]["id"] == 103
    assert langs["python"]["id"] == 109
