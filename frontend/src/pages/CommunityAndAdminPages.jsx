import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw, Trash2 } from "lucide-react";
import { apiRequest, formatDateTime } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { getSwrData, getSwrGen, invalidateSwrPath, makeSwrScope, setSwrData } from "../swrCache.js";
import ProgressRing from "../components/ProgressRing.jsx";
import {
  ConfirmModal,
  formatVerdict,
  SkeletonKpis,
  SkeletonRows,
  useToast,
  verdictBadgeClass,
} from "../components/UiHelpers.jsx";

export function LeaderboardPage() {
  const { user, sessionMode } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/leaderboard";
  const initialCached = getSwrData(scope, path, 60000);
  const [items, setItems] = useState(initialCached?.items || []);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(!initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    const cached = getSwrData(scope, path, 60000);
    if (cached) {
      setItems(cached.items || []);
      setLoading(false);
    } else {
      setLoading(true);
    }
    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    apiRequest(path, { signal: controller.signal })
      .then((d) => {
        if (gen === getSwrGen()) setSwrData(scope, path, d);
        if (active) setItems(d.items || []);
      })
      .catch((e) => {
        if (e.name !== "AbortError" && active && !cached) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [scope]);

  const filtered = items.filter((r) =>
    !filter.trim() || (r.display_name || "").toLowerCase().includes(filter.trim().toLowerCase())
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Public Leaderboard</h1>
        <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem" }}>
          Ranked by distinct solved public practice problems (private classroom exams never affect global standings).
        </p>
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      {items.length > 0 && (
        <input
          type="search"
          className="cz-input"
          placeholder="Search participant…"
          style={{ maxWidth: 320 }}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={4} />
        ) : filtered.length === 0 ? (
          <div className="cz-empty">No ranked submissions yet.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Rank</th><th>Participant</th><th>Problems Solved</th><th>Accepted Submissions</th></tr></thead>
              <tbody>
                {filtered.map((r) => {
                  const isMe = user && r.user_id === user.id;
                  return (
                    <tr key={r.user_id} className={isMe ? "cz-row-self" : ""}>
                      <td><strong>#{r.rank}</strong></td>
                      <td>
                        {r.display_name}{" "}
                        {isMe && <span className="cz-badge cz-badge-info" style={{ marginLeft: 6 }}>You</span>}
                      </td>
                      <td>{r.solved_count}</td>
                      <td>{r.accepted_submissions}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function ContestsPage() {
  const { user, sessionMode } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/contests";
  const toast = useToast();
  const initialCached = getSwrData(scope, path, 60000);
  const [items, setItems] = useState(initialCached?.items || []);
  const [loading, setLoading] = useState(!initialCached);
  const [title, setTitle] = useState("");
  const [duration, setDuration] = useState(90);
  const [startAt, setStartAt] = useState("");
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [error, setError] = useState("");

  async function load({ silent = false } = {}) {
    const cached = getSwrData(scope, path, 60000);
    if (!silent && !cached) setLoading(true);
    const gen = getSwrGen();
    try {
      const d = await apiRequest(path);
      if (gen === getSwrGen()) setSwrData(scope, path, d);
      setItems(d.items || []);
    } catch (e) {
      if (!cached) setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    const cached = getSwrData(scope, path, 60000);
    if (cached) {
      setItems(cached.items || []);
      setLoading(false);
      load({ silent: true });
    } else {
      load();
    }
  }, [scope]);

  async function addContest(e) {
    e.preventDefault();
    setError("");
    try {
      await apiRequest("/api/admin/contests", {
        method: "POST",
        body: { title, duration_minutes: Number(duration), start_at: startAt ? new Date(startAt).toISOString() : null },
      });
      invalidateSwrPath(scope, path);
      setTitle("");
      setStartAt("");
      toast.success("Public contest scheduled.");
      await load({ silent: true });
    } catch (err) {
      setError(err.message);
    }
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    try {
      await apiRequest(`/api/admin/contests/${deleteTarget.id}`, { method: "DELETE" });
      invalidateSwrPath(scope, path);
      toast.success(`Removed "${deleteTarget.title}".`);
      setDeleteTarget(null);
      await load({ silent: true });
    } catch (err) {
      toast.error(err.message);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Public Contests</h1>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      {user?.role === "admin" && (
        <form className="cz-card" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }} onSubmit={addContest}>
          <div className="cz-field" style={{ flex: "1 1 220px" }}><label htmlFor="c-t">Contest Title</label><input id="c-t" className="cz-input" value={title} onChange={(e) => setTitle(e.target.value)} required /></div>
          <div className="cz-field" style={{ width: 120 }}><label htmlFor="c-d">Minutes</label><input id="c-d" type="number" min={10} max={720} className="cz-input" value={duration} onChange={(e) => setDuration(e.target.value)} /></div>
          <div className="cz-field"><label htmlFor="c-s">Start Time</label><input id="c-s" type="datetime-local" className="cz-input" value={startAt} onChange={(e) => setStartAt(e.target.value)} /></div>
          <button type="submit" className="cz-btn cz-btn-primary">Schedule Contest</button>
        </form>
      )}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={2} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No public contests scheduled yet.</div>
        ) : (
          <div className="cz-practice-list">
            {items.map((c) => (
              <div key={c.id} className="cz-practice-row">
                <div>
                  <strong>{c.title}</strong>
                  <div className="cz-practice-meta">
                    <span className="cz-badge cz-badge-info">{c.status}</span>
                    <span>{c.duration_minutes} min</span>
                    <span>{formatDateTime(c.start_at)}</span>
                  </div>
                </div>
                {user?.role === "admin" && (
                  <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => setDeleteTarget(c)}>
                    <Trash2 size={13} /> Delete
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Delete Contest"
        message={deleteTarget ? `Delete scheduled contest "${deleteTarget.title}"?` : ""}
        confirmLabel="Delete"
        danger
        onConfirm={confirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}

export function SubmissionsPage() {
  const { user, sessionMode } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const [verdict, setVerdict] = useState("");
  const reqPath = `/api/submissions${verdict ? `?verdict=${encodeURIComponent(verdict)}` : ""}`;
  const initialCached = user ? getSwrData(scope, reqPath, 60000) : null;
  const [items, setItems] = useState(initialCached?.items || []);
  const [loading, setLoading] = useState(Boolean(user) && !initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) return;
    const cached = getSwrData(scope, reqPath, 60000);
    if (cached) {
      setItems(cached.items || []);
      setLoading(false);
    } else {
      setLoading(true);
    }
    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    apiRequest(reqPath, { signal: controller.signal })
      .then((d) => {
        if (gen === getSwrGen()) setSwrData(scope, reqPath, d);
        if (active) setItems(d.items || []);
      })
      .catch((e) => {
        if (e.name !== "AbortError" && active && !cached) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [user, scope, reqPath]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>My Submissions</h1>
        {user && (
          <select aria-label="Filter by verdict" className="cz-select" style={{ width: 180 }} value={verdict} onChange={(e) => setVerdict(e.target.value)}>
            <option value="">All Verdicts</option>
            <option value="accepted">Accepted</option>
            <option value="wrong_answer">Wrong Answer</option>
            <option value="compile_error">Compile Error</option>
            <option value="runtime_error">Runtime Error</option>
            <option value="timeout">Timeout</option>
            <option value="memory_limit">Memory Limit</option>
            <option value="infra_error">Infra Error</option>
            <option value="queued">Queued / Grading</option>
          </select>
        )}
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <section className="cz-card">
        {!user ? (
          <div className="cz-empty">
            <p>Sign in to view your submission history.</p>
            <Link to="/login" className="cz-btn cz-btn-primary cz-btn-sm" style={{ marginTop: 10 }}>Sign In</Link>
          </div>
        ) : loading ? (
          <SkeletonRows count={3} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No practice submissions recorded yet.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Problem</th><th>Language</th><th>Verdict</th><th>Score</th><th>Passed</th><th>Received</th></tr></thead>
              <tbody>
                {items.map((s) => {
                  const isPending = s.status === "queued" || s.status === "grading";
                  const pct =
                    typeof s.score_percent === "number"
                      ? s.score_percent
                      : s.total_count > 0
                        ? Math.round((s.passed_count / s.total_count) * 1000) / 10
                        : 0;
                  return (
                    <tr key={s.id}>
                      <td>
                        <Link to={`/practice/${s.problem_id}`}>
                          <strong>{s.problem_title || "Problem"}</strong>
                        </Link>
                      </td>
                      <td>{s.language.toUpperCase()}</td>
                      <td>
                        <span className={`cz-badge ${verdictBadgeClass(s.verdict || s.status)}`}>
                          {formatVerdict(s.verdict, s.status)}
                        </span>
                      </td>
                      <td>{isPending ? "—" : `${pct}%`}</td>
                      <td>{s.passed_count} / {s.total_count}</td>
                      <td>{formatDateTime(s.received_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export function AnalyticsPage() {
  const { user, sessionMode } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/dashboard/student";
  const initialCached = user ? getSwrData(scope, path, 60000) : null;
  const [dash, setDash] = useState(initialCached);
  const [loading, setLoading] = useState(Boolean(user) && !initialCached);

  useEffect(() => {
    if (!user) return;
    const cached = getSwrData(scope, path, 60000);
    if (cached) {
      setDash(cached);
      setLoading(false);
    } else {
      setLoading(true);
    }
    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    apiRequest(path, { signal: controller.signal })
      .then((res) => {
        if (gen === getSwrGen()) setSwrData(scope, path, res);
        if (active) setDash(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [user, scope]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Analytics</h1>
      {!user ? (
        <section className="cz-card cz-empty">
          <p>Sign in to view real practice analytics.</p>
          <Link to="/login" className="cz-btn cz-btn-primary cz-btn-sm" style={{ marginTop: 10 }}>Sign In</Link>
        </section>
      ) : loading || !dash ? (
        <SkeletonKpis count={3} />
      ) : (
        <div className="cz-grid-mid">
          <section className="cz-card">
            <h2 className="cz-card-title" style={{ marginBottom: 14 }}>Public Practice Progress</h2>
            <ProgressRing
              solved={dash.metrics.problems_solved}
              total={dash.metrics.total_public_problems}
              breakdown={dash.progress_by_difficulty}
            />
          </section>
          <section className="cz-card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <h2 className="cz-card-title">Metric Definitions</h2>
            <p style={{ fontSize: "0.9rem" }}><strong>Distinct Solved:</strong> {dash.metrics.problems_solved} / {dash.metrics.total_public_problems} — each public problem counts at most once.</p>
            <p style={{ fontSize: "0.9rem" }}><strong>Accepted Submissions:</strong> {dash.metrics.accepted_submissions} — counts every judged practice submission passing all hidden cases.</p>
            <p style={{ fontSize: "0.9rem" }}><strong>Tests Attempted:</strong> {dash.metrics.tests_attempted} — private exams never affect public standings.</p>
          </section>
        </div>
      )}
    </div>
  );
}

export function SettingsPage() {
  const { user, refreshMe } = useAuth();
  const toast = useToast();
  const [form, setForm] = useState({
    full_name: user?.full_name || "",
    display_name: user?.display_name || "",
    show_in_public_standings: user?.show_in_public_standings ?? true,
    prn: user?.prn || "",
    roll_number: user?.roll_number || "",
    department: user?.department || "",
  });
  const [saving, setSaving] = useState(false);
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

  if (!user) {
    return (
      <section className="cz-card cz-empty">
        <p>Sign in to manage profile settings.</p>
        <Link to="/login" className="cz-btn cz-btn-primary cz-btn-sm" style={{ marginTop: 10 }}>Sign In</Link>
      </section>
    );
  }

  async function save(e) {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      await apiRequest("/api/auth/profile", { method: "PATCH", body: form });
      await refreshMe();
      toast.success("Profile settings saved.");
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{ maxWidth: 640, display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Profile & Settings</h1>
      <form className="cz-card cz-form-grid" onSubmit={save}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        <div className="cz-field"><label htmlFor="s-fn">Full Name</label><input id="s-fn" className="cz-input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required /></div>
        <div className="cz-field"><label htmlFor="s-dn">Public Display Name</label><input id="s-dn" className="cz-input" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} /></div>
        <div className="cz-field"><label htmlFor="s-dept">Department</label><input id="s-dept" className="cz-input" value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value })} /></div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
          <div className="cz-field"><label htmlFor="s-prn">PRN</label><input id="s-prn" className="cz-input" value={form.prn} onChange={(e) => setForm({ ...form, prn: e.target.value })} /></div>
          <div className="cz-field"><label htmlFor="s-roll">Roll Number</label><input id="s-roll" className="cz-input" value={form.roll_number} onChange={(e) => setForm({ ...form, roll_number: e.target.value })} /></div>
        </div>
        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
          <input type="checkbox" checked={form.show_in_public_standings} onChange={(e) => setForm({ ...form, show_in_public_standings: e.target.checked })} />
          Show my display name in public leaderboard standings
        </label>
        <button type="submit" className="cz-btn cz-btn-primary" style={{ justifySelf: "start" }} disabled={saving}>
          {saving ? "Saving…" : "Save Settings"}
        </button>
      </form>
    </div>
  );
}

export function AdminApprovalsPage() {
  const toast = useToast();
  const [tab, setTab] = useState("pending");
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [rejectTarget, setRejectTarget] = useState(null);
  const [error, setError] = useState("");

  async function load(statusFilter = tab) {
    setLoading(true);
    setError("");
    try {
      const res = await apiRequest(`/api/admin/faculty-requests?status=${statusFilter}`);
      setItems(res.items || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { load(tab); }, [tab]);

  async function approve(u) {
    try {
      await apiRequest(`/api/admin/faculty-requests/${u.id}/approve`, { method: "POST" });
      toast.success(`Approved ${u.full_name}.`);
      await load(tab);
    } catch (e) {
      toast.error(e.message);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Faculty Approval Queue</h1>
        <div className="cz-tabs" role="tablist" aria-label="Approval status filter">
          {["pending", "approved", "rejected"].map((st) => (
            <button
              key={st}
              type="button"
              role="tab"
              aria-selected={tab === st}
              className={`cz-tab ${tab === st ? "active" : ""}`}
              onClick={() => setTab(st)}
              style={{ textTransform: "capitalize" }}
            >
              {st}
            </button>
          ))}
        </div>
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={3} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No {tab} faculty accounts.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Name</th><th>Email</th><th>Department</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>
                {items.map((u) => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>{u.department || "—"}</td>
                    <td>
                      <span className={`cz-badge ${u.faculty_status === "approved" ? "cz-badge-success" : u.faculty_status === "rejected" ? "cz-badge-danger" : "cz-badge-warning"}`}>
                        {u.faculty_status}
                      </span>
                      {u.faculty_rejection_reason && (
                        <div style={{ fontSize: "0.75rem", color: "var(--cz-text-muted)", marginTop: 2 }}>{u.faculty_rejection_reason}</div>
                      )}
                    </td>
                    <td style={{ display: "flex", gap: 8 }}>
                      {u.faculty_status !== "approved" && (
                        <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" onClick={() => approve(u)}>Approve</button>
                      )}
                      {u.faculty_status !== "rejected" && (
                        <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => setRejectTarget(u)}>Reject</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(rejectTarget)}
        title="Reject Faculty Application"
        message={rejectTarget ? `Provide a rejection reason for ${rejectTarget.full_name}. This is recorded in the audit log.` : ""}
        confirmLabel="Reject Application"
        danger
        inputLabel="Rejection Reason"
        inputPlaceholder="e.g., Unable to verify department affiliation"
        inputRequired
        onConfirm={async (reason) => {
          const u = rejectTarget;
          setRejectTarget(null);
          try {
            await apiRequest(`/api/admin/faculty-requests/${u.id}/reject`, { method: "POST", body: { reason } });
            toast.success(`Rejected ${u.full_name}.`);
            await load(tab);
          } catch (e) {
            toast.error(e.message);
          }
        }}
        onCancel={() => setRejectTarget(null)}
      />
    </div>
  );
}

export function AdminUsersPage() {
  const { user: currentUser } = useAuth();
  const toast = useToast();
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [loading, setLoading] = useState(true);
  const [suspendTarget, setSuspendTarget] = useState(null);
  const [error, setError] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    const qs = new URLSearchParams({ q, role, page: String(page), limit: "20" });
    try {
      const res = await apiRequest(`/api/admin/users?${qs}`);
      setItems(res.items || []);
      setTotal(res.total || 0);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    const t = setTimeout(load, 200);
    return () => clearTimeout(t);
  }, [q, role, page]);

  async function reinstate(u) {
    try {
      await apiRequest(`/api/admin/users/${u.id}/reinstate`, { method: "POST" });
      toast.success(`Reinstated ${u.full_name}.`);
      await load();
    } catch (e) {
      toast.error(e.message);
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / 20));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Accounts & Moderation</h1>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <input className="cz-input" style={{ flex: "1 1 260px", maxWidth: 340 }} placeholder="Search email, username, or name…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        <select aria-label="Filter by role" className="cz-select" style={{ width: 150 }} value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }}>
          <option value="">All Roles</option>
          <option value="student">Student</option>
          <option value="faculty">Faculty</option>
          <option value="admin">Admin</option>
        </select>
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={4} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No matching accounts found.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {items.map((u) => {
                  const isSelf = currentUser && u.id === currentUser.id;
                  return (
                    <tr key={u.id}>
                      <td>{u.full_name}</td>
                      <td>{u.email}</td>
                      <td>{u.role}{u.faculty_status ? ` (${u.faculty_status})` : ""}</td>
                      <td><span className={`cz-badge ${u.status === "active" ? "cz-badge-success" : "cz-badge-danger"}`}>{u.status}</span></td>
                      <td>
                        {u.status === "active" ? (
                          <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" disabled={isSelf} title={isSelf ? "You cannot suspend your own account" : "Suspend account and revoke sessions"} onClick={() => setSuspendTarget(u)}>
                            Suspend
                          </button>
                        ) : (
                          <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => reinstate(u)}>Reinstate</button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {totalPages > 1 && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 14 }}>
            <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
            <span style={{ fontSize: "0.84rem", color: "var(--cz-text-muted)" }}>Page {page} of {totalPages}</span>
            <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(suspendTarget)}
        title="Suspend Account"
        message={suspendTarget ? `Suspending "${suspendTarget.full_name}" immediately revokes all active sessions.` : ""}
        confirmLabel="Suspend User"
        danger
        inputLabel="Reason (optional)"
        inputPlaceholder="Policy violation or request"
        onConfirm={async (reason) => {
          const u = suspendTarget;
          setSuspendTarget(null);
          try {
            const res = await apiRequest(`/api/admin/users/${u.id}/suspend`, { method: "POST", body: { reason } });
            toast.success(`Suspended ${u.full_name} (${res.revoked_sessions} session(s) revoked).`);
            await load();
          } catch (e) {
            toast.error(e.message);
          }
        }}
        onCancel={() => setSuspendTarget(null)}
      />
    </div>
  );
}

export function AdminAuditPage() {
  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true);
      const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
      apiRequest(`/api/admin/audit-logs${qs}`)
        .then((d) => setItems(d.items || []))
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    }, 200);
    return () => clearTimeout(t);
  }, [q]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Audit History</h1>
      <input className="cz-input" style={{ maxWidth: 340 }} placeholder="Filter by action, role, or target…" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={4} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No audit records match.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Time</th><th>Action</th><th>Actor Role</th><th>Target</th><th>Metadata</th></tr></thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id}>
                    <td style={{ whiteSpace: "nowrap" }}>{formatDateTime(a.created_at)}</td>
                    <td><code className="cz-inline-code">{a.action}</code></td>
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
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [error, setError] = useState("");

  async function load(signal) {
    try {
      const res = await apiRequest("/api/admin/worker-health", { signal });
      setData(res);
      setError("");
    } catch (e) {
      if (e.name === "AbortError") return;
      setError(e.message);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    let active = true;
    async function tick() {
      if (!active) return;
      if (!document.hidden) {
        await load(controller.signal);
      }
      if (active && autoRefresh) {
        timer = setTimeout(tick, 5000);
      }
    }
    tick();
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [autoRefresh]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Worker Health & Queue</h1>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.85rem" }}>
            <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} />
            Auto-refresh (5s)
          </label>
          <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={load}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      {!data ? (
        <SkeletonKpis count={4} />
      ) : (
        <div className="cz-kpi-grid">
          <div className="cz-kpi-card"><div><div className="cz-kpi-label">Queued Jobs</div><div className="cz-kpi-value">{data.queued_jobs}</div></div></div>
          <div className="cz-kpi-card"><div><div className="cz-kpi-label">Processing</div><div className="cz-kpi-value">{data.processing_jobs}</div></div></div>
          <div className="cz-kpi-card"><div><div className="cz-kpi-label">Failed Jobs</div><div className="cz-kpi-value">{data.failed_jobs}</div></div></div>
          <div className="cz-kpi-card"><div><div className="cz-kpi-label">Workers Seen</div><div className="cz-kpi-value">{data.workers?.length ?? 0}</div></div></div>
        </div>
      )}
      <section className="cz-card">
        {!data?.workers?.length ? (
          <div className="cz-empty">No worker heartbeats yet. Start <code>python -m backend.worker</code>.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Worker</th><th>Status</th><th>Processed</th><th>Last Seen</th></tr></thead>
              <tbody>
                {data.workers.map((w) => (
                  <tr key={w.worker_name}>
                    <td><strong>{w.worker_name}</strong></td>
                    <td>
                      <span className={`cz-status-dot ${w.status === "online" ? "online" : "offline"}`} />
                      {w.status}
                    </td>
                    <td>{w.processed_jobs}</td>
                    <td>{formatDateTime(w.last_seen_at)}</td>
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
