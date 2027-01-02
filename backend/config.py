"""Explicit configuration loader for SYNQORA (reads root .env)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT_DIR / ".env"

# Load root .env explicitly without overwriting already-exported env vars.
if ENV_FILE.exists():
    load_dotenv(dotenv_path=ENV_FILE, override=False)


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_config(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    is_testing = bool((overrides or {}).get("TESTING")) or app_env == "test"

    default_db = (
        os.environ.get("TEST_MONGO_DB", "synqora_test")
        if is_testing
        else os.environ.get("MONGO_DB", "synqora")
    )
    default_ns = (
        os.environ.get("TEST_REDIS_NAMESPACE", "synqora_test")
        if is_testing
        else os.environ.get("REDIS_NAMESPACE", "synqora")
    )

    secret_key = os.environ.get("SECRET_KEY", "").strip()
    is_prod = app_env == "production" and not is_testing
    allow_local_seed = _as_bool(os.environ.get("ALLOW_LOCAL_SEED"), False)

    if is_prod:
        if (
            not secret_key
            or secret_key == "dev-insecure-change-me-in-env"
            or secret_key.upper().startswith("REPLACE_WITH_")
            or len(secret_key) < 32
        ):
            raise RuntimeError(
                "Production SECRET_KEY must be a unique random string of at least 32 characters."
            )
        if allow_local_seed:
            raise RuntimeError("ALLOW_LOCAL_SEED must be false in production.")
    elif not secret_key:
        # Ephemeral fallback only for non-production environments without .env
        secret_key = "dev-insecure-change-me-in-env"

    smtp_port = _as_int(os.environ.get("SMTP_PORT"), 587)
    smtp_use_ssl = _as_bool(os.environ.get("SMTP_USE_SSL"), default=(smtp_port == 465))

    cfg: dict[str, Any] = {
        "APP_ENV": app_env,
        "TESTING": is_testing,
        "DEBUG": _as_bool(os.environ.get("FLASK_DEBUG"), False) and app_env != "production",
        "SECRET_KEY": secret_key,
        "PUBLIC_ORIGIN": (
            os.environ.get("PUBLIC_ORIGIN")
            or os.environ.get("RENDER_EXTERNAL_URL")
            or "http://localhost:5173"
        ).rstrip("/"),
        "COOKIE_SECURE": _as_bool(
            os.environ.get("COOKIE_SECURE"),
            default=(app_env == "production"),
        ),
        "MONGO_URI": os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017"),
        "MONGO_DB": default_db.strip(),
        "TEST_MONGO_DB": os.environ.get("TEST_MONGO_DB", "synqora_test").strip(),
        "REDIS_URL": os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"),
        "REDIS_NAMESPACE": default_ns.strip(),
        "TEST_REDIS_NAMESPACE": os.environ.get("TEST_REDIS_NAMESPACE", "synqora_test").strip(),
        "SESSION_TTL_SECONDS": max(300, _as_int(os.environ.get("SESSION_TTL_SECONDS"), 28800)),
        "SESSION_COOKIE_NAME": os.environ.get("SESSION_COOKIE_NAME", "cz_session"),
        "CSRF_COOKIE_NAME": os.environ.get("CSRF_COOKIE_NAME", "cz_csrf"),
        "TAB_SESSION_HEADER": os.environ.get("TAB_SESSION_HEADER", "X-Synqora-Session"),
        "BOOTSTRAP_ADMIN_USERNAME": os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip(),
        "BOOTSTRAP_ADMIN_EMAIL": os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip(),
        "BOOTSTRAP_ADMIN_PASSWORD": os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", ""),
        "BOOTSTRAP_ADMIN_FULL_NAME": os.environ.get("BOOTSTRAP_ADMIN_FULL_NAME", "SYNQORA Administrator").strip(),
        "HEALTHCHECK_TIMEOUT_MS": max(200, _as_int(os.environ.get("HEALTHCHECK_TIMEOUT_MS"), 1500)),
        "MAX_SOURCE_BYTES": max(1024, _as_int(os.environ.get("MAX_SOURCE_BYTES"), 65536)),
        "MAX_STDIN_BYTES": max(1024, _as_int(os.environ.get("MAX_STDIN_BYTES"), 65536)),
        "ALLOW_LOCAL_SEED": allow_local_seed,
        "SMTP_HOST": os.environ.get("SMTP_HOST", "").strip(),
        "SMTP_PORT": smtp_port,
        "SMTP_USERNAME": os.environ.get("SMTP_USERNAME", "").strip(),
        "SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", ""),
        "SMTP_USE_TLS": _as_bool(os.environ.get("SMTP_USE_TLS"), default=(not smtp_use_ssl)),
        "SMTP_USE_SSL": smtp_use_ssl,
        "SMTP_FROM": os.environ.get("SMTP_FROM", "").strip(),
        "BREVO_API_KEY": os.environ.get("BREVO_API_KEY", "").strip(),
        "BREVO_SENDER_NAME": os.environ.get("BREVO_SENDER_NAME", "SYNQORA").strip(),
        "BREVO_API_URL": os.environ.get("BREVO_API_URL", "https://api.brevo.com/v3/smtp/email").strip(),
        "RUNNER_PROVIDER": os.environ.get("RUNNER_PROVIDER", "auto").strip().lower(),
        "ONLINECOMPILER_API_KEY": os.environ.get("ONLINECOMPILER_API_KEY", "").strip(),
        "ONLINECOMPILER_URL": os.environ.get(
            "ONLINECOMPILER_URL", "https://api.onlinecompiler.io/api/run-code-sync/"
        ).strip(),
        "ONLINECOMPILER_RUN_TESTS_URL": os.environ.get(
            "ONLINECOMPILER_RUN_TESTS_URL", ""
        ).strip(),
        "ONLINECOMPILER_PYTHON": os.environ.get("ONLINECOMPILER_PYTHON", "python-3.14").strip(),
        "ONLINECOMPILER_C": os.environ.get("ONLINECOMPILER_C", "gcc-15").strip(),
        "ONLINECOMPILER_CPP": os.environ.get("ONLINECOMPILER_CPP", "g++-15").strip(),
        "ONLINECOMPILER_JAVA": os.environ.get("ONLINECOMPILER_JAVA", "openjdk-25").strip(),
        "RUNNER_URL": os.environ.get("RUNNER_URL", "").strip().rstrip("/"),
        "RUNNER_TOKEN": os.environ.get("RUNNER_TOKEN", "").strip(),
        "RUNNER_AUTH_HEADER": os.environ.get("RUNNER_AUTH_HEADER", "X-Auth-Token").strip(),
        "RUNNER_RAPIDAPI_HOST": os.environ.get("RUNNER_RAPIDAPI_HOST", "").strip(),
        "RUNNER_TIMEOUT_SECONDS": max(1.0, _as_float(os.environ.get("RUNNER_TIMEOUT_SECONDS"), 15.0)),
        "RUNNER_MAX_POLL_ATTEMPTS": max(1, _as_int(os.environ.get("RUNNER_MAX_POLL_ATTEMPTS"), 20)),
        "RUNNER_POLL_INTERVAL_SECONDS": max(
            0.05, _as_float(os.environ.get("RUNNER_POLL_INTERVAL_SECONDS"), 0.5)
        ),
        "WORKER_STREAM_NAME": os.environ.get("WORKER_STREAM_NAME", "synqora:jobs").strip(),
        "WORKER_GROUP_NAME": os.environ.get("WORKER_GROUP_NAME", "synqora-workers").strip(),
        "WORKER_CONSUMER_NAME": os.environ.get("WORKER_CONSUMER_NAME", "worker-1").strip(),
        "WORKER_LEASE_SECONDS": max(10, _as_int(os.environ.get("WORKER_LEASE_SECONDS"), 60)),
        "WORKER_MAX_RETRIES": max(1, _as_int(os.environ.get("WORKER_MAX_RETRIES"), 3)),
        "WORKER_BLOCK_MS": min(30000, max(100, _as_int(os.environ.get("WORKER_BLOCK_MS"), 1000))),
        "WORKER_REDIS_CONNECT_TIMEOUT_MS": min(
            30000, max(1000, _as_int(os.environ.get("WORKER_REDIS_CONNECT_TIMEOUT_MS"), 5000))
        ),
        "WORKER_HEARTBEAT_STALE_SECONDS": min(
            300, max(15, _as_int(os.environ.get("WORKER_HEARTBEAT_STALE_SECONDS"), 45))
        ),
        "ALLOW_INLINE_RUNNER_FALLBACK": _as_bool(
            os.environ.get("ALLOW_INLINE_RUNNER_FALLBACK"), default=(not is_testing)
        ),
        "SYNC_EXECUTION_ENABLED": _as_bool(
            os.environ.get("SYNC_EXECUTION_ENABLED"), default=(not is_testing)
        ),
        "SYNC_SUBMIT_MAX_CASES": min(20, max(1, _as_int(os.environ.get("SYNC_SUBMIT_MAX_CASES"), 8))),
        "RUNNER_SUBMIT_CONCURRENCY": min(
            8, max(1, _as_int(os.environ.get("RUNNER_SUBMIT_CONCURRENCY"), 1 if is_testing else 4))
        ),
        "SERVE_FRONTEND": _as_bool(os.environ.get("SERVE_FRONTEND"), False),
        "FRONTEND_DIST_DIR": os.environ.get(
            "FRONTEND_DIST_DIR", str(ROOT_DIR / "frontend" / "dist")
        ).strip(),
        "TRUST_PROXY": _as_bool(os.environ.get("TRUST_PROXY"), default=(app_env == "production")),
        "MAX_CONTENT_LENGTH": 2 * 1024 * 1024,  # 2 MiB max request body
        "JSON_SORT_KEYS": False,
    }
    if overrides:
        cfg.update(overrides)
        if overrides.get("TESTING") and "MONGO_DB" not in overrides:
            cfg["MONGO_DB"] = cfg["TEST_MONGO_DB"]
        if overrides.get("TESTING") and "REDIS_NAMESPACE" not in overrides:
            cfg["REDIS_NAMESPACE"] = cfg["TEST_REDIS_NAMESPACE"]
    return cfg
