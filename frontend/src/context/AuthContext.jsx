import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  apiRequest,
  bumpAuthEpoch,
  getAuthEpoch,
  getCsrfToken,
  getSessionMode,
  getTabSessionToken,
  setAuthEventHandler,
  setCsrfToken,
  setTabSessionToken,
} from "../api.js";
import { clearSwrCache } from "../swrCache.js";

const AuthContext = createContext(null);
const AUTH_CHANNEL_NAME = "synqora_auth";
const FOCUS_REVALIDATE_MS = 30000;

export function AuthProvider({ children }) {
  const [state, setState] = useState({
    loading: true,
    user: null,
    sessionMode: getSessionMode(),
    runnerConfigured: false,
    runnerProvider: null,
    workerOnline: null,
    readyChecked: false,
  });
  const inFlightRef = useRef(null);
  const channelRef = useRef(null);
  const readyCheckedRef = useRef(false);
  const lastFocusCheckRef = useRef(0);

  const broadcastCookieChange = useCallback(() => {
    try {
      channelRef.current?.postMessage({ type: "auth_changed", mode: "cookie", ts: Date.now() });
    } catch {
      // Ignore BroadcastChannel errors on unsupported environments.
    }
  }, []);

  const refreshReady = useCallback(async () => {
    try {
      const resp = await fetch("/api/ready", { cache: "no-store" });
      const contentType = resp.headers?.get?.("content-type") || "";
      const ready = contentType.includes("application/json") || !resp.headers
        ? await resp.json()
        : null;
      if (ready && typeof ready === "object") {
        const configured = Boolean(ready.runner_configured);
        // Only lock readyCheckedRef permanently once /api/ready confirms runner is configured;
        // transient cold-start/503 responses must remain re-checkable.
        if (resp.ok && configured) {
          readyCheckedRef.current = true;
        }
        setState((prev) => ({
          ...prev,
          runnerConfigured: configured,
          runnerProvider: ready.runner_provider || null,
          workerOnline: typeof ready.worker_online === "boolean" ? ready.worker_online : prev.workerOnline,
          readyChecked: true,
        }));
        return ready;
      }
    } catch {
      // Leave readyCheckedRef false so subsequent retries can recover after cold start.
    }
    setState((prev) => ({ ...prev, readyChecked: true }));
    return null;
  }, []);

  const refreshMe = useCallback(async ({ force = false } = {}) => {
    if (inFlightRef.current && !force) {
      return inFlightRef.current.promise;
    }
    const startEpoch = bumpAuthEpoch();
    const currentMode = getSessionMode();
    const shouldFetchReady = !readyCheckedRef.current;

    const task = (async () => {
      try {
        const mePromise = apiRequest("/api/auth/me", { authEpoch: startEpoch });
        const readyPromise = shouldFetchReady
          ? fetch("/api/ready", { cache: "no-store" })
              .then(async (r) => {
                const ct = r.headers?.get?.("content-type") || "";
                if (r.headers && ct && !ct.includes("application/json")) return null;
                const data = await r.json();
                return { ok: Boolean(r.ok ?? true), data };
              })
              .catch(() => null)
          : Promise.resolve(null);
        const [me, readyResult] = await Promise.all([mePromise, readyPromise]);
        if (readyResult?.ok && readyResult.data?.runner_configured) {
          readyCheckedRef.current = true;
        }
        // Drop stale response if login/logout/another refresh superseded this request.
        if (startEpoch !== getAuthEpoch()) {
          return null;
        }
        if (me.authenticated && me.csrf_token) {
          setCsrfToken(me.csrf_token);
        } else if (!me.authenticated) {
          setCsrfToken("");
          // If an isolated tab token expired/was revoked, drop it cleanly without falling back to cookie.
          if (currentMode === "tab_header") {
            setTabSessionToken("");
          }
        }
        const nextUser = me.authenticated ? me.user : null;
        const nextMode = me.authenticated ? me.session_mode || currentMode : getSessionMode();
        lastFocusCheckRef.current = Date.now();
        setState((prev) => {
          if (prev.user?.id !== nextUser?.id || prev.sessionMode !== nextMode) {
            clearSwrCache();
          }
          return {
            loading: false,
            user: nextUser,
            sessionMode: nextMode,
            runnerConfigured:
              readyResult !== null ? Boolean(readyResult.data?.runner_configured) : prev.runnerConfigured,
            runnerProvider:
              readyResult !== null ? readyResult.data?.runner_provider || null : prev.runnerProvider,
            workerOnline:
              readyResult !== null && typeof readyResult.data?.worker_online === "boolean"
                ? readyResult.data.worker_online
                : prev.workerOnline,
            readyChecked: shouldFetchReady ? true : prev.readyChecked,
          };
        });
        return nextUser;
      } catch {
        if (startEpoch === getAuthEpoch()) {
          setCsrfToken("");
          setState((prev) => {
            if (prev.user) clearSwrCache();
            return {
              loading: false,
              user: null,
              sessionMode: getSessionMode(),
              runnerConfigured: prev.runnerConfigured,
              runnerProvider: prev.runnerProvider,
              workerOnline: prev.workerOnline,
              readyChecked: true,
            };
          });
        }
        return null;
      } finally {
        if (inFlightRef.current?.epoch === startEpoch) {
          inFlightRef.current = null;
        }
      }
    })();

    inFlightRef.current = { epoch: startEpoch, promise: task };
    return task;
  }, []);

  useEffect(() => {
    let bc = null;
    if (typeof window !== "undefined" && "BroadcastChannel" in window) {
      bc = new BroadcastChannel(AUTH_CHANNEL_NAME);
      bc.onmessage = (event) => {
        // Isolated tabs ignore shared-cookie broadcasts from other tabs completely.
        if (getTabSessionToken()) return;
        if (event?.data?.type === "auth_changed" && event?.data?.mode === "cookie") {
          clearSwrCache();
          refreshMe({ force: true });
        }
      };
      channelRef.current = bc;
    }

    setAuthEventHandler(({ status, code }) => {
      if (status === 401 && code === "auth_required") {
        setCsrfToken("");
        clearSwrCache();
        if (getTabSessionToken()) {
          setTabSessionToken("");
        }
        setState((prev) => (prev.user ? { ...prev, user: null, loading: false, sessionMode: getSessionMode() } : prev));
      } else if (status === 403 && code === "password_change_required") {
        clearSwrCache();
        refreshMe({ force: true });
      }
    });

    // Ensure /api/auth/me runs deterministically before initializing unauth CSRF (avoids mount race).
    refreshMe({ force: true }).then((u) => {
      if (!u && !getTabSessionToken() && !getCsrfToken()) {
        apiRequest("/api/auth/csrf", { skipCsrfUpdate: false }).catch(() => null);
      }
    });

    // Re-verify shared cookie session on window focus, throttled (BroadcastChannel handles instant same-browser sync).
    function onFocus() {
      if (!getTabSessionToken() && Date.now() - lastFocusCheckRef.current > FOCUS_REVALIDATE_MS) {
        refreshMe();
      }
    }
    window.addEventListener("focus", onFocus);

    return () => {
      window.removeEventListener("focus", onFocus);
      setAuthEventHandler(null);
      if (bc) bc.close();
      channelRef.current = null;
    };
  }, [refreshMe]);

  const login = useCallback(
    async (identifier, password, { isolated = false } = {}) => {
      const epoch = bumpAuthEpoch();
      inFlightRef.current = null;

      // Only fetch CSRF token beforehand if we do not already have one; csrf_invalid retry handles rotation.
      if (!isolated && !getCsrfToken()) {
        try {
          const csrfRes = await apiRequest("/api/auth/csrf", { authEpoch: epoch, skipTabSession: true });
          if (csrfRes?.csrf_token) setCsrfToken(csrfRes.csrf_token);
        } catch {
          // Proceed; server will respond cleanly if CSRF check fails.
        }
      }

      const sendLogin = () =>
        apiRequest("/api/auth/login", {
          method: "POST",
          body: { identifier, password, isolated },
          authEpoch: epoch,
          skipTabSession: !isolated,
          omitCredentials: isolated,
        });

      let res;
      try {
        res = await sendLogin();
      } catch (err) {
        // Retry once after refreshing CSRF if a concurrent tab changed the cookie session right before submit.
        if (err.status === 403 && err.code === "csrf_invalid" && !isolated) {
          const csrfRes = await apiRequest("/api/auth/csrf", { authEpoch: epoch, skipTabSession: true });
          if (csrfRes?.csrf_token) setCsrfToken(csrfRes.csrf_token);
          res = await sendLogin();
        } else {
          throw err;
        }
      }

      if (epoch !== getAuthEpoch()) {
        return res.user;
      }
      clearSwrCache();
      lastFocusCheckRef.current = Date.now();
      if (isolated && res.session_token) {
        setTabSessionToken(res.session_token);
        setCsrfToken(res.csrf_token || "");
        setState((prev) => ({
          ...prev,
          loading: false,
          user: res.user,
          sessionMode: "tab_header",
        }));
      } else {
        setTabSessionToken("");
        setCsrfToken(res.csrf_token || "");
        setState((prev) => ({
          ...prev,
          loading: false,
          user: res.user,
          sessionMode: "cookie",
        }));
        broadcastCookieChange();
      }
      return res.user;
    },
    [broadcastCookieChange]
  );

  const logout = useCallback(async () => {
    const epoch = bumpAuthEpoch();
    inFlightRef.current = null;
    clearSwrCache();
    const wasIsolated = Boolean(getTabSessionToken());
    try {
      await apiRequest("/api/auth/logout", { method: "POST", authEpoch: epoch });
    } catch {
      // Clear local session state cleanly even if token already expired on the server.
    }
    if (epoch !== getAuthEpoch()) {
      return;
    }
    if (wasIsolated) {
      setTabSessionToken("");
    }
    setCsrfToken("");
    clearSwrCache();
    setState((prev) => ({
      ...prev,
      loading: false,
      user: null,
      sessionMode: getSessionMode(),
    }));
    if (!wasIsolated) {
      broadcastCookieChange();
    }
  }, [broadcastCookieChange]);

  const changePassword = useCallback(
    async (currentPassword, newPassword) => {
      const epoch = bumpAuthEpoch();
      inFlightRef.current = null;
      const res = await apiRequest("/api/auth/change-password", {
        method: "POST",
        body: { current_password: currentPassword, new_password: newPassword },
        authEpoch: epoch,
      });
      if (epoch !== getAuthEpoch()) {
        return res.user;
      }
      clearSwrCache();
      if (res.session_mode === "tab_header" && res.session_token) {
        setTabSessionToken(res.session_token);
      }
      if (res.csrf_token) setCsrfToken(res.csrf_token);
      setState((prev) => ({
        ...prev,
        loading: false,
        user: res.user,
        sessionMode: res.session_mode || prev.sessionMode,
      }));
      if (res.session_mode !== "tab_header") {
        broadcastCookieChange();
      }
      return res.user;
    },
    [broadcastCookieChange]
  );

  const value = useMemo(
    () => ({ ...state, refreshMe, refreshReady, login, logout, changePassword }),
    [state, refreshMe, refreshReady, login, logout, changePassword]
  );

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
