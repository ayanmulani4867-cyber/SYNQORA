"""SYNQORA Flask application factory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flask import Flask, jsonify, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.cli import register_cli
from backend.config import load_config
from backend.db_indexes import ensure_indexes
from backend.extensions import create_mongo_client, create_redis_client
from backend.routes.admin import admin_bp
from backend.routes.auth import auth_bp
from backend.routes.batches import batches_bp
from backend.routes.dashboards import dashboards_bp
from backend.routes.drafts import drafts_bp
from backend.routes.exams import exams_bp
from backend.routes.health import health_bp
from backend.routes.problems import problems_bp
from backend.routes.results import results_bp
from backend.routes.runs import runs_bp
from backend.routes.submissions import submissions_bp
from backend.routes.tests import tests_bp
from backend.security import load_authenticated_context, require_csrf_for_authenticated_write


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    cfg = load_config(test_config)
    app.config.update(cfg)

    if app.config.get("TRUST_PROXY") and not app.config.get("TESTING"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    timeout_ms = int(app.config["HEALTHCHECK_TIMEOUT_MS"])
    mongo_client = create_mongo_client(app.config["MONGO_URI"], timeout_ms=timeout_ms)
    redis_client = create_redis_client(app.config["REDIS_URL"], timeout_ms=timeout_ms)

    app.extensions["mongo_client"] = mongo_client
    app.extensions["mongo_db"] = mongo_client[app.config["MONGO_DB"]]
    app.extensions["redis_client"] = redis_client

    # Best-effort index initialization & env-driven bootstrap admin (skipped silently if DB temporarily unreachable).
    try:
        ensure_indexes(app.extensions["mongo_db"])
        from backend.services.auth_service import ensure_bootstrap_admin
        boot = ensure_bootstrap_admin(app.extensions["mongo_db"], app.config)
        if boot.get("created"):
            app.logger.info("Initial bootstrap administrator account created (password change required on first login).")
    except Exception:
        app.logger.warning("MongoDB unreachable during startup; indexes/bootstrap deferred.")

    # Idempotently publish the 5 easy Basic Programming problems on live startups (skipped in TESTING).
    # Deduplicates by slug, case-insensitive title, and client_form_id; never modifies existing problems.
    import os
    auto_seed = str(os.environ.get("AUTO_SEED_BEGINNER_PROBLEMS", "true")).strip().lower() not in {"0", "false", "no", "off"}
    if auto_seed and not app.config.get("TESTING"):
        try:
            with app.app_context():
                from backend.services.problem_service import (
                    ensure_beginner_function_specs,
                    repair_malformed_sample_addition_problem,
                    seed_beginner_problems,
                )
                seeded = seed_beginner_problems()
                created_count = sum(1 for item in seeded if item.get("created"))
                if created_count:
                    app.logger.info("Auto-seeded %d easy Basic Programming problem(s).", created_count)
                rep = repair_malformed_sample_addition_problem()
                if rep.get("repaired"):
                    app.logger.info(
                        "Repaired malformed sample/hidden cases on 'Addition of Two Numbers' (v%s).",
                        rep.get("version"),
                    )
                upgraded = ensure_beginner_function_specs()
                if upgraded:
                    app.logger.info("Attached function_spec metadata to %d problem(s).", upgraded)
        except Exception as exc:
            app.logger.warning("Beginner problem auto-seed skipped on startup: %s", exc)

    _PW_CHANGE_ALLOWLIST = {
        "/api/auth/me",
        "/api/auth/csrf",
        "/api/auth/logout",
        "/api/auth/login",
        "/api/auth/change-password",
    }

    import gzip
    import time
    from flask import g, request as req

    # Auth & CSRF middleware
    @app.before_request
    def _auth_and_csrf():
        # Skip DB lookup for non-API static assets and liveness/readiness checks.
        path = req.path
        if not path.startswith("/api/"):
            return None
        g._req_start = time.perf_counter()
        if path in {"/api/health", "/api/ready"}:
            return None
        load_authenticated_context()
        csrf_err = require_csrf_for_authenticated_write()
        if csrf_err is not None:
            body, status = csrf_err
            return jsonify(body), status
        # Enforce mandatory initial password change server-side across all protected APIs.
        if (
            g.current_user is not None
            and g.current_user.get("must_change_password")
            and path not in _PW_CHANGE_ALLOWLIST
        ):
            return (
                jsonify(
                    {
                        "error": "Password change required before accessing SYNQORA.",
                        "code": "password_change_required",
                    }
                ),
                403,
            )
        return None

    # Register blueprints
    app.register_blueprint(health_bp, url_prefix="/api")
    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(problems_bp, url_prefix="/api/problems")
    app.register_blueprint(drafts_bp, url_prefix="/api/drafts")
    app.register_blueprint(runs_bp, url_prefix="/api/runs")
    app.register_blueprint(submissions_bp, url_prefix="/api/submissions")
    app.register_blueprint(batches_bp, url_prefix="/api/batches")
    app.register_blueprint(tests_bp, url_prefix="/api/tests")
    app.register_blueprint(exams_bp, url_prefix="/api/exams")
    app.register_blueprint(results_bp, url_prefix="/api")
    app.register_blueprint(dashboards_bp, url_prefix="/api")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")

    register_cli(app)

    if app.config.get("SERVE_FRONTEND"):
        dist_dir = Path(app.config["FRONTEND_DIST_DIR"]).resolve()
        if dist_dir.is_dir():

            @app.route("/", defaults={"asset_path": ""})
            @app.route("/<path:asset_path>")
            def _serve_spa(asset_path: str):
                if asset_path == "api" or asset_path.startswith("api/"):
                    return jsonify({"error": "Not Found", "message": "API endpoint not found."}), 404
                if asset_path:
                    candidate = (dist_dir / asset_path).resolve()
                    try:
                        candidate.relative_to(dist_dir)
                        if candidate.is_file():
                            resp = send_from_directory(dist_dir, asset_path)
                            if asset_path.startswith("assets/"):
                                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                            return resp
                    except ValueError:
                        pass
                resp = send_from_directory(dist_dir, "index.html")
                resp.headers["Cache-Control"] = "no-cache"
                return resp

    if app.config.get("APP_ENV") == "production" and not app.config.get("TESTING"):
        if not app.config.get("BREVO_API_KEY") and not app.config.get("SMTP_HOST"):
            app.logger.warning("No email provider set (BREVO_API_KEY / SMTP_HOST); OTP emails will return HTTP 503.")
        if not app.config.get("ONLINECOMPILER_API_KEY") and not app.config.get("RUNNER_URL"):
            app.logger.warning("No runner configured (ONLINECOMPILER_API_KEY / RUNNER_URL); execution will return HTTP 503.")
        elif app.config.get("RUNNER_PROVIDER") == "onlinecompiler" and not app.config.get("ONLINECOMPILER_API_KEY"):
            app.logger.warning("RUNNER_PROVIDER=onlinecompiler is set but ONLINECOMPILER_API_KEY is empty; execution will return HTTP 503.")
        if app.config.get("COOKIE_SECURE") and str(app.config.get("PUBLIC_ORIGIN", "")).startswith("http://"):
            app.logger.warning("COOKIE_SECURE is true while PUBLIC_ORIGIN uses http://; session cookies require HTTPS.")

    app.json.sort_keys = False
    _COMPRESSIBLE_TYPES = (
        "text/",
        "application/json",
        "application/javascript",
        "text/javascript",
        "image/svg+xml",
    )

    _STATIC_GZIP_CACHE: dict[str, bytes] = {}
    _TAB_HEADER = app.config.get("TAB_SESSION_HEADER", "X-Synqora-Session")
    _COOKIE_SECURE = bool(app.config.get("COOKIE_SECURE"))

    @app.after_request
    def _security_headers(response):
        path = req.path
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, private"
            response.headers["Pragma"] = "no-cache"
            vary_existing = response.headers.get("Vary", "")
            vary_parts = {p.strip() for p in vary_existing.split(",") if p.strip()}
            vary_parts.update({"Cookie", _TAB_HEADER})
            response.headers["Vary"] = ", ".join(sorted(vary_parts))
            req_start = getattr(g, "_req_start", None)
            if req_start is not None:
                dur_ms = (time.perf_counter() - req_start) * 1000.0
                response.headers["Server-Timing"] = f"app;dur={dur_ms:.2f}"
        if _COOKIE_SECURE:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        # Safe Gzip compression for static assets & non-auth JSON responses (>= 512 bytes).
        # Skip /api/auth/* so CSRF/session tokens are never compressed alongside reflected input.
        mt = response.mimetype or ""
        if (
            not path.startswith("/api/auth/")
            and response.status_code in {200, 201}
            and "gzip" in (req.headers.get("Accept-Encoding") or "").lower()
            and "Content-Encoding" not in response.headers
            and any(mt.startswith(t) for t in _COMPRESSIBLE_TYPES)
        ):
            is_hashed_asset = path.startswith("/assets/") and len(_STATIC_GZIP_CACHE) < 128
            if is_hashed_asset and path in _STATIC_GZIP_CACHE:
                compressed = _STATIC_GZIP_CACHE[path]
                response.direct_passthrough = False
                response.set_data(compressed)
                response.headers["Content-Encoding"] = "gzip"
                response.headers["Content-Length"] = str(len(compressed))
                vary_existing = response.headers.get("Vary", "")
                vary_parts = {p.strip() for p in vary_existing.split(",") if p.strip()}
                vary_parts.add("Accept-Encoding")
                response.headers["Vary"] = ", ".join(sorted(vary_parts))
                return response
            if response.direct_passthrough:
                response.direct_passthrough = False
            raw = response.get_data()
            if len(raw) >= 512:
                # Level 6 once for cached static assets; fast level 3 for dynamic JSON (~2.5x less CPU).
                compressed = gzip.compress(raw, compresslevel=(6 if is_hashed_asset else 3))
                if len(compressed) < len(raw):
                    if is_hashed_asset:
                        _STATIC_GZIP_CACHE[path] = compressed
                    response.set_data(compressed)
                    response.headers["Content-Encoding"] = "gzip"
                    response.headers["Content-Length"] = str(len(compressed))
                    vary_existing = response.headers.get("Vary", "")
                    vary_parts = {p.strip() for p in vary_existing.split(",") if p.strip()}
                    vary_parts.add("Accept-Encoding")
                    response.headers["Vary"] = ", ".join(sorted(vary_parts))
        return response

    @app.errorhandler(HTTPException)
    def _handle_http_exception(exc: HTTPException):
        return (
            jsonify(
                {
                    "error": exc.name,
                    "message": exc.description,
                }
            ),
            exc.code or 500,
        )

    @app.errorhandler(Exception)
    def _handle_unexpected_exception(_exc: Exception):
        app.logger.exception("Unhandled server error")
        return (
            jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected error occurred.",
                }
            ),
            500,
        )

    return app
