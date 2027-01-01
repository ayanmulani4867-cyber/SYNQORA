"""Tests for OnlineCompiler.io runner adapter and Brevo HTTP transactional email API."""

from __future__ import annotations

import pytest
import requests

from backend.services import mail_service
from backend.services.mail_service import MailDeliveryError, send_email
from backend.services.runner_adapter import (
    OnlineCompilerAdapter,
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
    res = runner.execute("java", "public class Main{}", stdin="10 20", time_limit_ms=1000, memory_limit_mb=128)
    assert captured["headers"]["Authorization"] == "test-oc-key"  # raw key, no Bearer
    assert captured["json"]["compiler"] == "openjdk-25"
    assert captured["json"]["memory_limit"] == 512  # Java 25 floor prevents exit code 137
    assert res["outcome"] == "ok"
    assert res["stdout"] == "30\n"
    assert res["runtime_ms"] == 588.5
    assert res["memory_kb"] == 235520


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
