"""MongoDB (PyMongo) and Redis (redis-py) connection management."""

from __future__ import annotations

from typing import Any

import redis
from flask import current_app
from pymongo import MongoClient
from pymongo.database import Database


def create_mongo_client(mongo_uri: str, timeout_ms: int = 1500) -> MongoClient:
    return MongoClient(
        mongo_uri,
        serverSelectionTimeoutMS=timeout_ms,
        connectTimeoutMS=timeout_ms,
        socketTimeoutMS=max(timeout_ms, 5000),
        tz_aware=True,
    )


def create_redis_client(redis_url: str, timeout_ms: int = 1500) -> redis.Redis:
    timeout_s = max(0.2, timeout_ms / 1000.0)
    return redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=timeout_s,
        socket_timeout=timeout_s,
    )


def get_db() -> Database:
    return current_app.extensions["mongo_db"]


def get_redis() -> redis.Redis:
    return current_app.extensions["redis_client"]


def redis_key(*parts: str) -> str:
    """Build a namespaced Redis key so test and dev data never collide."""
    ns = current_app.config.get("REDIS_NAMESPACE", "codezero")
    clean = [str(p).strip(":") for p in parts if str(p).strip(":")]
    return ":".join([ns, *clean])


def check_dependencies(app_extensions: dict[str, Any], timeout_ms: int = 1500) -> dict[str, Any]:
    """Ping MongoDB and Redis without exposing URIs or credentials."""
    checks: dict[str, str] = {"mongo": "down", "redis": "down"}

    try:
        mongo_client: MongoClient = app_extensions["mongo_client"]
        mongo_client.admin.command("ping", maxTimeMS=timeout_ms)
        checks["mongo"] = "ok"
    except Exception:
        checks["mongo"] = "down"

    try:
        redis_client: redis.Redis = app_extensions["redis_client"]
        if redis_client.ping():
            checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "down"

    all_ok = all(status == "ok" for status in checks.values())
    return {"ready": all_ok, "dependencies": checks}
