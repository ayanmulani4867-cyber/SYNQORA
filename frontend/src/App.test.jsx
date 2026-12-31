import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import App from "./App.jsx";

describe("CodeZero dashboard shell tests", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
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
      expect(screen.getByRole("heading", { name: /^CodeZero$/i })).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: /Explore Problems/i })).toBeInTheDocument();
    expect(screen.getAllByText(/Problems Solved/i).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("heading", { name: /Continue Practice/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Your Progress/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Upcoming Tests/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Recent Activity/i })).toBeInTheDocument();
    expect(screen.queryByText(/Ayan Mulani/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/1,820/)).not.toBeInTheDocument();
  });

  it("renders keyboard-accessible search and single sidebar nav menu", async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByRole("search")).toBeInTheDocument();
    });
    const navs = screen.getAllByRole("navigation");
    expect(navs.length).toBe(1);
  });
});
