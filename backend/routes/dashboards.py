"""Role-specific live dashboard and public contests endpoints."""

from __future__ import annotations

from flask import Blueprint, g, jsonify

from backend.security import require_auth, require_roles
from backend.services.dashboard_service import (
    get_faculty_dashboard,
    get_student_dashboard,
    list_public_contests,
)

dashboards_bp = Blueprint("dashboards", __name__)


@dashboards_bp.get("/dashboard/student")
@require_auth
def student_dashboard():
    return jsonify(get_student_dashboard(g.current_user)), 200


@dashboards_bp.get("/dashboard/faculty")
@require_roles("faculty", "admin")
def faculty_dashboard():
    return jsonify(get_faculty_dashboard(g.current_user)), 200


@dashboards_bp.get("/contests")
def contests():
    return jsonify({"items": list_public_contests()}), 200
