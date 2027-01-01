"""Admin governance: faculty approvals, accounts, suspensions, contests, audit logs, worker health."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from backend.extensions import get_db
from backend.security import iso_utc, require_roles
from backend.services.audit_service import serialize_audit
from backend.services.auth_service import (
    decide_faculty_request,
    list_faculty_requests,
    set_user_suspension,
)
from backend.services.dashboard_service import (
    create_public_contest,
    delete_public_contest,
    get_admin_overview,
    list_all_users,
)

admin_bp = Blueprint("admin", __name__)


@admin_bp.get("/overview")
@require_roles("admin")
def overview():
    return jsonify(get_admin_overview()), 200


@admin_bp.get("/faculty-requests")
@require_roles("admin")
def faculty_requests():
    status = request.args.get("status", "pending")
    return jsonify({"items": list_faculty_requests(status_filter=status)}), 200


@admin_bp.post("/faculty-requests/<user_id>/approve")
@require_roles("admin")
def approve_faculty(user_id: str):
    body, status = decide_faculty_request(g.current_user, user_id, approve=True)
    return jsonify(body), status


@admin_bp.post("/faculty-requests/<user_id>/reject")
@require_roles("admin")
def reject_faculty(user_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = decide_faculty_request(
        g.current_user, user_id, approve=False, reason=payload.get("reason", "")
    )
    return jsonify(body), status


@admin_bp.get("/users")
@require_roles("admin")
def users():
    q = request.args.get("q", "")
    role = request.args.get("role", "")
    try:
        page = int(request.args.get("page", 1))
        limit = int(request.args.get("limit", 25))
    except (TypeError, ValueError):
        page, limit = 1, 25
    return jsonify(list_all_users(search=q, role=role, page=page, limit=limit)), 200


@admin_bp.post("/users/<user_id>/suspend")
@require_roles("admin")
def suspend_user(user_id: str):
    payload = request.get_json(silent=True) or {}
    body, status = set_user_suspension(
        g.current_user, user_id, suspend=True, reason=payload.get("reason", "")
    )
    return jsonify(body), status


@admin_bp.post("/users/<user_id>/reinstate")
@require_roles("admin")
def reinstate_user(user_id: str):
    body, status = set_user_suspension(g.current_user, user_id, suspend=False)
    return jsonify(body), status


@admin_bp.get("/audit-logs")
@require_roles("admin")
def audit_logs():
    db = get_db()
    action_filter = str(request.args.get("q") or "").strip()
    query = {}
    if action_filter:
        import re
        pat = {"$regex": re.escape(action_filter), "$options": "i"}
        query["$or"] = [{"action": pat}, {"target_type": pat}, {"actor_role": pat}]
    try:
        limit = min(200, max(1, int(request.args.get("limit", 50))))
    except (TypeError, ValueError):
        limit = 50
    docs = db.audit_logs.find(query).sort("created_at", -1).limit(limit)
    return jsonify({"items": [serialize_audit(d) for d in docs]}), 200


@admin_bp.get("/worker-health")
@require_roles("admin")
def worker_health():
    db = get_db()
    workers = [
        {
            "worker_name": w["worker_name"],
            "status": w.get("status", "unknown"),
            "last_seen_at": iso_utc(w.get("last_seen_at")),
            "processed_jobs": int(w.get("processed_jobs", 0)),
        }
        for w in db.worker_heartbeats.find({}).sort("last_seen_at", -1)
    ]
    return jsonify(
        {
            "workers": workers,
            "queued_jobs": db.grading_jobs.count_documents({"status": "queued"}),
            "processing_jobs": db.grading_jobs.count_documents({"status": "processing"}),
            "failed_jobs": db.grading_jobs.count_documents({"status": "failed"}),
        }
    ), 200


@admin_bp.post("/contests")
@require_roles("admin")
def create_contest():
    payload = request.get_json(silent=True) or {}
    body, status = create_public_contest(g.current_user, payload)
    return jsonify(body), status


@admin_bp.delete("/contests/<contest_id>")
@require_roles("admin")
def delete_contest(contest_id: str):
    body, status = delete_public_contest(g.current_user, contest_id)
    return jsonify(body), status
