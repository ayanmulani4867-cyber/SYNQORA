"""Test room, join-code, lock/rotate, roster, start/cancel, and live monitor endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.security import require_auth, require_roles
from backend.services.exam_service import cancel_test, get_exam_status, get_host_live_monitor, start_test
from backend.services.test_service import (
    approve_rejoin_member,
    create_test,
    get_test_detail,
    get_test_roster,
    join_test_by_code,
    list_tests_for_user,
    publish_test_room,
    remove_test_member,
    rotate_test_code,
    set_test_lock,
)

tests_bp = Blueprint("tests", __name__)


@tests_bp.get("")
@require_auth
def list_route():
    scope = request.args.get("scope", "mine")
    return jsonify(list_tests_for_user(g.current_user, scope=scope)), 200


@tests_bp.post("")
@require_roles("faculty", "admin", approved_faculty=True)
def create_route():
    payload = request.get_json(silent=True) or {}
    body, status = create_test(g.current_user, payload)
    return jsonify(body), status


@tests_bp.post("/join")
@require_auth
def join_route():
    payload = request.get_json(silent=True) or {}
    body, status = join_test_by_code(g.current_user, payload)
    return jsonify(body), status


@tests_bp.get("/<test_id>")
@require_auth
def detail_route(test_id: str):
    body, status = get_test_detail(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/publish")
@require_roles("faculty", "admin", approved_faculty=True)
def publish_route(test_id: str):
    body, status = publish_test_room(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/rotate-code")
@require_roles("faculty", "admin", approved_faculty=True)
def rotate_route(test_id: str):
    body, status = rotate_test_code(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/lock")
@require_roles("faculty", "admin", approved_faculty=True)
def lock_route(test_id: str):
    body, status = set_test_lock(g.current_user, test_id, locked=True)
    return jsonify(body), status


@tests_bp.post("/<test_id>/unlock")
@require_roles("faculty", "admin", approved_faculty=True)
def unlock_route(test_id: str):
    body, status = set_test_lock(g.current_user, test_id, locked=False)
    return jsonify(body), status


@tests_bp.get("/<test_id>/roster")
@require_roles("faculty", "admin", approved_faculty=True)
def roster_route(test_id: str):
    body, status = get_test_roster(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/members/<user_id>/remove")
@require_roles("faculty", "admin", approved_faculty=True)
def remove_member_route(test_id: str, user_id: str):
    body, status = remove_test_member(g.current_user, test_id, user_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/members/<user_id>/approve")
@require_roles("faculty", "admin", approved_faculty=True)
def approve_member_route(test_id: str, user_id: str):
    body, status = approve_rejoin_member(g.current_user, test_id, user_id)
    return jsonify(body), status


@tests_bp.post("/<test_id>/start")
@require_roles("faculty", "admin", approved_faculty=True)
def start_route(test_id: str):
    body, status = start_test(g.current_user, test_id, scheduled=False)
    return jsonify(body), status


@tests_bp.post("/<test_id>/cancel")
@require_roles("faculty", "admin", approved_faculty=True)
def cancel_route(test_id: str):
    body, status = cancel_test(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.get("/<test_id>/status")
@require_auth
def status_route(test_id: str):
    body, status = get_exam_status(g.current_user, test_id)
    return jsonify(body), status


@tests_bp.get("/<test_id>/monitor")
@require_roles("faculty", "admin", approved_faculty=True)
def monitor_route(test_id: str):
    body, status = get_host_live_monitor(g.current_user, test_id)
    return jsonify(body), status
