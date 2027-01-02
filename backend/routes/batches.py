"""Reusable student batch endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.security import require_auth, require_roles
from backend.services.batch_service import (
    add_batch_member,
    create_batch,
    get_batch_detail,
    join_batch_by_code,
    list_batches,
    remove_batch_member,
    restore_batch_member,
    rotate_batch_code,
)

batches_bp = Blueprint("batches", __name__)


@batches_bp.get("")
@require_auth
def list_route():
    return jsonify(list_batches(g.current_user)), 200


@batches_bp.post("")
@require_roles("faculty", "admin", approved_faculty=True)
def create_route():
    payload = request.get_json(silent=True) or {}
    body, status = create_batch(g.current_user, payload)
    return jsonify(body), status


@batches_bp.post("/join")
@require_auth
def join_route():
    payload = request.get_json(silent=True) or {}
    body, status = join_batch_by_code(g.current_user, payload.get("code") or payload.get("invite_code") or "")
    return jsonify(body), status


@batches_bp.get("/<batch_id>")
@require_auth
def detail_route(batch_id: str):
    body, status = get_batch_detail(g.current_user, batch_id)
    return jsonify(body), status


@batches_bp.post("/<batch_id>/rotate-code")
@require_roles("faculty", "admin", approved_faculty=True)
def rotate_route(batch_id: str):
    body, status = rotate_batch_code(g.current_user, batch_id)
    return jsonify(body), status


@batches_bp.post("/<batch_id>/members")
@require_roles("faculty", "admin", approved_faculty=True)
def add_member_route(batch_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = add_batch_member(g.current_user, batch_id, payload)
    return jsonify(body), status


@batches_bp.post("/<batch_id>/members/<member_user_id>/restore")
@require_roles("faculty", "admin", approved_faculty=True)
def restore_member_route(batch_id: str, member_user_id: str):
    body, status = restore_batch_member(g.current_user, batch_id, member_user_id)
    return jsonify(body), status


@batches_bp.delete("/<batch_id>/members/<member_user_id>")
@require_roles("faculty", "admin", approved_faculty=True)
def remove_member_route(batch_id: str, member_user_id: str):
    body, status = remove_batch_member(g.current_user, batch_id, member_user_id)
    return jsonify(body), status
