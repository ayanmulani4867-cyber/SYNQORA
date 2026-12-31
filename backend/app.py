"""CodeZero Flask application factory."""

from __future__ import annotations

from typing import Any

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

from backend.config import load_config
from backend.extensions import create_mongo_client, create_redis_client
from backend.routes.health import health_bp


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

    # Register blueprints
    app.register_blueprint(health_bp, url_prefix="/api")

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
