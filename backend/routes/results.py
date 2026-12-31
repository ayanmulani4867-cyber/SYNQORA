"""Test results, exports (CSV/XLSX/PDF), drill-down, replacement, and public leaderboard."""

from __future__ import annotations

from flask import Blueprint, Response, g, jsonify, request

from backend.security import require_auth, require_roles
from backend.services.dashboard_service import get_public_leaderboard
from backend.services.exam_service import grant_replacement_attempt
from backend.services.scoring_service import (
    build_export_bytes,
    get_attempt_source_drilldown,
    get_test_results,
    publish_result_version,
)

results_bp = Blueprint("results", __name__)


@results_bp.get("/leaderboard")
def leaderboard_route():
    try:
        limit = min(100, max(1, int(request.args.get("limit", 50))))
    except (TypeError, ValueError):
        limit = 50
    return jsonify({"items": get_public_leaderboard(limit=limit)}), 200


@results_bp.get("/tests/<test_id>/results")
@require_auth
def get_results_route(test_id: str):
    body, status = get_test_results(g.current_user, test_id)
    return jsonify(body), status


@results_bp.post("/tests/<test_id>/results")
@require_roles("faculty", "admin", approved_faculty=True)
def publish_results_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = publish_result_version(
        g.current_user,
        test_id,
        release_to_students=bool(payload.get("release_to_students", True)),
    )
    return jsonify(body), status


@results_bp.get("/tests/<test_id>/results/export")
@require_roles("faculty", "admin", approved_faculty=True)
def export_results_route(test_id: str):
    fmt = request.args.get("format", "csv")
    data, mime, filename, status = build_export_bytes(g.current_user, test_id, fmt)
    if status != 200 or data is None:
        return jsonify({"error": filename or "Export failed."}), status
    return Response(
        data,
        status=200,
        headers={
            "Content-Type": mime,
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@results_bp.get("/tests/<test_id>/attempts/<attempt_id>/source")
@require_roles("faculty", "admin", approved_faculty=True)
def source_drilldown_route(test_id: str, attempt_id: str):
    body, status = get_attempt_source_drilldown(g.current_user, test_id, attempt_id)
    return jsonify(body), status


@results_bp.post("/tests/<test_id>/attempts/<attempt_id>/grant-replacement")
@require_roles("faculty", "admin", approved_faculty=True)
def replacement_route(test_id: str, attempt_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = grant_replacement_attempt(g.current_user, test_id, attempt_id, payload.get("reason", ""))
    return jsonify(body), status
