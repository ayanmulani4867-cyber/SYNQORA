"""Phase 06 & 07 tests: runner contract fixture, 503 unconfigured, hidden grading, idempotency, reconciliation."""

from __future__ import annotations

import base64

from backend.services.execution_service import process_grading_job
from backend.services.grading_service import compare_output, grade_against_cases
from backend.services.problem_service import seed_sum_of_two_integers
from backend.services.queue_service import claim_job_lease, reconcile_missed_jobs
from backend.services.runner_adapter import (
    OnlineCompilerAdapter,
    RunnerAdapter,
    RunnerPermanentError,
    RunnerUnavailableError,
)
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


def test_practice_run_and_submission_verdicts_permanent_fail_and_poison_pill(app):
    with app.app_context():
        seeded = seed_sum_of_two_integers()
    pid = seeded["problem_id"]
    owner = make_user(app, "a@example.com", "user_a")
    make_user(app, "b@example.com", "user_b")
    ca, ha = login_client(app, "a@example.com")
    cb, _ = login_client(app, "b@example.com")
    db = app.extensions["mongo_db"]

    class _OcResp:
        def __init__(self, code, data):
            self.status_code = code
            self._data = data
            self.headers = {}

        def json(self):
            return self._data

    class _FakeOcSession:
        def __init__(self, fn):
            self._fn = fn

        def post(self, url, headers=None, json=None, timeout=None):
            return self._fn(json)

    def _adder(payload):
        if "BAD_SYNTAX" in payload["code"]:
            return _OcResp(200, {"status": "error", "exit_code": 1, "time": "0.02", "error": "SyntaxError: invalid syntax"})
        if "DIV_ZERO" in payload["code"]:
            return _OcResp(200, {"status": "error", "exit_code": 1, "time": "0.03", "error": "Traceback (most recent call last):\nZeroDivisionError: division by zero"})
        if "LOOP" in payload["code"]:
            return _OcResp(200, {"status": "error", "exit_code": 124, "time": "1.01", "error": ""})
        if "WRONG" in payload["code"]:
            return _OcResp(200, {"status": "success", "exit_code": 0, "time": "0.01", "output": "999\n"})
        parts = payload["input"].strip().split()
        ans = str(int(parts[0]) + int(parts[1])) + "\n"
        return _OcResp(200, {"status": "success", "exit_code": 0, "time": "0.02", "memory": "12000", "output": ans})

    oc = OnlineCompilerAdapter(api_key="test-key", session=_FakeOcSession(_adder))
    app.extensions["runner_adapter"] = oc

    # Disallowed language rejected on practice run
    bad_lang = ca.post("/api/runs", json={"problem_id": pid, "language": "ruby", "source": "puts 1"}, headers=ha)
    assert bad_lang.status_code == 400

    # Run Code with custom input #1 and #2 + cross-user isolation
    r1 = ca.post("/api/runs", json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "stdin": "10 20"}, headers=ha)
    assert r1.status_code == 202
    r1_id = r1.get_json()["job_id"]
    j1 = db.grading_jobs.find_one({"ref_id": r1_id})
    process_grading_job(db, j1["job_key"], "w1", runner=oc)
    r1_out = ca.get(f"/api/runs/{r1_id}").get_json()["run"]
    assert r1_out["status"] == "completed" and r1_out["outcome"] == "ok" and r1_out["stdout"].strip() == "30"
    assert cb.get(f"/api/runs/{r1_id}").status_code == 403

    r2 = ca.post("/api/runs", json={"problem_id": pid, "language": "python", "source": "a,b=map(int,input().split())\nprint(a+b)", "stdin": "42 58"}, headers=ha)
    r2_id = r2.get_json()["job_id"]
    j2 = db.grading_jobs.find_one({"ref_id": r2_id})
    process_grading_job(db, j2["job_key"], "w1", runner=oc)
    assert ca.get(f"/api/runs/{r2_id}").get_json()["run"]["stdout"].strip() == "100"

    # Submit Accepted (score_percent=100.0), Wrong Answer (0.0), Compile Error, Runtime Error, TLE
    for req_id, code, expected_verdict, expected_pct in [
        ("ok-sub", "a,b=map(int,input().split())\nprint(a+b)", "accepted", 100.0),
        ("wa-sub", "# WRONG\nprint(999)", "wrong_answer", 0.0),
        ("ce-sub", "BAD_SYNTAX", "compile_error", 0.0),
        ("re-sub", "DIV_ZERO", "runtime_error", 0.0),
        ("tle-sub", "LOOP", "timeout", 0.0),
    ]:
        sr = ca.post("/api/submissions", json={"problem_id": pid, "language": "python", "source": code, "client_request_id": req_id}, headers=ha)
        sid = sr.get_json()["submission"]["id"]
        job = db.grading_jobs.find_one({"ref_id": sid})
        process_grading_job(db, job["job_key"], "w1", runner=oc)
        sub_out = ca.get(f"/api/submissions/{sid}").get_json()["submission"]
        assert sub_out["verdict"] == expected_verdict, (req_id, sub_out)
        assert sub_out["score_percent"] == expected_pct
        assert cb.get(f"/api/submissions/{sid}").status_code == 403
        if expected_verdict == "compile_error":
            assert "SyntaxError" in sub_out["compile_error_summary"]
        if expected_verdict == "runtime_error":
            # Never leak hidden runtime stderr
            assert "ZeroDivisionError" not in str(sub_out)

    # Unknown outcome from runner must become infra_error, never wrong_answer
    class _WeirdRunner:
        def execute(self, **_kwargs):
            return {"outcome": "mystery_status", "stdout": "0\n", "stderr": "", "compile_output": "", "message": "", "runtime_ms": 1, "memory_kb": 1}

    g = grade_against_cases(_WeirdRunner(), "python", "print(0)", [{"input": "0 0", "expected_output": "0"}], 1000, 128)
    assert g["verdict"] == "infra_error" and g["infra_error"] is True

    # RunnerPermanentError fails immediately on attempt 1 (no 3x retry loop)
    class _PermFailRunner:
        def execute(self, **_kwargs):
            raise RunnerPermanentError("OnlineCompiler.io authentication failed (HTTP 401).")

    r_perm = ca.post("/api/runs", json={"problem_id": pid, "language": "python", "source": "print(1)", "stdin": ""}, headers=ha)
    rp_id = r_perm.get_json()["job_id"]
    jp = db.grading_jobs.find_one({"ref_id": rp_id})
    assert process_grading_job(db, jp["job_key"], "w1", runner=_PermFailRunner()) == "failed"
    rp_out = ca.get(f"/api/runs/{rp_id}").get_json()["run"]
    assert rp_out["status"] == "failed" and rp_out["outcome"] == "infra_error"

    # Poison-pill stale processing job at max_retries is marked failed cleanly during reconciliation
    db.grading_jobs.update_one(
        {"job_key": j1["job_key"]},
        {"$set": {"status": "processing", "attempts": 3, "max_retries": 3, "lease_until": db.grading_jobs.find_one({"_id": j1["_id"]})["created_at"]}},
    )
    assert claim_job_lease(db, j1["job_key"], "w2") is None
    reconcile_missed_jobs(db, app.extensions["redis_client"], app.config["REDIS_NAMESPACE"], app.config["WORKER_STREAM_NAME"])
    assert db.grading_jobs.find_one({"_id": j1["_id"]})["status"] == "failed"

    # Ready & languages endpoints expose worker_online / provider without secrets
    ready = ca.get("/api/ready").get_json()
    assert ready["runner_configured"] is True
    assert "worker_online" in ready
    assert "test-key" not in str(ready)
    assert owner["_id"] is not None
