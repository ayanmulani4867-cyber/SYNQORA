"""Authenticated coding workspace draft endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.security import require_auth
from backend.services.draft_service import clear_draft, get_draft, save_draft

drafts_bp = Blueprint("drafts", __name__)


@drafts_bp.get("")
@require_auth
def get_route():
    body, status = get_draft(
        g.current_user,
        request.args.get("context_type", "practice"),
        request.args.get("context_id", "global"),
        request.args.get("problem_id", ""),
        request.args.get("language", ""),
    )
    return jsonify(body), status


@drafts_bp.put("")
@require_auth
def put_route():
    payload = request.get_json(silent=True) or {}
    body, status = save_draft(g.current_user, payload)
    return jsonify(body), status


@drafts_bp.delete("")
@require_auth
def delete_route():
    body, status = clear_draft(
        g.current_user,
        request.args.get("context_type", "practice"),
        request.args.get("context_id", "global"),
        request.args.get("problem_id", ""),
        request.args.get("language", ""),
    )
    return jsonify(body), status
