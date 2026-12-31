"""CodeZero Flask application factory."""

from __future__ import annotations

from typing import Any

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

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

    timeout_ms = int(app.config["HEALTHCHECK_TIMEOUT_MS"])
    mongo_client = create_mongo_client(app.config["MONGO_URI"], timeout_ms=timeout_ms)
    redis_client = create_redis_client(app.config["REDIS_URL"], timeout_ms=timeout_ms)

    app.extensions["mongo_client"] = mongo_client
    app.extensions["mongo_db"] = mongo_client[app.config["MONGO_DB"]]
    app.extensions["redis_client"] = redis_client

    # Best-effort index initialization at startup (skipped silently if DB temporarily unreachable).
    try:
        ensure_indexes(app.extensions["mongo_db"])
    except Exception:
        app.logger.warning("MongoDB unreachable during startup; indexes will be created on first init.")

    # Auth & CSRF middleware
    @app.before_request
    def _auth_and_csrf():
        # Skip DB lookup for pure liveness endpoint so /api/health never depends on MongoDB.
        from flask import request as req
        if req.path == "/api/health" or req.path == "/api/ready":
            return None
        load_authenticated_context()
        csrf_err = require_csrf_for_authenticated_write()
        if csrf_err is not None:
            body, status = csrf_err
            return jsonify(body), status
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

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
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
