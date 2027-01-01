"""Liveness and dependency readiness endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify

from backend.extensions import check_dependencies
from backend.services.execution_service import is_worker_online
from backend.services.runner_adapter import build_runner_from_config, resolve_runner_provider

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def liveness():
    """Report application liveness without checking external services."""
    return (
        jsonify(
            {
                "status": "ok",
                "service": "synqora-api",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ),
        200,
    )


@health_bp.get("/ready")
def readiness():
    """Check MongoDB and Redis connectivity with short timeouts; expose no secrets."""
    timeout_ms = int(current_app.config.get("HEALTHCHECK_TIMEOUT_MS", 1500))
    result = check_dependencies(current_app.extensions, timeout_ms=timeout_ms)
    custom_runner = current_app.extensions.get("runner_adapter")
    runner = custom_runner or build_runner_from_config(current_app.config)
    try:
        runner_configured = runner.is_configured
        runner_provider = resolve_runner_provider(current_app.config) if runner_configured else None
    finally:
        if custom_runner is None and hasattr(runner, "close"):
            runner.close()
    worker_online = False
    if result["dependencies"].get("mongo") == "ok":
        stale_s = int(current_app.config.get("WORKER_HEARTBEAT_STALE_SECONDS", 45))
        worker_online = is_worker_online(current_app.extensions["mongo_db"], stale_seconds=stale_s)
    payload = {
        "status": "ready" if result["ready"] else "not_ready",
        "dependencies": result["dependencies"],
        "runner_configured": runner_configured,
        "runner_provider": runner_provider,
        "worker_online": worker_online,
        "email_configured": bool(
            current_app.config.get("BREVO_API_KEY") or current_app.config.get("SMTP_HOST")
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return jsonify(payload), (200 if result["ready"] else 503)
