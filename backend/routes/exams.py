"""Timed exam session, autosave, heartbeat, strict-mode event, and finish endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.extensions import get_db
from backend.security import parse_object_id, require_auth
from backend.services.exam_service import (
    accept_rules,
    finalize_attempt,
    record_heartbeat,
    record_strict_event,
    run_exam_code,
    save_exam_answer,
    start_or_resume_attempt,
    submit_exam_question,
)

exams_bp = Blueprint("exams", __name__)


@exams_bp.post("/<test_id>/accept-rules")
@require_auth
def accept_rules_route(test_id: str):
    body, status = accept_rules(g.current_user, test_id)
    return jsonify(body), status


@exams_bp.post("/<test_id>/attempt")
@require_auth
def attempt_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = start_or_resume_attempt(
        g.current_user,
        g.current_session,
        test_id,
        fullscreen_supported=bool(payload.get("fullscreen_supported", True)),
    )
    return jsonify(body), status


@exams_bp.put("/<test_id>/answers")
@require_auth
def save_answer_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = save_exam_answer(g.current_user, g.current_session, test_id, payload)
    return jsonify(body), status


@exams_bp.post("/<test_id>/run")
@require_auth
def run_code_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = run_exam_code(g.current_user, g.current_session, test_id, payload)
    return jsonify(body), status


@exams_bp.post("/<test_id>/submit")
@require_auth
def submit_question_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = submit_exam_question(g.current_user, g.current_session, test_id, payload)
    return jsonify(body), status


@exams_bp.post("/<test_id>/heartbeat")
@require_auth
def heartbeat_route(test_id: str):
    body, status = record_heartbeat(g.current_user, g.current_session, test_id)
    return jsonify(body), status


@exams_bp.post("/<test_id>/events")
@require_auth
def events_route(test_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = record_strict_event(g.current_user, test_id, payload)
    return jsonify(body), status


@exams_bp.post("/<test_id>/finish")
@require_auth
def finish_route(test_id: str):
    oid = parse_object_id(test_id)
    if oid is None:
        return jsonify({"error": "Test not found."}), 404
    db = get_db()
    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": g.current_user["_id"], "is_current": True})
    if not attempt:
        return jsonify({"error": "No attempt found."}), 404
    result = finalize_attempt(db, attempt["_id"], reason="manual_finish", actor_id=g.current_user["_id"])
    return jsonify(result), 200


@exams_bp.get("/<test_id>/receipt")
@require_auth
def receipt_route(test_id: str):
    oid = parse_object_id(test_id)
    if oid is None:
        return jsonify({"error": "Test not found."}), 404
    db = get_db()
    attempt = db.test_attempts.find_one({"test_id": oid, "user_id": g.current_user["_id"], "is_current": True})
    if not attempt or not attempt.get("receipt"):
        return jsonify({"error": "Receipt not available yet."}), 404
    return jsonify({"receipt": attempt["receipt"], "state": attempt["state"]}), 200
