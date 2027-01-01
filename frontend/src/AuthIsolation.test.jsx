import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiRequest,
  bumpAuthEpoch,
  getCsrfToken,
  getSessionMode,
  getTabSessionToken,
  safeNextPath,
  setCsrfToken,
  setTabSessionToken,
} from "./api.js";
import { RoleGuard, ToastProvider } from "./components/UiHelpers.jsx";
import { AuthProvider } from "./context/AuthContext.jsx";
import { ForcePasswordChangePage, LoginPage } from "./pages/AuthPages.jsx";

function PathProbe({ label }) {
  const location = useLocation();
  return <div>{label}:{location.pathname}{location.search}</div>;
}

describe("frontend authentication & multi-account isolation", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
    setTabSessionToken("");
    setCsrfToken("");
  });

  it("sanitizes next redirects against open-redirect payloads", () => {
    expect(safeNextPath("/tests/123/lobby")).toBe("/tests/123/lobby");
    expect(safeNextPath("//evil.example/phish")).toBe("/");
    expect(safeNextPath("/\\evil.example")).toBe("/");
    expect(safeNextPath("https://evil.example")).toBe("/");
    expect(safeNextPath("/login")).toBe("/");
    expect(safeNextPath("/register")).toBe("/");
    expect(safeNextPath("")).toBe("/");
  });

  it("isolates tab session tokens and omits cookies on isolated requests", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve({
        ok: true,
        headers: { get: () => "application/json" },
        json: async () => ({ authenticated: true, csrf_token: "tab-csrf" }),
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    setTabSessionToken("opaque-tab-token-123");
    setCsrfToken("tab-csrf");
    expect(getSessionMode()).toBe("tab_header");
    expect(getCsrfToken()).toBe("tab-csrf");

    await apiRequest("/api/auth/me");
    const [, init] = fetchMock.mock.calls[0];
    expect(init.headers["X-Synqora-Session"]).toBe("opaque-tab-token-123");
    expect(init.credentials).toBe("omit");
    expect(init.cache).toBe("no-store");

    setTabSessionToken("");
    expect(getSessionMode()).toBe("cookie");
  });

  it("prevents stale in-flight responses from overwriting CSRF token after epoch bump", async () => {
    let resolveOld;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise((resolve) => {
            resolveOld = () =>
              resolve({
                ok: true,
                headers: { get: () => "application/json" },
                json: async () => ({ csrf_token: "stale-user-a-csrf" }),
              });
          })
      )
    );

    const oldPromise = apiRequest("/api/auth/me");
    bumpAuthEpoch();
    setCsrfToken("fresh-user-b-csrf");
    resolveOld();
    await oldPromise;

    expect(getCsrfToken()).toBe("fresh-user-b-csrf");
  });

  it("redirects must_change_password user from RoleGuard to /change-password and completes rotation", async () => {
    const fetchMock = vi.fn((url, init) => {
      const u = String(url);
      if (u.includes("/api/auth/me")) {
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({
            authenticated: true,
            session_mode: "cookie",
            csrf_token: "init-csrf",
            user: { id: "u1", username: "admin", role: "admin", must_change_password: true },
          }),
        });
      }
      if (u.includes("/api/ready")) {
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({ runner_configured: false }),
        });
      }
      if (u.includes("/api/auth/change-password") && init?.method === "POST") {
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({
            session_mode: "cookie",
            csrf_token: "rotated-csrf",
            user: { id: "u1", username: "admin", role: "admin", must_change_password: false },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        headers: { get: () => "application/json" },
        json: async () => ({}),
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ToastProvider>
        <MemoryRouter initialEntries={["/admin/users"]}>
          <AuthProvider>
            <Routes>
              <Route path="/" element={<PathProbe label="HOME" />} />
              <Route path="/change-password" element={<ForcePasswordChangePage />} />
              <Route
                path="/admin/users"
                element={
                  <RoleGuard roles={["admin"]}>
                    <div>Admin Console</div>
                  </RoleGuard>
                }
              />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      </ToastProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Change initial password/i })).toBeInTheDocument();
    });
    expect(screen.queryByText(/Admin Console/i)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Current Password/i), { target: { value: "OldInit99!" } });
    fireEvent.change(screen.getByLabelText(/^New Password/i), { target: { value: "NewStrong99!" } });
    fireEvent.change(screen.getByLabelText(/Confirm New Password/i), { target: { value: "NewStrong99!" } });
    fireEvent.click(screen.getByRole("button", { name: /Update Password & Continue/i }));

    await waitFor(() => {
      expect(screen.getByText("HOME:/")).toBeInTheDocument();
    });
    expect(getCsrfToken()).toBe("rotated-csrf");
  });

  it("shows already-signed-in card and supports isolated tab login without overwriting cookie", async () => {
    const fetchMock = vi.fn((url, init) => {
      const u = String(url);
      if (u.includes("/api/auth/me")) {
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({
            authenticated: true,
            session_mode: "cookie",
            csrf_token: "alice-csrf",
            user: { id: "a1", username: "alice", role: "student", must_change_password: false },
          }),
        });
      }
      if (u.includes("/api/ready")) {
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({ runner_configured: false }),
        });
      }
      if (u.includes("/api/auth/login") && init?.method === "POST") {
        expect(init.credentials).toBe("omit");
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({
            session_mode: "tab_header",
            session_token: "bob-isolated-token",
            csrf_token: "bob-csrf",
            user: { id: "b1", username: "bob", role: "student", must_change_password: false },
          }),
        });
      }
      return Promise.resolve({
        ok: true,
        headers: { get: () => "application/json" },
        json: async () => ({}),
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <ToastProvider>
        <MemoryRouter initialEntries={["/login"]}>
          <AuthProvider>
            <Routes>
              <Route path="/" element={<PathProbe label="DASH" />} />
              <Route path="/login" element={<LoginPage />} />
            </Routes>
          </AuthProvider>
        </MemoryRouter>
      </ToastProvider>
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Already signed in/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Sign in to another account \(isolated tab\)/i }));

    fireEvent.change(screen.getByLabelText(/Email or Username/i), { target: { value: "bob" } });
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: "Passw0rd1!" } });
    fireEvent.click(screen.getByRole("button", { name: /^Sign In$/i }));

    await waitFor(() => {
      expect(screen.getByText("DASH:/")).toBeInTheDocument();
    });
    expect(getTabSessionToken()).toBe("bob-isolated-token");
    expect(getCsrfToken()).toBe("bob-csrf");
  });
});
