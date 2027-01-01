"""Production hardening tests: fail-fast config, SMTP SSL/TLS, RapidAPI headers, and security headers."""

from __future__ import annotations

import smtplib

import pytest

from backend.app import create_app
from backend.config import load_config
from backend.services.mail_service import MailDeliveryError, send_email
from backend.services.runner_adapter import build_runner_from_config


def test_production_config_rejects_weak_secret_and_seed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_LOCAL_SEED", "false")

    for bad_secret in ("", "dev-insecure-change-me-in-env", "REPLACE_WITH_64_HEX_CHARS", "short"):
        monkeypatch.setenv("SECRET_KEY", bad_secret)
        with pytest.raises(RuntimeError):
            load_config()

    monkeypatch.setenv("SECRET_KEY", "a" * 64)
    monkeypatch.setenv("ALLOW_LOCAL_SEED", "true")
    with pytest.raises(RuntimeError):
        load_config()

    monkeypatch.setenv("ALLOW_LOCAL_SEED", "false")
    cfg = load_config()
    assert cfg["ALLOW_LOCAL_SEED"] is False
    assert cfg["SMTP_FROM"] == ""


def test_mail_service_supports_ssl_port_465_and_requires_sender(app, monkeypatch):
    calls = []

    class FakeSmtpSsl:
        def __init__(self, host, port, timeout=10):
            calls.append(("ssl_init", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def login(self, user, _pw):
            calls.append(("login", user))

        def send_message(self, msg):
            calls.append(("send", msg["From"], msg["To"]))

    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtpSsl)
    monkeypatch.setitem(app.extensions, "mail_transport", None)

    for k, v in {
        "BREVO_API_KEY": "",
        "SMTP_HOST": "smtp.example.org",
        "SMTP_PORT": 465,
        "SMTP_USE_SSL": True,
        "SMTP_USE_TLS": False,
        "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "",
        "SMTP_FROM": "",
    }.items():
        monkeypatch.setitem(app.config, k, v)

    with app.app_context():
        with pytest.raises(MailDeliveryError):
            send_email("student@example.org", "OTP", "Test")

        monkeypatch.setitem(app.config, "SMTP_USERNAME", "noreply@example.org")
        monkeypatch.setitem(app.config, "SMTP_PASSWORD", "secret")
        send_email("student@example.org", "OTP", "Test")

    assert ("ssl_init", "smtp.example.org", 465, 10) in calls
    assert ("send", "noreply@example.org", "student@example.org") in calls


def test_runner_adapter_rapidapi_headers():
    runner = build_runner_from_config(
        {
            "RUNNER_URL": "https://judge0-ce.p.rapidapi.com",
            "RUNNER_TOKEN": "test-key",
            "RUNNER_AUTH_HEADER": "X-Auth-Token",
            "RUNNER_RAPIDAPI_HOST": "judge0-ce.p.rapidapi.com",
        }
    )
    headers = runner._headers()
    assert headers["X-RapidAPI-Key"] == "test-key"
    assert headers["X-RapidAPI-Host"] == "judge0-ce.p.rapidapi.com"
    assert "X-Auth-Token" not in headers


def test_security_headers_hsts_only_when_cookie_secure():
    app_http = create_app({"TESTING": True, "COOKIE_SECURE": False})
    r_http = app_http.test_client().get("/api/health")
    assert r_http.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert "Strict-Transport-Security" not in r_http.headers

    app_https = create_app({"TESTING": True, "COOKIE_SECURE": True})
    r_https = app_https.test_client().get("/api/health")
    assert "max-age=31536000" in (r_https.headers.get("Strict-Transport-Security") or "")
