"""Hidden-test submission endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.security import require_auth
from backend.services.execution_service import create_submission, get_submission, list_user_submissions

submissions_bp = Blueprint("submissions", __name__)


@submissions_bp.get("")
@require_auth
def list_route():
    pid = request.args.get("problem_id")
    verdict = request.args.get("verdict")
    try:
        limit = int(request.args.get("limit", 30))
    except (TypeError, ValueError):
        limit = 30
    return jsonify({"items": list_user_submissions(g.current_user, problem_id=pid, verdict=verdict, limit=limit)}), 200


@submissions_bp.post("")
@require_auth
def create_route():
    payload = request.get_json(silent=True) or {}
    body, status = create_submission(g.current_user, payload)
    return jsonify(body), status


@submissions_bp.get("/<submission_id>")
@require_auth
def get_route(submission_id: str):
    body, status = get_submission(g.current_user, submission_id)
    return jsonify(body), status
