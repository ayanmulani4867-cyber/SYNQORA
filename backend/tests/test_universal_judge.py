"""Tests for SYNQORA universal judge, execution modes, checkers, and OnlineCompiler /api/run-tests/."""

from __future__ import annotations

import json
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

from backend.services.grading_service import (
    CHECKER_MODES,
    compare_output,
    grade_against_cases,
    validate_checker_config,
)
from backend.services.harness_service import (
    EXECUTION_MODES,
    validate_execution_mode,
    wrap_source_for_execution,
)
from backend.services.problem_service import _validate_problem_payload, serialize_public_problem
from backend.services.runner_adapter import (
    OnlineCompilerAdapter,
    RunnerPermanentError,
    RunnerUnavailableError,
)


def _mock_response(status_code: int, payload: dict | None = None, headers: dict | None = None, text: str = ""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    resp.text = text or (json.dumps(payload) if payload is not None else "")
    resp.json.return_value = payload if payload is not None else {}
    return resp


def _run_py_snippet(source: str, stdin_text: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, "-c", source],
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=5,
    )
    return proc.returncode, proc.stdout, proc.stderr


class TestExecutionModesAndStandaloneStyles:
    def test_execution_modes_supported(self):
        assert set(EXECUTION_MODES) == {"auto", "standalone", "stdin", "function"}
        assert validate_execution_mode(None) == ("auto", None)
        assert validate_execution_mode("STANDALONE") == ("standalone", None)
        assert validate_execution_mode("invalid")[1] is not None

    @pytest.mark.parametrize(
        "code",
        [
            "a = 10\nb = 20\nc = a + b\nprint(c)\n",
            "print(10 + 20)\n",
            "a = 10\nb = 20\nresult = sum([a, b])\nprint(result)\n",
            "def add(a, b):\n    return a + b\nprint(add(10, 20))\n",
            "class Solution:\n    def add(self, a, b):\n        return a + b\nobj = Solution()\nprint(obj.add(10, 20))\n",
        ],
    )
    def test_standalone_accepts_all_five_approaches(self, code):
        spec = {"name": "add", "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}], "return_type": "int"}
        wrapped = wrap_source_for_execution("python", code, spec, execution_mode="standalone")
        assert wrapped == code
        rc, out, err = _run_py_snippet(wrapped, "")
        assert rc == 0, err
        assert compare_output(out, "30", "token") is True

    def test_stdin_mode_never_wraps_and_rejects_hardcoded_constant(self):
        spec = {"name": "cube", "params": [{"name": "n", "type": "int"}], "return_type": "int"}
        hardcoded = "n = 3\nprint(n ** 3)\n"
        wrapped = wrap_source_for_execution("python", hardcoded, spec, execution_mode="stdin")
        assert wrapped == hardcoded
        # Matches input=3, fails input=4
        _, out1, _ = _run_py_snippet(wrapped, "3\n")
        _, out2, _ = _run_py_snippet(wrapped, "4\n")
        assert compare_output(out1, "27", "token") is True
        assert compare_output(out2, "64", "token") is False

    def test_function_mode_strict_handles_lambda_and_rejects_missing_callable(self):
        spec = {"name": "add", "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}], "return_type": "int"}
        lam = "add = lambda a, b: a + b\n"
        wrapped_ok = wrap_source_for_execution("python", lam, spec, execution_mode="function")
        for inp, exp in [("10 20\n", "30"), ("-5 12\n", "7"), ("0 0\n", "0"), ("1000000 2000000\n", "3000000")]:
            rc, out, err = _run_py_snippet(wrapped_ok, inp)
            assert rc == 0, err
            assert compare_output(out, exp, "token") is True

        missing = "print(30)\n"
        wrapped_bad = wrap_source_for_execution("python", missing, spec, execution_mode="function")
        rc, _, err = _run_py_snippet(wrapped_bad, "10 20\n")
        assert rc != 0
        assert "Define function 'add'" in err

    def test_strict_function_stubs_for_c_cpp_java(self):
        spec = {"name": "add", "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}], "return_type": "int"}
        c_bad = wrap_source_for_execution("c", "int x = 1;", spec, execution_mode="function")
        assert "Define function add" in c_bad
        cpp_bad = wrap_source_for_execution("cpp", "int x = 1;", spec, execution_mode="function")
        assert "Define function add" in cpp_bad
        java_bad = wrap_source_for_execution("java", "class Foo {}", spec, execution_mode="function")
        assert "Define class Solution" in java_bad
        java_sol_bad = wrap_source_for_execution("java", "class Solution { int nope() { return 0; } }", spec, execution_mode="function")
        assert "Define method add" in java_sol_bad

    def test_single_line_cpp_and_java_class_solution_wrapping(self):
        spec_list = {
            "name": "doubleAll",
            "params": [{"name": "nums", "type": "int_list"}],
            "return_type": "int_list",
        }
        cpp_src = "class Solution { public: std::vector<int> doubleAll(std::vector<int> nums) { return nums; } };"
        wrapped_cpp = wrap_source_for_execution("cpp", cpp_src, spec_list, execution_mode="auto")
        assert "Solution().doubleAll(_a0)" in wrapped_cpp
        assert "#include <vector>" in wrapped_cpp

        java_src = "class Solution { public int[] doubleAll(int[] nums) { return nums; } }"
        wrapped_java = wrap_source_for_execution("java", java_src, spec_list, execution_mode="auto")
        assert "new Solution().doubleAll(_a0)" in wrapped_java
        assert "java.util.Arrays.toString" in wrapped_java


class TestUniversalCheckers:
    def test_all_ten_checkers_present(self):
        assert len(CHECKER_MODES) == 10
        assert compare_output("10 20\n", "10 20", "exact") is True
        assert compare_output("10   20\n", "10 20", "exact") is False
        assert compare_output("10   20\n\n", "10\n20", "token") is True
        assert compare_output("3.1415926", "3.1415927", "float", {"float_tolerance": 1e-6}) is True
        assert compare_output("3.14", "3.15", "float", {"float_tolerance": 1e-4}) is False
        assert compare_output("[1, 2, [3, true]]", "[1, 2, [3, True]]", "json") is True
        assert compare_output("[1]", "[true]", "json") is False
        assert compare_output("b a c", "c b a", "unordered_tokens") is True
        assert compare_output("row2\nrow1\n", "row1\nrow2", "unordered_lines") is True
        assert compare_output("[3, 1, 2]", "[1, 2, 3]", "numeric_set") is True
        assert compare_output("[1, 1, 2]", "[1, 2, 2]", "numeric_set") is False
        assert compare_output("YeS", "yes", "case_insensitive") is True
        assert compare_output("alpha", "beta || alpha", "one_of") is True
        assert compare_output("gamma", "beta", "one_of", {"accepted_outputs": ["gamma"]}) is True
        assert compare_output("ID-42", "", "regex", {"pattern": r"ID-\d+"}) is True
        assert compare_output("ID-xx", "", "regex", {"pattern": r"ID-\d+"}) is False

    def test_checker_config_validation_blocks_unsafe_values(self):
        assert validate_checker_config("float", {"float_tolerance": float("nan")})[1] is not None
        assert validate_checker_config("float", {"float_tolerance": 2.0})[1] is not None
        assert validate_checker_config("regex", {"pattern": "(a+)+$"})[1] is not None
        assert validate_checker_config("regex", {"pattern": "["})[1] is not None
        cfg, err = validate_checker_config("float", {"float_tolerance": 1e-5})
        assert err is None and cfg == {"float_tolerance": 1e-5}


class TestOnlineCompilerBatchRunTests:
    def test_execute_tests_uses_run_tests_endpoint_and_headers(self):
        sess = MagicMock()
        captured = {}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["body"] = json
            captured["timeout"] = timeout
            return _mock_response(
                200,
                {
                    "verdict": "accepted",
                    "score": 100.0,
                    "passed": 2,
                    "total": 2,
                    "compile_error": None,
                    "submission": "sub_abc123",
                    "tests": [
                        {"verdict": "accepted", "hidden": False, "time": "0.021", "memory": "12000", "output": "30\n", "error": "", "truncated": False},
                        {"verdict": "accepted", "hidden": False, "time": "0.019", "memory": "12100", "output": "7\n", "error": "", "truncated": False},
                    ],
                },
            )

        sess.post.side_effect = fake_post
        adapter = OnlineCompilerAdapter(api_key="oc_test_secret_key", session=sess)
        assert adapter.run_tests_url == "https://api.onlinecompiler.io/api/run-tests/"

        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="a, b = map(int, input().split())\nprint(a + b)",
            hidden_cases=[
                {"input": "10 20\n", "expected_output": "30"},
                {"input": "3 4\n", "expected_output": "7"},
            ],
            time_limit_ms=1000,
            memory_limit_mb=16,
            checker_mode="token",
            idempotency_key="synqora-sub-42",
        )
        assert captured["url"] == "https://api.onlinecompiler.io/api/run-tests/"
        assert captured["headers"]["Authorization"] == "oc_test_secret_key"
        assert "Bearer" not in captured["headers"]["Authorization"]
        assert captured["headers"]["Idempotency-Key"] == "synqora-sub-42"
        assert captured["body"]["compiler"] == "python-3.14"
        assert captured["body"]["checker"] == "tokens"
        assert captured["body"]["memory_limit"] == 128
        assert graded["verdict"] == "accepted"
        assert graded["passed_count"] == 2
        assert graded["total_count"] == 2
        # Never leaks stdout/input/expected_output inside case_outcomes.
        for co in graded["case_outcomes"]:
            assert set(co.keys()) == {"case_index", "verdict", "runtime_ms", "memory_kb"}

    def test_python_syntax_error_promoted_to_compile_error(self):
        sess = MagicMock()
        sess.post.return_value = _mock_response(
            200,
            {
                "verdict": "runtime_error",
                "compile_error": None,
                "tests": [
                    {
                        "verdict": "runtime_error",
                        "hidden": False,
                        "time": "0.005",
                        "memory": "14000",
                        "output": "",
                        "error": '  File "main.py", line 1\n    n =\n       ^\nSyntaxError: invalid syntax\n',
                        "truncated": False,
                    },
                    {"verdict": "wrong_answer", "hidden": False, "time": "0.005", "memory": "14000", "output": "", "error": "", "truncated": False},
                ],
            },
        )
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="n =",
            hidden_cases=[{"input": "3", "expected_output": "27"}, {"input": "4", "expected_output": "64"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
            checker_mode="token",
        )
        assert graded["verdict"] == "compile_error"
        assert graded["passed_count"] == 0
        assert "SyntaxError" in graded["error_summary"]

    def test_429_retry_then_infra_error_never_wrong_answer(self, monkeypatch):
        monkeypatch.setattr("backend.services.runner_adapter.time.sleep", lambda _s: None)
        sess = MagicMock()
        sess.post.return_value = _mock_response(429, headers={"Retry-After": "1"}, text="rate limited")
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print(1)",
            hidden_cases=[{"input": "", "expected_output": "1"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
        )
        assert sess.post.call_count == 3
        assert graded["verdict"] == "infra_error"
        assert graded["infra_error"] is True
        assert graded["permanent_error"] is False

    def test_incomplete_batch_is_retryable_infra_error(self):
        sess = MagicMock()
        sess.post.return_value = _mock_response(
            200,
            {
                "verdict": "incomplete",
                "tests": [
                    {"verdict": "accepted", "hidden": False, "output": "1", "time": "0.01", "memory": "8000", "truncated": False},
                    {"verdict": "skipped", "hidden": False},
                ],
            },
        )
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print(1)",
            hidden_cases=[{"input": "", "expected_output": "1"}, {"input": "", "expected_output": "1"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
        )
        assert graded["verdict"] == "infra_error"
        assert graded["infra_error"] is True
        assert graded["permanent_error"] is False

    def test_404_on_run_tests_falls_back_to_run_code_sync(self):
        sess = MagicMock()
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(url)
            if url.endswith("/api/run-tests/"):
                return _mock_response(404, {"error": "Not found"})
            return _mock_response(
                200,
                {"output": "30\n", "error": "", "status": "success", "exit_code": 0, "time": "0.02", "memory": "9000"},
            )

        sess.post.side_effect = fake_post
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print(30)",
            hidden_cases=[{"input": "", "expected_output": "30"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
            checker_mode="token",
        )
        assert calls == [
            "https://api.onlinecompiler.io/api/run-tests/",
            "https://api.onlinecompiler.io/api/run-code-sync/",
        ]
        assert graded["verdict"] == "accepted"

    def test_401_is_permanent_infra_error(self):
        sess = MagicMock()
        sess.post.return_value = _mock_response(401, {"error": "Unauthorized"})
        adapter = OnlineCompilerAdapter(api_key="bad_key", session=sess)
        with pytest.raises(RunnerPermanentError):
            adapter.execute("python", "print(1)")
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print(1)",
            hidden_cases=[{"input": "", "expected_output": "1"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
        )
        assert graded["verdict"] == "infra_error"
        assert graded["permanent_error"] is True

    def test_truncated_output_native_vs_custom_checker(self):
        sess = MagicMock()

        def fake_post(url, headers=None, json=None, timeout=None):
            if url.endswith("/api/run-tests/"):
                return _mock_response(
                    200,
                    {
                        "verdict": "accepted",
                        "tests": [
                            {"verdict": "accepted", "hidden": False, "output": "[1, 2", "truncated": True, "time": "0.02", "memory": "10000"}
                        ],
                    },
                )
            return _mock_response(
                200,
                {"output": "[1, 2]", "error": "", "status": "success", "exit_code": 0, "time": "0.02", "memory": "10000"},
            )

        sess.post.side_effect = fake_post
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        # Native checker trusts OC verdict on truncated output (1 call only).
        g_native = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print(1)",
            hidden_cases=[{"input": "", "expected_output": "1"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
            checker_mode="token",
        )
        assert g_native["verdict"] == "accepted"
        assert sess.post.call_count == 1
        # Custom checker re-runs single case via /api/run-code-sync/.
        g_custom = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="print('[1, 2]')",
            hidden_cases=[{"input": "", "expected_output": "[1, 2]"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
            checker_mode="json",
        )
        assert g_custom["verdict"] == "accepted"
        assert sess.post.call_count == 3

    def test_timeout_and_memory_limit_verdicts(self):
        sess = MagicMock()
        sess.post.return_value = _mock_response(
            200,
            {
                "verdict": "time_limit_exceeded",
                "tests": [
                    {"verdict": "time_limit_exceeded", "hidden": False, "time": "1.02", "memory": "12000", "truncated": False},
                    {"verdict": "memory_limit_exceeded", "hidden": False, "time": "0.40", "memory": "131072", "truncated": False},
                ],
            },
        )
        adapter = OnlineCompilerAdapter(api_key="oc_test_key", session=sess)
        graded = grade_against_cases(
            runner=adapter,
            language="python",
            source_code="while True: pass",
            hidden_cases=[{"input": "", "expected_output": "1"}, {"input": "", "expected_output": "2"}],
            time_limit_ms=1000,
            memory_limit_mb=128,
        )
        assert graded["verdict"] == "timeout"
        assert [c["verdict"] for c in graded["case_outcomes"]] == ["timeout", "memory_limit"]


class TestProblemValidationAndSecrecy:
    def test_validate_problem_requires_function_spec_for_function_mode(self):
        base = {
            "title": "Add Fixed",
            "topic": "Basic Programming",
            "difficulty": "easy",
            "statement": "Compute and print 10 + 20.",
            "input_format": "No input required.",
            "output_format": "Print 30.",
            "execution_mode": "function",
            "checker_mode": "token",
            "sample_cases": [{"input": "", "output": "30"}],
            "hidden_cases": [{"input": "", "output": "30"}],
        }
        _, _, err = _validate_problem_payload(base, require_hidden=True)
        assert err is not None and "function_spec" in err

        base["execution_mode"] = "standalone"
        data, hidden, err = _validate_problem_payload(base, require_hidden=True)
        assert err is None
        assert data["execution_mode"] == "standalone"
        assert len(hidden) == 1

        # Starter code strictly forbidden.
        base["starter_code"] = "print(30)"
        _, _, err_sc = _validate_problem_payload(base, require_hidden=True)
        assert err_sc is not None

        # Public serializer exposes execution_mode & checker_config, never hidden_cases.
        doc = {
            **data,
            "_id": "abc",
            "status": "published",
            "latest_version": 1,
            "hidden_case_count": 1,
            "hidden_cases": hidden,
        }
        pub = serialize_public_problem(doc)
        assert pub["execution_mode"] == "standalone"
        assert "checker_config" in pub
        assert "hidden_cases" not in pub
