import { Route, Routes, useLocation } from "react-router-dom";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi, beforeEach } from "vitest";
import App from "./App.jsx";
import { InlineCodeText, RoleGuard } from "./components/UiHelpers.jsx";
import { AuthProvider } from "./context/AuthContext.jsx";

function LoginProbe() {
  const location = useLocation();
  return <div>Login Redirected: {location.pathname}{location.search}</div>;
}

describe("SYNQORA dashboard shell & polish tests", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn((url) => {
        if (String(url).includes("/api/auth/me")) {
          return Promise.resolve({
            ok: true,
            headers: { get: () => "application/json" },
            json: async () => ({ authenticated: false, user: null }),
          });
        }
        if (String(url).includes("/api/auth/csrf")) {
          return Promise.resolve({
            ok: true,
            headers: { get: () => "application/json" },
            json: async () => ({ csrf_token: "test-csrf" }),
          });
        }
        if (String(url).includes("/api/ready")) {
          return Promise.resolve({
            ok: true,
            headers: { get: () => "application/json" },
            json: async () => ({ status: "ready", runner_configured: false }),
          });
        }
        if (String(url).includes("/api/problems")) {
          return Promise.resolve({
            ok: true,
            headers: { get: () => "application/json" },
            json: async () => ({ items: [], total: 0, topics: [] }),
          });
        }
        return Promise.resolve({
          ok: true,
          headers: { get: () => "application/json" },
          json: async () => ({}),
        });
      })
    );
  });

  it("renders dashboard shell with empty state and no hardcoded personal names or scores", async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^SYNQORA$/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: /Explore Problems/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText(/Problems Solved/i).length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.getByRole("heading", { name: /Continue Practice/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Your Progress/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Upcoming Tests/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Recent Activity/i })).toBeInTheDocument();
    expect(screen.queryByText(/Ayan Mulani/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/1,820/)).not.toBeInTheDocument();
  });

  it("renders keyboard-accessible search, skip link, and single sidebar nav menu", async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByRole("search")).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: /Skip to main content/i })).toBeInTheDocument();
    expect(screen.getAllByRole("navigation").length).toBe(1);
  });

  it("renders inline backtick spans cleanly as code elements", () => {
    render(<p><InlineCodeText text="Use class `Main` here." /></p>);
    const codeEl = screen.getByText("Main");
    expect(codeEl.tagName).toBe("CODE");
    expect(screen.queryByText(/`Main`/)).not.toBeInTheDocument();
  });

  it("redirects unauthenticated user to /login?next=... when visiting a protected route", async () => {
    render(
      <MemoryRouter initialEntries={["/admin/users?tab=active"]}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginProbe />} />
            <Route
              path="/admin/users"
              element={
                <RoleGuard roles={["admin"]}>
                  <div>Secret Admin Panel</div>
                </RoleGuard>
              }
            />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByText(/Login Redirected: \/login\?next=%2Fadmin%2Fusers%3Ftab%3Dactive/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Secret Admin Panel/i)).not.toBeInTheDocument();
  });

  it("toggles between light and dark mode and persists the choice", async () => {
    window.localStorage.removeItem("synqora_theme");
    delete document.documentElement.dataset.theme;
    const { fireEvent } = await import("@testing-library/react");

    render(<App />);
    const toggle = await screen.findByRole("button", { name: /Switch to dark mode/i });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(document.documentElement.dataset.theme).toBe("light");

    fireEvent.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("synqora_theme")).toBe("dark");
    expect(screen.getByRole("button", { name: /Switch to light mode/i })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: /Switch to light mode/i }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(window.localStorage.getItem("synqora_theme")).toBe("light");
  });
});
