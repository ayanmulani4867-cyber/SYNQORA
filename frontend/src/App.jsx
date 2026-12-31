import { useEffect, useState } from "react";

export default function App() {
  const [health, setHealth] = useState({ loading: true, data: null, error: null });

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch("/api/ready");
        const data = await res.json();
        if (!active) return;
        setHealth({ loading: false, data, error: res.ok ? null : "Dependencies degraded" });
      } catch (err) {
        if (!active) return;
        setHealth({ loading: false, data: null, error: "Unable to reach CodeZero API" });
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  return (
    <main style={{ maxWidth: 640, margin: "64px auto", padding: 24 }}>
      <h1>CodeZero</h1>
      <p style={{ color: "var(--cz-text-secondary)", marginTop: 8 }}>
        Online programming exam platform — service connectivity check.
      </p>
      <section
        aria-live="polite"
        style={{
          marginTop: 24,
          padding: 20,
          background: "var(--cz-surface)",
          border: "1px solid var(--cz-border)",
          borderRadius: "var(--cz-radius)",
          boxShadow: "var(--cz-shadow-sm)",
        }}
      >
        {health.loading && <p>Checking API, MongoDB, and Redis…</p>}
        {!health.loading && health.error && !health.data && (
          <p role="alert" style={{ color: "var(--cz-danger)" }}>{health.error}</p>
        )}
        {!health.loading && health.data && (
          <div>
            <p>
              <strong>Status:</strong> {health.data.status}
            </p>
            <ul>
              <li>MongoDB: {health.data.dependencies?.mongo ?? "unknown"}</li>
              <li>Redis: {health.data.dependencies?.redis ?? "unknown"}</li>
              <li>Runner API: {health.data.runner_configured ? "configured" : "unavailable"}</li>
            </ul>
          </div>
        )}
      </section>
    </main>
  );
}
