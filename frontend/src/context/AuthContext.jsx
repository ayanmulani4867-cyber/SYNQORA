import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiRequest, setCsrfToken } from "../api.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [state, setState] = useState({ loading: true, user: null, runnerConfigured: false });

  const refreshMe = useCallback(async () => {
    try {
      const [me, ready] = await Promise.all([
        apiRequest("/api/auth/me"),
        fetch("/api/ready").then((r) => r.json()).catch(() => ({ runner_configured: false })),
      ]);
      if (me.csrf_token) setCsrfToken(me.csrf_token);
      setState({
        loading: false,
        user: me.authenticated ? me.user : null,
        runnerConfigured: Boolean(ready.runner_configured),
      });
    } catch {
      setState({ loading: false, user: null, runnerConfigured: false });
    }
  }, []);

  useEffect(() => {
    apiRequest("/api/auth/csrf").catch(() => null);
    refreshMe();
  }, [refreshMe]);

  const login = useCallback(async (identifier, password) => {
    const res = await apiRequest("/api/auth/login", {
      method: "POST",
      body: { identifier, password },
    });
    if (res.csrf_token) setCsrfToken(res.csrf_token);
    setState((prev) => ({ ...prev, user: res.user }));
    return res.user;
  }, []);

  const logout = useCallback(async () => {
    await apiRequest("/api/auth/logout", { method: "POST" }).catch(() => null);
    setCsrfToken("");
    setState((prev) => ({ ...prev, user: null }));
  }, []);

  return (
    <AuthContext.Provider value={{ ...state, refreshMe, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
