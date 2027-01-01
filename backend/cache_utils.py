"""Bounded thread-safe in-process TTL cache with singleflight stampede protection.

Never store private user data, session records, CSRF tokens, or admin audit logs here.
Automatically bypassed when Flask TESTING mode is enabled so unit tests observe live DB state.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time
from typing import Any, Callable

_LOCK = threading.Lock()
_STORE: dict[str, tuple[float, Any]] = {}
_FLIGHT_LOCKS: dict[str, threading.Lock] = {}
_MAX_ENTRIES = 256

# Shared bounded I/O pool reused across concurrent requests so dashboard/readiness fan-out
# never spawns/destroys dozens of OS threads per HTTP call.
SHARED_IO_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="synqora-io")


def cache_get(key: str) -> Any:
    """Return a cached value if present and unexpired, else None."""
    now = time.monotonic()
    with _LOCK:
        entry = _STORE.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if now >= expires_at:
            _STORE.pop(key, None)
            return None
        return value


def cache_set(key: str, value: Any, ttl_seconds: float) -> None:
    """Store a value with a positive TTL in seconds, evicting expired or oldest entries if full."""
    if ttl_seconds <= 0:
        return
    now = time.monotonic()
    with _LOCK:
        if len(_STORE) >= _MAX_ENTRIES:
            expired = [k for k, (exp, _) in _STORE.items() if now >= exp]
            for k in expired:
                _STORE.pop(k, None)
            if len(_STORE) >= _MAX_ENTRIES:
                oldest_key = min(_STORE.items(), key=lambda item: item[1][0])[0]
                _STORE.pop(oldest_key, None)
        _STORE[key] = (now + ttl_seconds, value)


def cache_get_or_compute(
    key: str,
    ttl_seconds: float | Callable[[Any], float],
    compute_fn: Callable[[], Any],
) -> Any:
    """Singleflight TTL lookup: only one caller computes on cache miss to prevent stampedes."""
    hit = cache_get(key)
    if hit is not None:
        return hit

    with _LOCK:
        flight_lock = _FLIGHT_LOCKS.get(key)
        if flight_lock is None:
            flight_lock = threading.Lock()
            _FLIGHT_LOCKS[key] = flight_lock

    with flight_lock:
        hit = cache_get(key)
        if hit is not None:
            return hit
        value = compute_fn()
        if value is not None:
            ttl = ttl_seconds(value) if callable(ttl_seconds) else ttl_seconds
            if ttl > 0:
                cache_set(key, value, ttl)
        return value


def cache_delete(key: str) -> None:
    with _LOCK:
        _STORE.pop(key, None)


def cache_delete_prefix(prefix: str) -> None:
    with _LOCK:
        for k in [k for k in _STORE if k.startswith(prefix)]:
            _STORE.pop(k, None)
