"""Tests for single-container SPA serving, API 404 isolation, and worker NOGROUP recovery."""

from __future__ import annotations

from pathlib import Path

from backend.app import create_app
from backend.config import load_config
from backend.extensions import get_redis
from backend.services.queue_service import stream_key
from backend.worker import run_worker_once


def test_spa_serving_and_api_404_isolation(tmp_path: Path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><html><body>CodeZero SPA</body></html>", encoding="utf-8")
    (assets / "app-abc123.js").write_text("console.log('ok');", encoding="utf-8")

    app = create_app(
        {
            "TESTING": True,
            "SERVE_FRONTEND": True,
            "FRONTEND_DIST_DIR": str(dist),
        }
    )
    client = app.test_client()

    root = client.get("/")
    assert root.status_code == 200
    assert b"CodeZero SPA" in root.data
    assert root.headers.get("Cache-Control") == "no-cache"

    route = client.get("/problems/two-sum")
    assert route.status_code == 200
    assert b"CodeZero SPA" in route.data

    js = client.get("/assets/app-abc123.js")
    assert js.status_code == 200
    assert b"console.log" in js.data
    assert "immutable" in (js.headers.get("Cache-Control") or "")

    missing_api = client.get("/api/definitely-missing")
    assert missing_api.status_code == 404
    assert missing_api.is_json
    assert missing_api.get_json()["error"] == "Not Found"

    traversal = client.get("/../../etc/passwd")
    assert b"root:" not in traversal.data


def test_worker_block_ms_bounds_and_nogroup_recovery(app):
    cfg = load_config({"WORKER_BLOCK_MS": 100})
    assert cfg["WORKER_BLOCK_MS"] == 100
    default_cfg = load_config()
    assert 100 <= default_cfg["WORKER_BLOCK_MS"] <= 30000

    with app.app_context():
        r = get_redis()
        full_stream = stream_key(app.config["REDIS_NAMESPACE"], app.config["WORKER_STREAM_NAME"])
        group = app.config["WORKER_GROUP_NAME"]
        # Destroy consumer group if it exists, then verify ensure_group=False auto-recovers.
        try:
            r.xgroup_destroy(full_stream, group)
        except Exception:
            pass

    app.config["WORKER_BLOCK_MS"] = 100
    processed = {"count": 0}
    count = run_worker_once(app, processed, ensure_group=False)
    assert count == 0
