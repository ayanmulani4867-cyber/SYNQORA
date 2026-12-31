"""Authentication, OTP verification, session management, and profile endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, make_response, request

from backend.security import (
    check_rate_limit,
    clear_session_cookies,
    create_session,
    generate_opaque_token,
    get_client_ip,
    public_user,
    require_auth,
    revoke_session_by_token,
    set_session_cookies,
)
from backend.services.auth_service import (
    authenticate_user,
    register_applicant,
    request_password_reset,
    resend_registration_otp,
    reset_password,
    update_profile,
    verify_registration,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/csrf")
def get_csrf():
    if g.current_session is not None:
        return jsonify({"csrf_token": g.current_session["csrf_token"]}), 200
    token = request.cookies.get(current_app.config["CSRF_COOKIE_NAME"]) or generate_opaque_token()
    resp = make_response(jsonify({"csrf_token": token}), 200)
    resp.set_cookie(
        current_app.config["CSRF_COOKIE_NAME"],
        token,
        httponly=False,
        samesite="Lax",
        secure=bool(current_app.config.get("COOKIE_SECURE", False)) or request.is_secure,
        path="/",
    )
    return resp


@auth_bp.post("/register")
def register():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"reg_ip:{ip}", limit=20, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many requests. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    body, status = register_applicant(payload)
    return jsonify(body), status


@auth_bp.post("/verify")
def verify():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"ver_ip:{ip}", limit=30, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many requests. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    body, status = verify_registration(payload.get("email", ""), payload.get("code", ""))
    return jsonify(body), status


@auth_bp.post("/resend")
def resend():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"res_ip:{ip}", limit=20, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many requests. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    body, status = resend_registration_otp(payload.get("email", ""))
    return jsonify(body), status


@auth_bp.post("/login")
def login():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"login_ip:{ip}", limit=30, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many login attempts. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    identifier = payload.get("identifier") or payload.get("email") or payload.get("username") or ""
    password = payload.get("password") or ""

    user, err, status = authenticate_user(identifier, password)
    if err or user is None:
        return jsonify({"error": err or "Invalid credentials."}), status

    sess = create_session(user)
    resp = make_response(
        jsonify(
            {
                "user": public_user(user),
                "csrf_token": sess["csrf_token"],
            }
        ),
        200,
    )
    return set_session_cookies(resp, sess["raw_token"], sess["csrf_token"], sess["ttl"])


@auth_bp.post("/logout")
def logout():
    raw_token = request.cookies.get(current_app.config["SESSION_COOKIE_NAME"])
    revoke_session_by_token(raw_token)
    resp = make_response(jsonify({"logged_out": True}), 200)
    return clear_session_cookies(resp)


@auth_bp.get("/me")
def me():
    if g.current_user is None or g.current_session is None:
        return jsonify({"authenticated": False, "user": None}), 200
    return (
        jsonify(
            {
                "authenticated": True,
                "user": public_user(g.current_user),
                "csrf_token": g.current_session["csrf_token"],
            }
        ),
        200,
    )


@auth_bp.post("/forgot-password")
def forgot_password():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"fp_ip:{ip}", limit=15, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many requests. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    body, status = request_password_reset(payload.get("email", ""))
    return jsonify(body), status


@auth_bp.post("/reset-password")
def do_reset_password():
    ip = get_client_ip()
    ok, retry = check_rate_limit(f"rp_ip:{ip}", limit=20, window_seconds=300)
    if not ok:
        return jsonify({"error": f"Too many requests. Retry in {retry}s."}), 429
    payload = request.get_json(silent=True) or {}
    body, status = reset_password(
        payload.get("email", ""),
        payload.get("code", ""),
        payload.get("new_password", ""),
    )
    resp = make_response(jsonify(body), status)
    if status == 200:
        clear_session_cookies(resp)
    return resp


@auth_bp.patch("/profile")
@require_auth
def patch_profile():
    payload = request.get_json(silent=True) or {}
    body, status = update_profile(g.current_user, payload)
    return jsonify(body), status
