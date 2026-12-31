"""Phase 06 & 07 tests: runner contract fixture, 503 unconfigured, hidden grading, idempotency, reconciliation."""

from __future__ import annotations

import base64

from backend.services.execution_service import process_grading_job
from backend.services.grading_service import compare_output
from backend.services.problem_service import seed_sum_of_two_integers
from backend.services.queue_service import reconcile_missed_jobs
from backend.services.runner_adapter import RunnerAdapter, RunnerUnavailableError
from backend.tests.conftest import login_client, make_user


class _FakeJudge0Session:
    """Labeled test fixture mimicking Judge0 CE HTTP responses (never executes user code)."""

    def __init__(self, mode: str = "adder"):
        self.mode = mode
        self.last_stdin = ""
        self._tokens = {}

    def get(self, url, params=None, headers=None, timeout=10):
        class _Resp:
            def __init__(self, data):
                self._data = data

            def raise_for_status(self):
                pass

            def json(self):
                return self._data

        if url.endswith("/languages"):
            return _Resp(
                [
                    {"id": 71, "name": "Python (3.8.1)"},
                    {"id": 50, "name": "C (GCC 9.2.0)"},
                    {"id": 54, "name": "C++ (GCC 9.2.0)"},
                    {"id": 62, "name": "Java (OpenJDK 13.0.1)"},
                ]
            )
        token = url.rsplit("/", 1)[-1]
        return _Resp(self._tokens[token])

    def post(self, url, params=None, json=None, headers=None, timeout=10):
        class _Resp:
            def __init__(self, data):
                self._data = data

            def raise_for_status(self):
                pass

            def json(self):
                return self._data

        stdin_text = base64.b64decode(json["stdin"]).decode("utf-8")
        tok = f"tok-{len(self._tokens) + 1}"
        if self.mode == "constant_30":
            out_b64 = base64.b64encode(b"30\n").decode("ascii")
            self._tokens[tok] = {"status": {"id": 3, "description": "Accepted"}, "stdout": out_b64, "time": "0.02", "memory": 4096}
        elif self.mode == "timeout":
            self._tokens[tok] = {"status": {"id": 5, "description": "Time Limit Exceeded"}, "time": "1.01", "memory": 4096}
        elif self.mode == "infra":
            self._tokens[tok] = {"status": {"id": 13, "description": "Internal Error"}, "message": base64.b64encode(b"secret host path").decode()}
        else:
            parts = stdin_text.strip().split()
            ans = str(int(parts[0]) + int(parts[1])) + "\n"
            self._tokens[tok] = {
                "status": {"id": 3, "description": "Accepted"},
                "stdout": base64.b64encode(ans.encode()).decode("ascii"),
                "time": "0.01",
                "memory": 3840,
            }
        return _Resp({"token": tok})


def test_unconfigured_runner_returns_503(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    make_user(app, "s@example.com", "stud_s")
    c, h = login_client(app, "s@example.com")

    assert c.get("/api/runs/languages").get_json()["configured"] is False
    r = c.post("/api/runs", json={"language": "python", "source": "print(1)"}, headers=h)
    assert r.status_code == 503
    s = c.post(
        "/api/submissions",
        json={"problem_id": seeded["problem_id"], "language": "python", "source": "print(1)"},
        headers=h,
    )
    assert s.status_code == 503


def test_output_comparison_whitespace_rules():
    assert compare_output("30\r\n", "30\n") is True
    assert compare_output("30", "30\n") is True
    assert compare_output("1  2\n", "1 2\n", checker_mode="exact") is False
    assert compare_output("1  2\n", "1 2\n", checker_mode="token") is True
    assert compare_output("30\n\n", "30\n", checker_mode="exact") is False


def test_runner_adapter_dynamic_discovery_and_normalization():
    adapter = RunnerAdapter("http://fixture-runner.local", session=_FakeJudge0Session("adder"))
    langs = adapter.discover_languages()
    assert langs["python"]["id"] == 71
    assert langs["c"]["id"] == 50
    assert langs["cpp"]["id"] == 54
    assert langs["java"]["id"] == 62
    res = adapter.execute("python", "fixture", stdin="10 20\n")
    assert res["outcome"] == "completed"
    assert res["stdout"].strip() == "30"
    assert res["runtime_ms"] == 10
    assert res["memory_kb"] == 3840

    unconf = RunnerAdapter("")
    try:
        unconf.discover_languages()
        assert False, "Should raise RunnerUnavailableError"
    except RunnerUnavailableError:
        pass


def test_submission_grading_privacy_idempotency_and_reconciliation(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    make_user(app, "s@example.com", "stud_s")
    c, h = login_client(app, "s@example.com")

    # 1. Constant "30" passes sample visually (separate) but fails ALL 3 hidden cases (0/3).
    adapter_const = RunnerAdapter("http://fixture-runner.local", session=_FakeJudge0Session("constant_30"))
    app.extensions["runner_adapter"] = adapter_const

    req = {"problem_id": pid, "language": "python", "source": "print(30)", "client_request_id": "req-const-1"}
    sub_res = c.post("/api/submissions", json=req, headers=h)
    assert sub_res.status_code == 202
    sub_id = sub_res.get_json()["submission"]["id"]

    # Double click with identical client_request_id returns same record
    dup = c.post("/api/submissions", json=req, headers=h)
    assert dup.status_code == 200
    assert dup.get_json()["duplicate"] is True
    assert dup.get_json()["submission"]["id"] == sub_id

    db = app.extensions["mongo_db"]
    job_doc = db.grading_jobs.find_one({"ref_id": sub_id})
    process_grading_job(db, job_doc["job_key"], "w1", runner=adapter_const)

    graded = c.get(f"/api/submissions/{sub_id}").get_json()["submission"]
    assert graded["verdict"] == "wrong_answer"
    assert graded["passed_count"] == 0
    assert graded["total_count"] == 3
    sanitized_check = {k: v for k, v in graded.items() if k not in {"graded_at", "received_at"}}
    raw_text = str(sanitized_check)
    assert "-4 9" not in raw_text
    assert "1000 1000" not in raw_text
    assert "2000" not in raw_text

    # 2. Correct solution passes 3/3 + simulate Redis miss -> reconciliation re-queues.
    adapter_ok = RunnerAdapter("http://fixture-runner.local", session=_FakeJudge0Session("adder"))
    app.extensions["runner_adapter"] = adapter_ok
    sub_ok = c.post(
        "/api/submissions",
        json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "client_request_id": "req-ok-1"},
        headers=h,
    )
    ok_id = sub_ok.get_json()["submission"]["id"]
    db.grading_jobs.update_one({"ref_id": ok_id}, {"$set": {"enqueued_to_redis": False}})
    republished = reconcile_missed_jobs(db, app.extensions["redis_client"], app.config["REDIS_NAMESPACE"], app.config["WORKER_STREAM_NAME"])
    assert republished >= 1
    job_ok = db.grading_jobs.find_one({"ref_id": ok_id})
    process_grading_job(db, job_ok["job_key"], "w1", runner=adapter_ok)
    graded_ok = c.get(f"/api/submissions/{ok_id}").get_json()["submission"]
    assert graded_ok["verdict"] == "accepted"
    assert graded_ok["passed_count"] == 3
    assert graded_ok["total_count"] == 3

    # 3. Infra error retries and never becomes wrong_answer.
    adapter_infra = RunnerAdapter("http://fixture-runner.local", session=_FakeJudge0Session("infra"))
    app.extensions["runner_adapter"] = adapter_infra
    sub_inf = c.post(
        "/api/submissions",
        json={"problem_id": pid, "language": "python", "source": "print(1)", "client_request_id": "req-inf-1"},
        headers=h,
    )
    inf_id = sub_inf.get_json()["submission"]["id"]
    job_inf = db.grading_jobs.find_one({"ref_id": inf_id})
    db.grading_jobs.update_one({"_id": job_inf["_id"]}, {"$set": {"max_retries": 1}})
    process_grading_job(db, job_inf["job_key"], "w1", runner=adapter_infra)
    graded_inf = c.get(f"/api/submissions/{inf_id}").get_json()["submission"]
    assert graded_inf["verdict"] == "infra_error"
    assert graded_inf["infra_error"] is True
    assert graded_inf["verdict"] != "wrong_answer"
