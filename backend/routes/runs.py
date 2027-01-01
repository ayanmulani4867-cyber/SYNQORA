"""Practice code run endpoints backed strictly by the isolated runner adapter."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from backend.security import require_auth
from backend.services.execution_service import create_practice_run, get_run
from backend.services.runner_adapter import RunnerUnavailableError, build_runner_from_config

runs_bp = Blueprint("runs", __name__)


@runs_bp.get("/languages")
def languages_route():
    runner = current_app.extensions.get("runner_adapter") or build_runner_from_config(current_app.config)
    if not runner.is_configured:
        return (
            jsonify(
                {
                    "configured": False,
                    "languages": {},
                    "message": "Isolated runner API is not configured (set ONLINECOMPILER_API_KEY or RUNNER_URL).",
                }
            ),
            200,
        )
    try:
        langs = runner.discover_languages()
        return jsonify({"configured": True, "languages": langs}), 200
    except RunnerUnavailableError as exc:
        return jsonify({"configured": True, "languages": {}, "error": str(exc)}), 503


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
