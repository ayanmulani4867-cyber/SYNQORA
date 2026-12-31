"""Phase 01 tests for /api/health and /api/ready."""

from __future__ import annotations

from backend.app import create_app


def test_health_returns_ok(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["service"] == "codezero-api"
    assert "timestamp" in body


def test_ready_reports_mongo_and_redis_status(client):
    res = client.get("/api/ready")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ready"
    assert body["dependencies"] == {"mongo": "ok", "redis": "ok"}
    assert body["runner_configured"] is False
    text = res.get_data(as_text=True)
    assert "mongodb://" not in text
    assert "redis://" not in text


def test_ready_returns_503_when_dependency_fails_without_leaking_credentials():
    broken_app = create_app(
        {
            "TESTING": True,
            "MONGO_URI": "mongodb://secretuser:secretpass@127.0.0.1:27099",
            "REDIS_URL": "redis://:secretredis@127.0.0.1:6399/0",
            "HEALTHCHECK_TIMEOUT_MS": 250,
            "SECRET_KEY": "pytest-broken-secret",
        }
    )
    res = broken_app.test_client().get("/api/ready")
    assert res.status_code == 503
    body = res.get_json()
    assert body["status"] == "not_ready"
    assert body["dependencies"] == {"mongo": "down", "redis": "down"}
    raw = res.get_data(as_text=True)
    assert "secretuser" not in raw
    assert "secretpass" not in raw
    assert "secretredis" not in raw
    assert "27099" not in raw
    assert "6399" not in raw
