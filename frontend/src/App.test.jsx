import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import App from "./App.jsx";

describe("Phase 01 App connectivity smoke test", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders CodeZero heading and displays ready dependencies", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          status: "ready",
          dependencies: { mongo: "ok", redis: "ok" },
          runner_configured: false,
        }),
      })
    );

    render(<App />);
    expect(screen.getByRole("heading", { name: /CodeZero/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/MongoDB: ok/i)).toBeInTheDocument();
      expect(screen.getByText(/Redis: ok/i)).toBeInTheDocument();
    });
  });
});
