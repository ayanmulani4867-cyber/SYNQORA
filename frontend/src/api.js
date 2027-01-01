/* Shared API client supporting HttpOnly cookie sessions (default) and
 * opt-in per-tab isolated opaque sessions (window.sessionStorage).
 * Includes auth-epoch protection so stale responses can never overwrite CSRF state.
 */

const TAB_SESSION_KEY = "synqora_tab_session";
const TAB_SESSION_HEADER = "X-Synqora-Session";

let csrfTokenCache = "";
let authEpoch = 0;
let onAuthEvent = null;

export function bumpAuthEpoch() {
  authEpoch += 1;
  return authEpoch;
}

export function getAuthEpoch() {
  return authEpoch;
}

export function setAuthEventHandler(fn) {
  onAuthEvent = typeof fn === "function" ? fn : null;
}

export function getTabSessionToken() {
  try {
    return window.sessionStorage.getItem(TAB_SESSION_KEY) || "";
  } catch {
    return "";
  }
}

export function setTabSessionToken(token) {
  try {
    if (token) {
      window.sessionStorage.setItem(TAB_SESSION_KEY, token);
    } else {
      window.sessionStorage.removeItem(TAB_SESSION_KEY);
    }
  } catch {
    // Ignore storage quota/privacy-mode errors cleanly.
  }
}

export function getSessionMode() {
  return getTabSessionToken() ? "tab_header" : "cookie";
}

export function setCsrfToken(token) {
  csrfTokenCache = token || "";
}

function readCookie(name) {
  const match = document.cookie.match(new RegExp(`(?:^|;\\s*)${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

export function getCsrfToken() {
  // Never leak the shared browser CSRF cookie into an isolated tab-session request.
  if (getTabSessionToken()) {
    return csrfTokenCache;
  }
  return csrfTokenCache || readCookie("cz_csrf");
}

export function safeNextPath(raw) {
  const candidate = String(raw || "").trim();
  if (!candidate || !candidate.startsWith("/") || candidate.startsWith("//") || candidate.startsWith("/\\")) {
    return "/";
  }
  if (candidate === "/login" || candidate === "/register") {
    return "/";
  }
  return candidate;
}

const _AUTH_FORM_PATHS = new Set([
  "/api/auth/login",
  "/api/auth/register",
  "/api/auth/verify",
  "/api/auth/resend",
  "/api/auth/forgot-password",
  "/api/auth/reset-password",
  "/api/auth/change-password",
]);

export async function apiRequest(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = { ...(options.headers || {}) };
  const reqEpoch = options.authEpoch ?? authEpoch;

  const tabToken = options.skipTabSession ? "" : getTabSessionToken();
  if (tabToken) {
    headers[TAB_SESSION_HEADER] = tabToken;
  }

  let body = options.body;
  if (body && typeof body === "object" && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }

  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const token = options.csrfToken !== undefined ? options.csrfToken : getCsrfToken();
    if (token) headers["X-CSRF-Token"] = token;
  }

  const res = await fetch(path, {
    method,
    headers,
    body,
    credentials: tabToken || options.omitCredentials ? "omit" : "same-origin",
    cache: "no-store",
    keepalive: Boolean(options.keepalive),
    signal: options.signal,
  });

  if (options.raw) {
    return res;
  }

  let data = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    data = { text: await res.text() };
  }

  // Guard against stale in-flight responses overwriting CSRF token after login/logout.
  if (data && data.csrf_token && reqEpoch === authEpoch && !options.skipCsrfUpdate) {
    setCsrfToken(data.csrf_token);
  }

  if (!res.ok) {
    if (
      onAuthEvent &&
      reqEpoch === authEpoch &&
      !_AUTH_FORM_PATHS.has(path.split("?")[0]) &&
      ((res.status === 401 && data?.code === "auth_required") ||
        (res.status === 403 && data?.code === "password_change_required"))
    ) {
      onAuthEvent({ status: res.status, code: data?.code, path });
    }
    const err = new Error(data?.error || data?.message || `Request failed (${res.status})`);
    err.status = res.status;
    err.code = data?.code;
    err.data = data;
    throw err;
  }
  return data;
}

export function formatRelativeTime(iso) {
  if (!iso) return "";
  const dt = new Date(iso);
  const diffSec = Math.floor((Date.now() - dt.getTime()) / 1000);
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return dt.toLocaleDateString();
}

export function formatDateTime(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}
