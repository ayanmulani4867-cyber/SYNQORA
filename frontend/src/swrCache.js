/* Strictly user-scoped in-memory Stale-While-Revalidate (SWR) cache for instant navigation.
 *
 * Isolation guarantee:
 * - Every entry is keyed by (userId, sessionMode, path).
 * - AuthContext clears the entire cache and bumps cacheGen whenever the authenticated
 *   identity changes (login, logout, password change, 401 expiry, or user/mode change).
 * - In-flight requests started under an older cacheGen never write back after a clear.
 */

const _CACHE = new Map();
const _IN_FLIGHT = new Map();
const _MAX_ENTRIES = 80;
let _cacheGen = 0;

export function makeSwrScope(user, sessionMode = "cookie") {
  return `${user?.id || "anon"}::${sessionMode || "cookie"}`;
}

function _fullKey(scope, path) {
  return `${scope}::${path}`;
}

export function clearSwrCache() {
  _cacheGen += 1;
  _CACHE.clear();
  _IN_FLIGHT.clear();
}

export function invalidateSwrPath(scope, pathPrefix) {
  const target = `${scope}::${pathPrefix}`;
  for (const key of _CACHE.keys()) {
    if (key.startsWith(target)) {
      _CACHE.delete(key);
    }
  }
}

export function getSwrEntry(scope, path, maxAgeMs = 60000) {
  const key = _fullKey(scope, path);
  const entry = _CACHE.get(key);
  if (!entry) return null;
  const ageMs = Date.now() - entry.ts;
  if (ageMs > maxAgeMs) {
    _CACHE.delete(key);
    return null;
  }
  return { data: entry.data, ageMs };
}

export function getSwrData(scope, path, maxAgeMs = 60000) {
  return getSwrEntry(scope, path, maxAgeMs)?.data ?? null;
}

export function setSwrData(scope, path, data) {
  const key = _fullKey(scope, path);
  if (_CACHE.has(key)) {
    _CACHE.delete(key);
  } else if (_CACHE.size >= _MAX_ENTRIES) {
    const oldestKey = _CACHE.keys().next().value;
    if (oldestKey !== undefined) _CACHE.delete(oldestKey);
  }
  _CACHE.set(key, { data, ts: Date.now() });
}

export function getSwrGen() {
  return _cacheGen;
}

export function prefetchSwr(scope, path, fetcher, { minAgeMs = 5000 } = {}) {
  const existing = getSwrEntry(scope, path, 60000);
  if (existing && existing.ageMs < minAgeMs) return Promise.resolve(existing.data);
  const key = _fullKey(scope, path);
  const pending = _IN_FLIGHT.get(key);
  if (pending) return pending;
  const gen = _cacheGen;
  const promise = Promise.resolve()
    .then(fetcher)
    .then((data) => {
      if (gen === _cacheGen && data !== undefined) {
        setSwrData(scope, path, data);
      }
      return data;
    })
    .catch(() => null)
    .finally(() => {
      if (_IN_FLIGHT.get(key) === promise) {
        _IN_FLIGHT.delete(key);
      }
    });
  _IN_FLIGHT.set(key, promise);
  return promise;
}
