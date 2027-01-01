"""Tiny thread-safe in-process TTL cache for strictly non-PII public/readiness data.

Never store private user data, session records, CSRF tokens, or admin audit logs here.
Automatically bypassed when Flask TESTING mode is enabled so unit tests observe live DB state.
"""

from __future__ import annotations

import threading
import time
from typing import Any

_LOCK = threading.Lock()
_STORE: dict[str, tuple[float, Any]] = {}
_MAX_ENTRIES = 256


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
                # Evict earliest-expiring entry to stay bounded.
                oldest_key = min(_STORE.items(), key=lambda item: item[1][0])[0]
                _STORE.pop(oldest_key, None)
        _STORE[key] = (now + ttl_seconds, value)


def cache_delete(key: str) -> None:
    with _LOCK:
        _STORE.pop(key, None)


def cache_delete_prefix(prefix: str) -> None:
    with _LOCK:
        for k in [k for k in _STORE if k.startswith(prefix)]:
            _STORE.pop(k, None)
