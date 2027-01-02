"""Tests for OnlineCompiler.io runner adapter and Brevo HTTP transactional email API."""

from __future__ import annotations

import pytest
import requests

from backend.services import mail_service
from backend.extensions import create_worker_redis_client
from backend.services.mail_service import MailDeliveryError, send_email
from backend.services.runner_adapter import (
    OnlineCompilerAdapter,
    RunnerPermanentError,
    RunnerUnavailableError,
    build_runner_from_config,
    resolve_runner_provider,
)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_onlinecompiler_auto_selected_and_java_memory_floor():
    cfg = {
        "RUNNER_PROVIDER": "auto",
        "ONLINECOMPILER_API_KEY": "test-oc-key",
        "ONLINECOMPILER_URL": "https://api.onlinecompiler.io/api/run-code-sync/",
    }
    assert resolve_runner_provider(cfg) == "onlinecompiler"
    runner = build_runner_from_config(cfg)
    assert isinstance(runner, OnlineCompilerAdapter)
    assert runner.is_configured

    langs = runner.discover_languages()
    assert set(langs.keys()) == {"python", "c", "cpp", "java"}
    assert langs["python"]["id"] == "python-3.14"

    captured = {}

    class _FakeSession:
        def post(self, url, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _FakeResponse(
                200,
                {
                    "output": "30\n",
                    "error": "",
                    "status": "success",
                    "exit_code": 0,
                    "signal": None,
                    "time": "0.5885",
                    "memory": "235520",
                },
            )

    runner._session = _FakeSession()
    res = runner.execute("java", "public class Main{}", stdin="10\n20", time_limit_ms=1000, memory_limit_mb=128)
    assert captured["headers"]["Authorization"] == "test-oc-key"  # raw key, no Bearer
    assert captured["json"]["compiler"] == "openjdk-25"
    assert captured["json"]["input"] == "10\n20"  # multiline stdin preserved verbatim
    assert captured["json"]["memory_limit"] == 512  # Java 25 floor prevents exit code 137
    assert res["outcome"] == "ok"
    assert res["stdout"] == "30\n"
    assert res["runtime_ms"] == 588.5
    assert res["memory_kb"] == 235520

    # Tabs, spaces, negative numbers, and empty stdin preserved verbatim
    runner.execute("python", "print(1)", stdin="-5\t10\n-20  30", memory_limit_mb=16)
    assert captured["json"]["input"] == "-5\t10\n-20  30"
    assert captured["json"]["memory_limit"] == 128  # Python 3.14 floor avoids false exit-137 OOM on errors
    runner.execute("c", "int main(){}", stdin="", memory_limit_mb=16)
    assert captured["json"]["input"] == ""
    assert captured["json"]["memory_limit"] == 128
    runner.execute("cpp", "int main(){}", stdin="1 2", memory_limit_mb=16)
    assert captured["json"]["memory_limit"] == 128
    runner.execute("cpp", "int main(){}", stdin="1 2", memory_limit_mb=256)
    assert captured["json"]["memory_limit"] == 256
    runner.execute("python", "print(1)", stdin="", memory_limit_mb=1024)
    assert captured["json"]["memory_limit"] == 512
    runner.close()  # Must not raise AttributeError when _custom_session is set



def test_onlinecompiler_error_classification_and_http_error():
    runner = OnlineCompilerAdapter(api_key="secret-k")

    # Python syntax error -> compile_error
    r_py_syn = runner.normalize_result(
        {"status": "error", "exit_code": 1, "time": "0.07", "error": 'SyntaxError: invalid syntax\n'},
        language="python",
    )
    assert r_py_syn["outcome"] == "compile_error"
    assert "SyntaxError" in r_py_syn["compile_output"]

    # Python ZeroDivisionError -> runtime_error
    r_py_rt = runner.normalize_result(
        {
            "status": "error",
            "exit_code": 1,
            "time": "0.07",
            "error": 'Traceback (most recent call last):\nZeroDivisionError: division by zero\n',
        },
        language="python",
    )
    assert r_py_rt["outcome"] == "runtime_error"

    # C compile error (time=0.0000) -> compile_error
    r_c_ce = runner.normalize_result(
        {"status": "error", "exit_code": 1, "time": "0.0000", "error": "code.c:1:13: error: undeclared"},
        language="c",
    )
    assert r_c_ce["outcome"] == "compile_error"

    # Java compile error -> compile_error
    r_java_ce = runner.normalize_result(
        {"status": "error", "exit_code": 1, "time": "0.47", "error": "Main.java:1: error: ';'\nerror: compilation failed"},
        language="java",
    )
    assert r_java_ce["outcome"] == "compile_error"

    # Timeout & OOM
    assert runner.normalize_result({"status": "error", "exit_code": 124}, "python")["outcome"] == "timeout"
    assert runner.normalize_result({"status": "error", "exit_code": 137, "signal": 9}, "cpp")["outcome"] == "memory_limit"

    # Non-200 never leaks API key
    class _FailSession:
        def post(self, *args, **kwargs):
            return _FakeResponse(401, {"error": "secret-k rejected"})

    runner._session = _FailSession()
    with pytest.raises(RunnerUnavailableError) as exc_info:
        runner.execute("python", "print(1)")
    assert "secret-k" not in str(exc_info.value)


def test_brevo_http_api_mail_and_ip_hint(app, monkeypatch):
    monkeypatch.setitem(app.extensions, "mail_transport", None)
    sent = {}

    def _fake_post_ok(url, headers=None, json=None, timeout=None):
        sent["url"] = url
        sent["headers"] = headers
        sent["json"] = json
        return _FakeResponse(201, {"messageId": "abc"})

    monkeypatch.setattr(mail_service.requests, "post", _fake_post_ok)

    for k, v in {
        "BREVO_API_KEY": "xkeysib-test-only",
        "BREVO_SENDER_NAME": "SYNQORA",
        "SMTP_FROM": "",
        "SMTP_USERNAME": "",
    }.items():
        monkeypatch.setitem(app.config, k, v)

    with app.app_context():
        with pytest.raises(MailDeliveryError):
            send_email("student@example.org", "Verify", "Code 123456")

        monkeypatch.setitem(app.config, "SMTP_FROM", "verified@example.org")
        send_email("student@example.org", "Verify", "Code 123456")

    assert sent["url"] == "https://api.brevo.com/v3/smtp/email"
    assert sent["headers"]["api-key"] == "xkeysib-test-only"
    assert sent["json"]["sender"] == {"name": "SYNQORA", "email": "verified@example.org"}

    def _fake_post_ip_blocked(url, headers=None, json=None, timeout=None):
        return _FakeResponse(401, {"message": "unrecognised IP address 1.2.3.4"})

    monkeypatch.setattr(mail_service.requests, "post", _fake_post_ip_blocked)
    with app.app_context():
        with pytest.raises(MailDeliveryError) as exc_info:
            send_email("student@example.org", "Verify", "Code 123456")
    assert "Brevo Security" in str(exc_info.value)
    assert "xkeysib-test-only" not in str(exc_info.value)


def test_onlinecompiler_hardening_url_bearer_compile_errors_and_permanent_4xx():
    # URL normalization + accidental Bearer prefix stripping
    adapter = OnlineCompilerAdapter(api_key="Bearer oc-raw-123", api_url="https://api.onlinecompiler.io")
    assert adapter.api_url == "https://api.onlinecompiler.io/api/run-code-sync/"
    assert adapter.api_key == "oc-raw-123"

    # Explicit non-onlinecompiler RUNNER_URL must not leak into OnlineCompilerAdapter
    oc_empty = build_runner_from_config(
        {
            "RUNNER_PROVIDER": "onlinecompiler",
            "ONLINECOMPILER_API_KEY": "",
            "RUNNER_URL": "https://judge0-ce.p.rapidapi.com",
            "RUNNER_TOKEN": "rapidapi-secret",
        }
    )
    assert isinstance(oc_empty, OnlineCompilerAdapter)
    assert oc_empty.is_configured is False

    # Missing status with exit_code=0 is still ok
    assert adapter.normalize_result({"output": "30\n", "exit_code": 0}, "python")["outcome"] == "ok"

    # C/C++ compile error with NON-ZERO time & linker error still classified as compile_error
    r_cpp_ce = adapter.normalize_result(
        {
            "status": "error",
            "exit_code": 1,
            "time": "0.025",
            "error": "main.cpp:4:5: error: expected ';' before 'return'\n",
        },
        "cpp",
    )
    assert r_cpp_ce["outcome"] == "compile_error"

    r_ld_ce = adapter.normalize_result(
        {
            "status": "error",
            "exit_code": 1,
            "time": "0.030",
            "error": "/usr/bin/ld: undefined reference to `foo()'\ncollect2: error: ld returned 1 exit status\n",
        },
        "cpp",
    )
    assert r_ld_ce["outcome"] == "compile_error"

    # Java wrong public class name compile error
    r_java_cls = adapter.normalize_result(
        {
            "status": "error",
            "exit_code": 1,
            "time": "0.42",
            "error": "Solution.java:1: error: class Solution is public, should be declared in a file named Solution.java\n",
        },
        "java",
    )
    assert r_java_cls["outcome"] == "compile_error"

    # API-level error with exit_code=None becomes infra_error, not runtime_error
    r_api_err = adapter.normalize_result(
        {"status": "error", "exit_code": None, "error": "Invalid compiler identifier"},
        "python",
    )
    assert r_api_err["outcome"] == "infra_error"

    # String signal SIGKILL -> memory_limit
    assert (
        adapter.normalize_result({"status": "error", "exit_code": 1, "signal": "SIGKILL"}, "c")["outcome"]
        == "memory_limit"
    )

    # HTTP 401 raises RunnerPermanentError immediately (1 attempt, not 3 retries) and never leaks key
    calls = {"count": 0}

    class _AuthFailSession:
        def post(self, *args, **kwargs):
            calls["count"] += 1
            return _FakeResponse(401, {"error": "Bad key oc-raw-123"})

    adapter._session = _AuthFailSession()
    with pytest.raises(RunnerPermanentError) as exc_info:
        adapter.execute("python", "print(1)")
    assert calls["count"] == 1
    assert "oc-raw-123" not in str(exc_info.value)

    # HTTP 429 retries and respects Retry-After
    rl_calls = {"count": 0}

    class _RateLimitThenOkSession:
        def post(self, *args, **kwargs):
            rl_calls["count"] += 1
            if rl_calls["count"] == 1:
                resp = _FakeResponse(429, {"error": "rate limited"})
                resp.headers = {"Retry-After": "0.5"}
                return resp
            return _FakeResponse(200, {"status": "success", "exit_code": 0, "output": "30\n"})

    adapter._session = _RateLimitThenOkSession()
    res_ok = adapter.execute("python", "print(30)")
    assert rl_calls["count"] == 2
    assert res_ok["outcome"] == "ok"


def test_worker_redis_client_socket_timeout_exceeds_block_ms():
    client = create_worker_redis_client("redis://127.0.0.1:6379/0", block_ms=15000, connect_timeout_ms=5000)
    try:
        kwargs = client.connection_pool.connection_kwargs
        assert kwargs["socket_timeout"] >= 25.0
        assert kwargs["socket_connect_timeout"] >= 5.0
    finally:
        client.close()
