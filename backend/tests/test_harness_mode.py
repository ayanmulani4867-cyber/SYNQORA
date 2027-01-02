"""Tests for LeetCode-style function harness wrapping and dual stdin/function execution."""

from __future__ import annotations

from backend.services.harness_service import validate_function_spec, wrap_source_for_execution
from backend.services.problem_service import ensure_beginner_function_specs, seed_beginner_problems
from backend.tests.conftest import login_client, make_user


def test_validate_and_wrap_all_four_languages():
    add_spec = {
        "name": "add",
        "params": [{"name": "a", "type": "int"}, {"name": "b", "type": "int"}],
        "return_type": "int",
    }
    valid, err = validate_function_spec(add_spec)
    assert err is None and valid == add_spec

    # Reject unsafe identifiers or empty params
    assert validate_function_spec({"name": "add(); rm -rf", "params": [{"name": "a", "type": "int"}]})[1] is not None
    assert validate_function_spec({"name": "main", "params": [{"name": "a", "type": "int"}]})[1] is not None
    assert validate_function_spec({"name": "add", "params": []})[1] is not None

    # Python: wraps standalone def & class Solution; skips input(), __name__, and hardcoded constants
    py_fn = "def add(a, b):\n    return a + b\n"
    wrapped_py = wrap_source_for_execution("python", py_fn, add_spec)
    assert "_synqora_run()" in wrapped_py and wrapped_py.startswith(py_fn)

    py_sol = "class Solution:\n    def add(self, a, b):\n        return a + b\n"
    assert "_synqora_run()" in wrap_source_for_execution("python", py_sol, add_spec)

    py_stdin = "a, b = map(int, input().split())\nprint(a + b)\n"
    assert wrap_source_for_execution("python", py_stdin, add_spec) == py_stdin

    py_hardcoded = "a = 10\nb = 20\nprint(a + b)\n"
    assert wrap_source_for_execution("python", py_hardcoded, add_spec) == py_hardcoded

    # C: wraps standalone function; skips main() / scanf()
    c_fn = "int add(int a, int b) {\n    return a + b;\n}\n"
    wrapped_c = wrap_source_for_execution("c", c_fn, add_spec)
    assert "int main(void)" in wrapped_c and "add(_a0, _a1)" in wrapped_c
    assert "int _a0;" in wrapped_c and "int _a1;" in wrapped_c

    c_full = '#include <stdio.h>\nint main() { int a,b; scanf("%d %d",&a,&b); printf("%d",a+b); return 0; }'
    assert wrap_source_for_execution("c", c_full, add_spec) == c_full

    # C++: wraps class Solution and standalone function; skips main() / cin
    cpp_sol = "class Solution {\npublic:\n    int add(int a, int b) { return a + b; }\n};\n"
    wrapped_cpp = wrap_source_for_execution("cpp", cpp_sol, add_spec)
    assert "Solution().add(_a0, _a1)" in wrapped_cpp

    cpp_fn = "int add(int a, int b) { return a + b; }\n"
    wrapped_cpp_fn = wrap_source_for_execution("cpp", cpp_fn, add_spec)
    assert "add(_a0, _a1)" in wrapped_cpp_fn and "Solution()." not in wrapped_cpp_fn

    cpp_full = "#include <iostream>\nint main(){int a,b;std::cin>>a>>b;std::cout<<a+b;}"
    assert wrap_source_for_execution("cpp", cpp_full, add_spec) == cpp_full

    # Java: wraps public class Solution (normalized) and skips Main.main()
    java_sol = "public class Solution {\n    public int add(int a, int b) { return a + b; }\n}\n"
    wrapped_java = wrap_source_for_execution("java", java_sol, add_spec)
    assert "public class Main" in wrapped_java
    assert "public class Solution" not in wrapped_java
    assert "new Solution().add(_a0, _a1)" in wrapped_java

    java_full = "public class Main { public static void main(String[] args) { System.out.println(1); } }"
    assert wrap_source_for_execution("java", java_full, add_spec) == java_full


def test_execution_wraps_function_and_preserves_original_source(app):
    admin = make_user(app, "hadm@example.com", "hadm", role="admin")
    make_user(app, "hstu@example.com", "hstu", role="student")
    admin_c, admin_h = login_client(app, "hadm@example.com")
    stud_c, stud_h = login_client(app, "hstu@example.com")

    # Simulate legacy problem without function_spec first, then attach via ensure_beginner_function_specs()
    legacy = admin_c.post(
        "/api/problems",
        json={
            "title": "Addition of Two Numbers",
            "topic": "Basics",
            "difficulty": "easy",
            "visibility": "public",
            "statement": "Write a program to read two integers from the user and calculate their sum",
            "input_format": "Two integers",
            "output_format": "Sum",
            "allowed_languages": ["c", "cpp", "java", "python"],
            "memory_limit_mb": 128,
            "checker_mode": "token",
            "sample_cases": [{"input": "10 20\n", "output": "30"}],
            "hidden_cases": [{"input": "5 7\n", "output": "12"}],
        },
        headers=admin_h,
    )
    assert legacy.status_code == 201
    legacy_id = legacy.get_json()["problem"]["id"]
    admin_c.post(f"/api/problems/{legacy_id}/publish", headers=admin_h)

    with app.app_context():
        seeded = seed_beginner_problems(actor=admin)
        assert ensure_beginner_function_specs(actor=admin) == 1
        assert ensure_beginner_function_specs(actor=admin) == 0  # idempotent

    legacy_after = stud_c.get(f"/api/problems/{legacy_id}").get_json()["problem"]
    assert "do not need to call `input()`" in legacy_after["statement"]

    cube_id = [s["problem_id"] for s in seeded if s["title"] == "Find the Cube of a Number"][0]
    detail = stud_c.get(f"/api/problems/{cube_id}").get_json()["problem"]
    assert detail["function_spec"] == {
        "name": "cube",
        "params": [{"name": "n", "type": "int"}],
        "return_type": "int",
    }

    seen_sources: list[str] = []

    class _HarnessCaptureRunner:
        is_configured = True

        def execute(self, language, source_code, stdin, time_limit_ms, memory_limit_mb):
            seen_sources.append(source_code)
            n = int(stdin.strip())
            return {
                "outcome": "ok",
                "stdout": f"{n ** 3}\n",
                "stderr": "",
                "compile_output": "",
                "message": "",
                "runtime_ms": 5,
                "memory_kb": 1000,
            }

    old_sync = app.config.get("SYNC_EXECUTION_ENABLED")
    app.config["SYNC_EXECUTION_ENABLED"] = True
    app.extensions["runner_adapter"] = _HarnessCaptureRunner()
    try:
        user_code = "def cube(n):\n    return n ** 3\n"
        r = stud_c.post(
            "/api/runs",
            json={
                "problem_id": cube_id,
                "language": "python",
                "source": user_code,
                "input_source": "sample",
                "sample_index": 0,
            },
            headers=stud_h,
        )
        assert r.status_code == 200
        assert "_synqora_run()" in seen_sources[-1]
        assert r.get_json()["run"]["stdout"].strip() == "27"

        sub = stud_c.post(
            "/api/submissions",
            json={
                "problem_id": cube_id,
                "language": "python",
                "source": user_code,
                "client_request_id": "fn-cube-1",
            },
            headers=stud_h,
        )
        assert sub.status_code == 200
        sub_doc = sub.get_json()["submission"]
        assert sub_doc["verdict"] == "accepted"
        assert sub_doc["passed_count"] == 5
        assert sub_doc["source"] == user_code  # Original source preserved without harness
    finally:
        app.config["SYNC_EXECUTION_ENABLED"] = old_sync
