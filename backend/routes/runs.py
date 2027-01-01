"""Practice code run endpoints backed strictly by the isolated runner adapter."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from backend.extensions import get_db
from backend.security import require_auth
from backend.services.execution_service import create_practice_run, get_run, is_worker_online
from backend.services.runner_adapter import (
    RunnerUnavailableError,
    build_runner_from_config,
    resolve_runner_provider,
)

runs_bp = Blueprint("runs", __name__)


@runs_bp.get("/languages")
def languages_route():
    custom_runner = current_app.extensions.get("runner_adapter")
    runner = custom_runner or build_runner_from_config(current_app.config)
    provider = resolve_runner_provider(current_app.config)
    stale_s = int(current_app.config.get("WORKER_HEARTBEAT_STALE_SECONDS", 45))
    worker_online = is_worker_online(get_db(), stale_seconds=stale_s)
    inline_fallback = bool(
        not current_app.config.get("TESTING")
        and current_app.config.get("ALLOW_INLINE_RUNNER_FALLBACK", True)
    )
    try:
        if not runner.is_configured:
            return (
                jsonify(
                    {
                        "configured": False,
                        "provider": provider,
                        "worker_online": worker_online,
                        "inline_fallback_enabled": inline_fallback,
                        "languages": {},
                        "message": "Isolated runner API is not configured (set ONLINECOMPILER_API_KEY or RUNNER_URL).",
                    }
                ),
                200,
            )
        try:
            langs = runner.discover_languages()
            return (
                jsonify(
                    {
                        "configured": True,
                        "provider": provider,
                        "worker_online": worker_online,
                        "inline_fallback_enabled": inline_fallback,
                        "languages": langs,
                    }
                ),
                200,
            )
        except RunnerUnavailableError as exc:
            return (
                jsonify(
                    {
                        "configured": True,
                        "provider": provider,
                        "worker_online": worker_online,
                        "inline_fallback_enabled": inline_fallback,
                        "languages": {},
                        "error": str(exc),
                    }
                ),
                503,
            )
    finally:
        if custom_runner is None and hasattr(runner, "close"):
            runner.close()


@runs_bp.post("")
@require_auth
def create_route():
    payload = request.get_json(silent=True) or {}
    body, status = create_practice_run(g.current_user, payload)
    return jsonify(body), status


@runs_bp.get("/<run_id>")
@require_auth
def get_route(run_id: str):
    body, status = get_run(g.current_user, run_id)
    return jsonify(body), status
