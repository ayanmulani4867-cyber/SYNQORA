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
    from concurrent.futures import ThreadPoolExecutor
    from backend.cache_utils import cache_get, cache_set

    testing = bool(current_app.config.get("TESTING"))
    cache_key = f"ready:{id(current_app._get_current_object())}"
    if not testing:
        cached = cache_get(cache_key)
        if cached is not None:
            payload, status_code = cached
            return jsonify(payload), status_code

    timeout_ms = int(current_app.config.get("HEALTHCHECK_TIMEOUT_MS", 1500))
    stale_s = int(current_app.config.get("WORKER_HEARTBEAT_STALE_SECONDS", 45))
    db = current_app.extensions["mongo_db"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_deps = pool.submit(check_dependencies, current_app.extensions, timeout_ms)
        f_worker = pool.submit(is_worker_online, db, stale_s)
        result = f_deps.result()
        worker_online = f_worker.result() if result["dependencies"].get("mongo") == "ok" else False

    custom_runner = current_app.extensions.get("runner_adapter")
    runner = custom_runner or build_runner_from_config(current_app.config)
    try:
        runner_configured = runner.is_configured
        runner_provider = resolve_runner_provider(current_app.config) if runner_configured else None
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
            current_app.config.get("BREVO_API_KEY") or current_app.config.get("SMTP_HOST")
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    status_code = 200 if result["ready"] else 503
    if not testing:
        cache_set(cache_key, (payload, status_code), ttl_seconds=(10.0 if result["ready"] else 2.0))
    return jsonify(payload), status_code
