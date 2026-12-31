import { useEffect, useState } from "react";
import { apiRequest, formatDateTime } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";

export function LeaderboardPage() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    apiRequest("/api/leaderboard").then((d) => setItems(d.items || [])).catch(() => {});
  }, []);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Public Leaderboard</h1>
        <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem" }}>
          Ranked by distinct solved public practice problems (private classroom exams never affect global standings).
        </p>
      </div>
      <section className="cz-card">
        {items.length === 0 ? <div className="cz-empty">No ranked submissions yet.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Rank</th><th>Participant</th><th>Problems Solved</th><th>Accepted Submissions</th></tr></thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.user_id}>
                    <td><strong>#{r.rank}</strong></td>
                    <td>{r.display_name}</td>
                    <td>{r.solved_count}</td>
                    <td>{r.accepted_submissions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function ContestsPage() {
  const { user } = useAuth();
  const [items, setItems] = useState([]);
  const [title, setTitle] = useState("");
  const [duration, setDuration] = useState(90);
  const [startAt, setStartAt] = useState("");

  async function load() {
    const d = await apiRequest("/api/contests").catch(() => ({ items: [] }));
    setItems(d.items || []);
  }
  useEffect(() => { load(); }, []);

  async function addContest(e) {
    e.preventDefault();
    await apiRequest("/api/admin/contests", {
      method: "POST",
      body: { title, duration_minutes: Number(duration), start_at: startAt ? new Date(startAt).toISOString() : null },
    });
    setTitle("");
    await load();
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Public Contests</h1>
      {user?.role === "admin" && (
        <form className="cz-card" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }} onSubmit={addContest}>
          <div className="cz-field" style={{ flex: "1 1 220px" }}><label htmlFor="c-t">Contest Title</label><input id="c-t" className="cz-input" value={title} onChange={(e) => setTitle(e.target.value)} required /></div>
          <div className="cz-field" style={{ width: 120 }}><label htmlFor="c-d">Minutes</label><input id="c-d" type="number" className="cz-input" value={duration} onChange={(e) => setDuration(e.target.value)} /></div>
          <div className="cz-field"><label htmlFor="c-s">Start Time</label><input id="c-s" type="datetime-local" className="cz-input" value={startAt} onChange={(e) => setStartAt(e.target.value)} /></div>
          <button type="submit" className="cz-btn cz-btn-primary">Schedule Contest</button>
        </form>
      )}
      <section className="cz-card">
        {items.length === 0 ? <div className="cz-empty">No public contests scheduled yet.</div> : (
          <div className="cz-practice-list">
            {items.map((c) => (
              <div key={c.id} className="cz-practice-row">
                <div><strong>{c.title}</strong><div className="cz-practice-meta"><span className="cz-badge cz-badge-info">{c.status}</span><span>{c.duration_minutes} min</span><span>{formatDateTime(c.start_at)}</span></div></div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

export function SubmissionsPage() {
  const { user } = useAuth();
  const [items, setItems] = useState([]);
  useEffect(() => {
    if (!user) return;
    apiRequest("/api/submissions").then((d) => setItems(d.items || [])).catch(() => {});
  }, [user]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>My Submissions</h1>
      <section className="cz-card">
        {!user ? <div className="cz-empty">Sign in to view your submission history.</div> : items.length === 0 ? <div className="cz-empty">No practice submissions recorded yet.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Language</th><th>Verdict</th><th>Passed</th><th>Received</th></tr></thead>
              <tbody>
                {items.map((s) => (
                  <tr key={s.id}>
                    <td>{s.language.toUpperCase()}</td>
                    <td><span className={`cz-badge ${s.verdict === "accepted" ? "cz-badge-success" : "cz-badge-warning"}`}>{s.verdict || s.status}</span></td>
                    <td>{s.passed_count} / {s.total_count}</td>
                    <td>{formatDateTime(s.received_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function AnalyticsPage() {
  const { user } = useAuth();
  const [dash, setDash] = useState(null);
  useEffect(() => {
    if (!user) return;
    apiRequest("/api/dashboard/student").then(setDash).catch(() => {});
  }, [user]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Analytics</h1>
      <section className="cz-card">
        {!user || !dash ? <div className="cz-empty">Sign in to view real practice analytics.</div> : (
          <div style={{ display: "grid", gap: 12 }}>
            <p><strong>Distinct Public Problems Solved:</strong> {dash.metrics.problems_solved} / {dash.metrics.total_public_problems}</p>
            <p><strong>Accepted Judged Submissions:</strong> {dash.metrics.accepted_submissions} (solving the same problem twice increments this by 2 while distinct solved stays 1).</p>
            <p><strong>Tests Attempted:</strong> {dash.metrics.tests_attempted}</p>
          </div>
        )}
      </section>
    </div>
  );
}

export function SettingsPage() {
  const { user, refreshMe } = useAuth();
  const [form, setForm] = useState({
    full_name: user?.full_name || "",
    display_name: user?.display_name || "",
    show_in_public_standings: user?.show_in_public_standings ?? true,
    prn: user?.prn || "",
    roll_number: user?.roll_number || "",
    department: user?.department || "",
  });
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (user) {
      setForm({
        full_name: user.full_name || "",
        display_name: user.display_name || "",
        show_in_public_standings: Boolean(user.show_in_public_standings),
        prn: user.prn || "",
        roll_number: user.roll_number || "",
        department: user.department || "",
      });
    }
  }, [user]);

  if (!user) return <div className="cz-card cz-empty">Sign in to manage profile settings.</div>;

  async function save(e) {
    e.preventDefault();
    setMsg("");
    setError("");
    try {
      await apiRequest("/api/auth/profile", { method: "PATCH", body: form });
      await refreshMe();
      setMsg("Profile updated.");
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div style={{ maxWidth: 640, display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Profile & Settings</h1>
      <form className="cz-card cz-form-grid" onSubmit={save}>
        {msg && <div className="cz-alert cz-alert-success">{msg}</div>}
        {error && <div className="cz-alert cz-alert-error">{error}</div>}
        <div className="cz-field"><label htmlFor="s-fn">Full Name</label><input id="s-fn" className="cz-input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
        <div className="cz-field"><label htmlFor="s-dn">Public Display Name</label><input id="s-dn" className="cz-input" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          <div className="cz-field"><label htmlFor="s-prn">PRN</label><input id="s-prn" className="cz-input" value={form.prn} onChange={(e) => setForm({ ...form, prn: e.target.value })} /></div>
          <div className="cz-field"><label htmlFor="s-roll">Roll Number</label><input id="s-roll" className="cz-input" value={form.roll_number} onChange={(e) => setForm({ ...form, roll_number: e.target.value })} /></div>
        </div>
        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
          <input type="checkbox" checked={form.show_in_public_standings} onChange={(e) => setForm({ ...form, show_in_public_standings: e.target.checked })} />
          Show my display name in public leaderboard standings
        </label>
        <button type="submit" className="cz-btn cz-btn-primary" style={{ justifySelf: "start" }}>Save Settings</button>
      </form>
    </div>
  );
}

export function AdminApprovalsPage() {
  const [items, setItems] = useState([]);
  const [msg, setMsg] = useState("");
  async function load() {
    const res = await apiRequest("/api/admin/faculty-requests?status=pending").catch(() => ({ items: [] }));
    setItems(res.items || []);
  }
  useEffect(() => { load(); }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Faculty Approval Queue</h1>
      {msg && <div className="cz-alert cz-alert-success">{msg}</div>}
      <section className="cz-card">
        {items.length === 0 ? <div className="cz-empty">No pending faculty approval requests.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Name</th><th>Email</th><th>Department</th><th>Actions</th></tr></thead>
              <tbody>
                {items.map((u) => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>{u.department || "—"}</td>
                    <td style={{ display: "flex", gap: 8 }}>
                      <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" onClick={() => apiRequest(`/api/admin/faculty-requests/${u.id}/approve`, { method: "POST" }).then(() => { setMsg("Faculty approved."); load(); })}>Approve</button>
                      <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => {
                        const reason = window.prompt("Rejection reason:");
                        if (!reason) return;
                        apiRequest(`/api/admin/faculty-requests/${u.id}/reject`, { method: "POST", body: { reason } }).then(() => { setMsg("Faculty rejected."); load(); });
                      }}>Reject</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function AdminUsersPage() {
  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  async function load() {
    const res = await apiRequest(`/api/admin/users?q=${encodeURIComponent(q)}`).catch(() => ({ items: [] }));
    setItems(res.items || []);
  }
  useEffect(() => { load(); }, [q]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Accounts & Moderation</h1>
      <input className="cz-input" style={{ maxWidth: 340 }} placeholder="Search email, username, or name…" value={q} onChange={(e) => setQ(e.target.value)} />
      <section className="cz-card">
        <div className="cz-table-wrap">
          <table className="cz-table">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              {items.map((u) => (
                <tr key={u.id}>
                  <td>{u.full_name}</td>
                  <td>{u.email}</td>
                  <td>{u.role}{u.faculty_status ? ` (${u.faculty_status})` : ""}</td>
                  <td><span className={`cz-badge ${u.status === "active" ? "cz-badge-success" : "cz-badge-danger"}`}>{u.status}</span></td>
                  <td>
                    {u.status === "active" ? (
                      <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => apiRequest(`/api/admin/users/${u.id}/suspend`, { method: "POST", body: { reason: "Admin action" } }).then(load)}>Suspend</button>
                    ) : (
                      <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => apiRequest(`/api/admin/users/${u.id}/reinstate`, { method: "POST" }).then(load)}>Reinstate</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export function AdminAuditPage() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    apiRequest("/api/admin/audit-logs").then((d) => setItems(d.items || [])).catch(() => {});
  }, []);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Audit History</h1>
      <section className="cz-card">
        {items.length === 0 ? <div className="cz-empty">No audit records yet.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Time</th><th>Action</th><th>Actor Role</th><th>Target</th><th>Metadata</th></tr></thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id}>
                    <td>{formatDateTime(a.created_at)}</td>
                    <td><code>{a.action}</code></td>
                    <td>{a.actor_role}</td>
                    <td>{a.target_type}</td>
                    <td style={{ fontFamily: "var(--cz-font-mono)", fontSize: "0.78rem" }}>{JSON.stringify(a.metadata)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function AdminWorkerHealthPage() {
  const [data, setData] = useState(null);
  useEffect(() => {
    apiRequest("/api/admin/worker-health").then(setData).catch(() => {});
  }, []);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Worker Health & Queue</h1>
      <div className="cz-kpi-grid">
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Queued Jobs</div><div className="cz-kpi-value">{data?.queued_jobs ?? 0}</div></div></div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Processing</div><div className="cz-kpi-value">{data?.processing_jobs ?? 0}</div></div></div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Failed Jobs</div><div className="cz-kpi-value">{data?.failed_jobs ?? 0}</div></div></div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Workers Seen</div><div className="cz-kpi-value">{data?.workers?.length ?? 0}</div></div></div>
      </div>
      <section className="cz-card">
        {!data?.workers?.length ? <div className="cz-empty">No worker heartbeats yet. Start <code>python -m backend.worker</code>.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Worker</th><th>Status</th><th>Processed</th><th>Last Seen</th></tr></thead>
              <tbody>
                {data.workers.map((w) => (
                  <tr key={w.worker_name}><td>{w.worker_name}</td><td>{w.status}</td><td>{w.processed_jobs}</td><td>{formatDateTime(w.last_seen_at)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
