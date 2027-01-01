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
    from backend.cache_utils import SHARED_IO_POOL, cache_get_or_compute

    app_obj = current_app._get_current_object()
    testing = bool(app_obj.config.get("TESTING"))
    timeout_ms = int(app_obj.config.get("HEALTHCHECK_TIMEOUT_MS", 1500))
    stale_s = int(app_obj.config.get("WORKER_HEARTBEAT_STALE_SECONDS", 45))
    db = app_obj.extensions["mongo_db"]
    cache_key = f"ready:{id(app_obj)}"

    def _compute():
        f_deps = SHARED_IO_POOL.submit(check_dependencies, app_obj.extensions, timeout_ms)
        f_worker = SHARED_IO_POOL.submit(is_worker_online, db, stale_s)
        result = f_deps.result()
        worker_online = f_worker.result() if result["dependencies"].get("mongo") == "ok" else False

        custom_runner = app_obj.extensions.get("runner_adapter")
        runner = custom_runner or build_runner_from_config(app_obj.config)
        try:
            runner_configured = runner.is_configured
            runner_provider = resolve_runner_provider(app_obj.config) if runner_configured else None
        finally:
            if custom_runner is None and hasattr(runner, "close"):
                runner.close()

        payload = {
            "status": "ready" if result["ready"] else "not_ready",
            "dependencies": result["dependencies"],
            "runner_configured": runner_configured,
            "runner_provider": runner_provider,
            "worker_online": worker_online,
            "email_configured": bool(
                app_obj.config.get("BREVO_API_KEY") or app_obj.config.get("SMTP_HOST")
            ),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        status_code = 200 if result["ready"] else 503
        return (payload, status_code)

    if testing:
        payload, status_code = _compute()
    else:
        payload, status_code = cache_get_or_compute(
            cache_key,
            lambda val: 10.0 if val[1] == 200 else 2.0,
            _compute,
        )
    return jsonify(payload), status_code
