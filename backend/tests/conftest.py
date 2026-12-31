"""Pytest configuration using isolated codezero_test DB and Redis namespace."""

from __future__ import annotations

import os
import pytest

from backend.app import create_app


@pytest.fixture()
def app():
    test_db = os.environ.get("TEST_MONGO_DB", "codezero_test")
    test_ns = os.environ.get("TEST_REDIS_NAMESPACE", "codezero_test")
    if test_db in {"codezero", "prod", "production"}:
        raise RuntimeError(f"Refusing to run tests against non-test DB '{test_db}'.")

    application = create_app(
        {
            "TESTING": True,
            "APP_ENV": "test",
            "MONGO_DB": test_db,
            "REDIS_NAMESPACE": test_ns,
            "SECRET_KEY": "pytest-secret-key-not-for-production",
            "COOKIE_SECURE": False,
            "ALLOW_LOCAL_SEED": True,
            "RUNNER_URL": "",
            "RUNNER_TOKEN": "",
        }
    )
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()
