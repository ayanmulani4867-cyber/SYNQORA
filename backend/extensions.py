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
        maxPoolSize=50,
        minPoolSize=1,
        maxIdleTimeMS=45000,
        waitQueueTimeoutMS=5000,
        retryReads=True,
        tz_aware=True,
    )


def create_redis_client(redis_url: str, timeout_ms: int = 1500) -> redis.Redis:
    timeout_s = max(0.2, timeout_ms / 1000.0)
    return redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=timeout_s,
        socket_timeout=timeout_s,
        socket_keepalive=True,
        health_check_interval=30,
        max_connections=32,
    )


def create_worker_redis_client(
    redis_url: str,
    block_ms: int = 1000,
    connect_timeout_ms: int = 5000,
) -> redis.Redis:
    """Create a dedicated Redis client for blocking XREADGROUP loops.

    Ensures socket_timeout always exceeds WORKER_BLOCK_MS so idle blocking reads
    (e.g. 15s on Upstash Free Tier) never crash-loop with TimeoutError.
    """
    connect_s = max(2.0, connect_timeout_ms / 1000.0)
    read_s = max(10.0, (float(block_ms) / 1000.0) + 10.0)
    return redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=connect_s,
        socket_timeout=read_s,
        socket_keepalive=True,
        health_check_interval=30,
    )


def get_db() -> Database:
    return current_app.extensions["mongo_db"]


def get_redis() -> redis.Redis:
    return current_app.extensions["redis_client"]


def redis_key(*parts: str) -> str:
    """Build a namespaced Redis key so test and dev data never collide."""
    ns = current_app.config.get("REDIS_NAMESPACE", "synqora")
    clean = [str(p).strip(":") for p in parts if str(p).strip(":")]
    return ":".join([ns, *clean])


def check_dependencies(app_extensions: dict[str, Any], timeout_ms: int = 1500) -> dict[str, Any]:
    """Ping MongoDB and Redis concurrently without exposing URIs or credentials."""
    from backend.cache_utils import SHARED_IO_POOL

    checks: dict[str, str] = {"mongo": "down", "redis": "down"}

    def _ping_mongo() -> str:
        try:
            mongo_client: MongoClient = app_extensions["mongo_client"]
            mongo_client.admin.command("ping", maxTimeMS=timeout_ms)
            return "ok"
        except Exception:
            return "down"

    def _ping_redis() -> str:
        try:
            redis_client: redis.Redis = app_extensions["redis_client"]
            return "ok" if redis_client.ping() else "down"
        except Exception:
            return "down"

    f_mongo = SHARED_IO_POOL.submit(_ping_mongo)
    f_redis = SHARED_IO_POOL.submit(_ping_redis)
    checks["mongo"] = f_mongo.result()
    checks["redis"] = f_redis.result()

    all_ok = all(status == "ok" for status in checks.values())
    return {"ready": all_ok, "dependencies": checks}
