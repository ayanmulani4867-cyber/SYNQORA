"""Liveness and dependency readiness endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify

from backend.extensions import check_dependencies

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def liveness():
    """Report application liveness without checking external services."""
    return (
        jsonify(
            {
                "status": "ok",
                "service": "codezero-api",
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
    runner_configured = bool(current_app.config.get("RUNNER_URL"))
    payload = {
        "status": "ready" if result["ready"] else "not_ready",
        "dependencies": result["dependencies"],
        "runner_configured": runner_configured,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return jsonify(payload), (200 if result["ready"] else 503)
