"""Problem bank REST endpoints with strict visibility and hidden-case isolation."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.security import require_roles
from backend.services.problem_service import (
    archive_problem,
    create_problem,
    get_problem_detail,
    get_problem_versions,
    list_problems,
    publish_problem,
    update_problem,
)

problems_bp = Blueprint("problems", __name__)


@problems_bp.get("")
def list_route():
    return jsonify(list_problems(g.current_user, request.args)), 200


@problems_bp.get("/<problem_id>")
def detail_route(problem_id: str):
    edit_mode = request.args.get("edit", "").lower() in {"1", "true"}
    body, status = get_problem_detail(g.current_user, problem_id, include_hidden_for_owner=edit_mode)
    return jsonify(body), status


@problems_bp.post("")
@require_roles("faculty", "admin", approved_faculty=True)
def create_route():
    payload = request.get_json(silent=True) or {}
    body, status = create_problem(g.current_user, payload)
    return jsonify(body), status


@problems_bp.put("/<problem_id>")
@require_roles("faculty", "admin", approved_faculty=True)
def update_route(problem_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = update_problem(g.current_user, problem_id, payload)
    return jsonify(body), status


@problems_bp.post("/<problem_id>/publish")
@require_roles("faculty", "admin", approved_faculty=True)
def publish_route(problem_id: str):
    body, status = publish_problem(g.current_user, problem_id)
    return jsonify(body), status


@problems_bp.post("/<problem_id>/archive")
@require_roles("faculty", "admin", approved_faculty=True)
def archive_route(problem_id: str):
    body, status = archive_problem(g.current_user, problem_id)
    return jsonify(body), status


@problems_bp.get("/<problem_id>/versions")
@require_roles("faculty", "admin", approved_faculty=True)
def versions_route(problem_id: str):
    body, status = get_problem_versions(g.current_user, problem_id)
    return jsonify(body), status
