import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  Ban,
  Copy,
  Download,
  Eye,
  Lock,
  Play,
  Plus,
  RefreshCw,
  Unlock,
  UserCheck,
  Users,
  UserX,
  X,
} from "lucide-react";
import { apiRequest, formatDateTime, formatRelativeTime } from "../api.js";
import { ConfirmModal, SkeletonRows, useToast } from "../components/UiHelpers.jsx";

export function FacultyTestsPage() {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    apiRequest("/api/tests?scope=managed")
      .then((d) => setItems(d.items || []))
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const filtered = items.filter((t) =>
    !filter.trim() || t.title.toLowerCase().includes(filter.trim().toLowerCase())
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>My Tests</h1>
          <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem" }}>Create rooms, share six-digit join codes, monitor live attempts, and export reports.</p>
        </div>
        <Link to="/faculty/tests/new" className="cz-btn cz-btn-primary"><Plus size={16} /> Create Test</Link>
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      {items.length > 0 && (
        <input
          type="search"
          className="cz-input"
          placeholder="Filter tests by title…"
          aria-label="Filter tests by title"
          style={{ maxWidth: 320 }}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      )}
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={3} />
        ) : filtered.length === 0 ? (
          <div className="cz-empty">
            <p>{items.length === 0 ? "No tests created yet." : "No tests match that filter."}</p>
            {items.length === 0 && (
              <Link to="/faculty/tests/new" className="cz-btn cz-btn-primary cz-btn-sm" style={{ marginTop: 10 }}>
                Create First Test
              </Link>
            )}
          </div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Title</th><th>State</th><th>Join Code</th><th>Joined / Limit</th><th>Duration</th><th>Scoring</th><th>Action</th></tr></thead>
              <tbody>
                {filtered.map((t) => (
                  <tr key={t.id}>
                    <td><strong>{t.title}</strong></td>
                    <td><span className={`cz-badge ${t.state === "running" ? "cz-badge-success" : t.state === "cancelled" ? "cz-badge-danger" : "cz-badge-info"}`}>{t.state}</span></td>
                    <td style={{ fontFamily: "var(--cz-font-mono)", fontWeight: 700 }}>{t.active_join_code || "—"}</td>
                    <td>{t.joined_count} / {t.seat_limit}</td>
                    <td>{t.duration_minutes} min</td>
                    <td>{t.scoring_mode}</td>
                    <td><Link to={`/faculty/tests/${t.id}`} className="cz-btn cz-btn-soft cz-btn-sm">Manage</Link></td>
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

export function CreateTestPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [problems, setProblems] = useState([]);
  const [batches, setBatches] = useState([]);
  const [selected, setSelected] = useState({});
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState({
    title: "",
    description: "",
    duration_minutes: 30,
    seat_limit: 60,
    scoring_mode: "partial",
    result_visibility: "private",
    public_ranking_enabled: false,
    allow_late_entry: false,
    require_prn: false,
    require_roll_number: false,
    batch_id: "",
    scheduled_start_at: "",
    publish_now: true,
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      apiRequest("/api/problems?scope=bank&limit=50"),
      apiRequest("/api/batches"),
    ])
      .then(([p, b]) => {
        setProblems(p.items || []);
        setBatches(b.items || []);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    const questions = Object.entries(selected)
      .filter(([, cfg]) => cfg.checked)
      .map(([problem_id, cfg]) => ({ problem_id, marks: Number(cfg.marks || 10) }));
    if (questions.length === 0) {
      setError("Select at least one problem with hidden test cases.");
      return;
    }
    setBusy(true);
    try {
      const payload = {
        ...form,
        batch_id: form.batch_id || null,
        scheduled_start_at: form.scheduled_start_at ? new Date(form.scheduled_start_at).toISOString() : null,
        questions,
      };
      const res = await apiRequest("/api/tests", { method: "POST", body: payload });
      toast.success(`Test room "${res.test.title}" created.`);
      navigate(`/faculty/tests/${res.test.id}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Create Test Room</h1>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <form className="cz-card cz-form-grid" onSubmit={onSubmit}>
        <div className="cz-field">
          <label htmlFor="ct-title">Test Title</label>
          <input id="ct-title" className="cz-input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
        </div>
        <div className="cz-field">
          <label htmlFor="ct-desc">Instructions</label>
          <textarea id="ct-desc" rows={2} className="cz-textarea" style={{ fontFamily: "var(--cz-font-sans)" }} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 12 }}>
          <div className="cz-field">
            <label htmlFor="ct-dur">Duration (min)</label>
            <input id="ct-dur" type="number" min={1} max={360} className="cz-input" value={form.duration_minutes} onChange={(e) => setForm({ ...form, duration_minutes: Number(e.target.value) })} />
          </div>
          <div className="cz-field">
            <label htmlFor="ct-seats">Seat Limit</label>
            <input id="ct-seats" type="number" min={1} max={500} className="cz-input" value={form.seat_limit} onChange={(e) => setForm({ ...form, seat_limit: Number(e.target.value) })} />
          </div>
          <div className="cz-field">
            <label htmlFor="ct-score">Scoring Mode</label>
            <select id="ct-score" className="cz-select" value={form.scoring_mode} onChange={(e) => setForm({ ...form, scoring_mode: e.target.value })}>
              <option value="partial">Partial (marks × passed/total)</option>
              <option value="full">Full-only (all cases pass)</option>
            </select>
          </div>
          <div className="cz-field">
            <label htmlFor="ct-batch">Restrict to Batch</label>
            <select id="ct-batch" className="cz-select" value={form.batch_id} onChange={(e) => setForm({ ...form, batch_id: e.target.value })}>
              <option value="">Open room (any verified user)</option>
              {batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
          </div>
          <div className="cz-field">
            <label htmlFor="ct-sched">Scheduled Start (optional)</label>
            <input id="ct-sched" type="datetime-local" className="cz-input" value={form.scheduled_start_at} onChange={(e) => setForm({ ...form, scheduled_start_at: e.target.value })} />
          </div>
          <div className="cz-field">
            <label htmlFor="ct-res-vis">Result Visibility</label>
            <select id="ct-res-vis" className="cz-select" value={form.result_visibility} onChange={(e) => setForm({ ...form, result_visibility: e.target.value })}>
              <option value="private">Private (released manually)</option>
              <option value="released">Personal score on release</option>
              <option value="public">Public test standings</option>
            </select>
          </div>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 18, fontSize: "0.875rem" }}>
          <label><input type="checkbox" checked={form.require_prn} onChange={(e) => setForm({ ...form, require_prn: e.target.checked })} /> Require PRN</label>
          <label><input type="checkbox" checked={form.require_roll_number} onChange={(e) => setForm({ ...form, require_roll_number: e.target.checked })} /> Require Roll Number</label>
          <label><input type="checkbox" checked={form.allow_late_entry} onChange={(e) => setForm({ ...form, allow_late_entry: e.target.checked })} /> Allow late entry (remaining time only)</label>
          <label><input type="checkbox" checked={form.public_ranking_enabled} onChange={(e) => setForm({ ...form, public_ranking_enabled: e.target.checked })} /> Public ranking on release</label>
          <label><input type="checkbox" checked={form.publish_now} onChange={(e) => setForm({ ...form, publish_now: e.target.checked })} /> Publish room & generate 6-digit code immediately</label>
        </div>

        <div>
          <strong style={{ display: "block", marginBottom: 8 }}>Select Problems (pinned to current immutable version)</strong>
          {loading ? (
            <SkeletonRows count={2} />
          ) : problems.length === 0 ? (
            <div className="cz-alert cz-alert-info">
              <div>No problems available yet. <Link to="/bank">Create a problem with hidden cases in Question Bank →</Link></div>
            </div>
          ) : (
            <div className="cz-practice-list">
              {problems.map((p) => {
                const cfg = selected[p.id] || { checked: false, marks: 20 };
                return (
                  <div key={p.id} className="cz-practice-row">
                    <label style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <input type="checkbox" checked={cfg.checked} onChange={(e) => setSelected({ ...selected, [p.id]: { ...cfg, checked: e.target.checked } })} />
                      <span><strong>{p.title}</strong> (v{p.latest_version} · {p.hidden_case_count} hidden cases)</span>
                    </label>
                    {cfg.checked && (
                      <input type="number" min={1} max={1000} aria-label={`Marks for ${p.title}`} className="cz-input" style={{ width: 90 }} value={cfg.marks} onChange={(e) => setSelected({ ...selected, [p.id]: { ...cfg, marks: e.target.value } })} />
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
          <Link to="/faculty/tests" className="cz-btn cz-btn-secondary">Cancel</Link>
          <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>{busy ? "Creating…" : "Create Test"}</button>
        </div>
      </form>
    </div>
  );
}

export function FacultyTestControlPage() {
  const { id } = useParams();
  const toast = useToast();
  const [test, setTest] = useState(null);
  const [roster, setRoster] = useState([]);
  const [monitor, setMonitor] = useState(null);
  const [results, setResults] = useState(null);
  const [drilldown, setDrilldown] = useState(null);
  const [replaceTarget, setReplaceTarget] = useState(null);
  const [cancelModal, setCancelModal] = useState(false);
  const [removeTarget, setRemoveTarget] = useState(null);
  const [busyAction, setBusyAction] = useState(false);
  const [error, setError] = useState("");

  const refreshInFlightRef = useRef(false);
  const testStateRef = useRef("");

  async function refresh(signal) {
    if (refreshInFlightRef.current) return;
    refreshInFlightRef.current = true;
    try {
      const [td, rd, md, resData] = await Promise.all([
        apiRequest(`/api/tests/${id}`, { signal }),
        apiRequest(`/api/tests/${id}/roster`, { signal }),
        apiRequest(`/api/tests/${id}/monitor`, { signal }),
        apiRequest(`/api/tests/${id}/results`, { signal }).catch(() => null),
      ]);
      setTest(td.test);
      testStateRef.current = td.test?.state || "";
      setRoster(rd.roster || []);
      setMonitor(md);
      if (resData) {
        setResults({
          ...resData.result,
          _stale_snapshot: Boolean(resData.stale_snapshot),
        });
      }
      setError("");
    } catch (e) {
      if (e.name === "AbortError") return;
      setError(e.message);
    } finally {
      refreshInFlightRef.current = false;
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    let timer;
    let active = true;
    async function tick() {
      if (!active) return;
      if (!document.hidden) {
        await refresh(controller.signal);
      }
      if (!active) return;
      const done = ["completed", "cancelled"].includes(testStateRef.current);
      timer = setTimeout(tick, done ? 25000 : 5000);
    }
    tick();
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [id]);

  useEffect(() => {
    function onKey(e) {
      if (e.key === "Escape") setDrilldown(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function action(path, method = "POST", body = undefined, label = "Updated") {
    setError("");
    setBusyAction(true);
    try {
      await apiRequest(path, { method, body });
      toast.success(label);
      await refresh();
    } catch (e) {
      setError(e.message);
      toast.error(e.message);
    } finally {
      setBusyAction(false);
    }
  }

  async function copyCode(code) {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      toast.success(`Copied join code ${code}`);
    } catch {
      toast.warning("Copy blocked by browser.");
    }
  }

  async function inspectSource(attemptId) {
    try {
      const res = await apiRequest(`/api/tests/${id}/attempts/${attemptId}/source`);
      setDrilldown(res.attempt);
    } catch (e) {
      toast.error(e.message);
    }
  }

  if (!test) {
    return (
      <div className="cz-card">
        {error ? <div className="cz-alert cz-alert-error">{error}</div> : <SkeletonRows count={4} />}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>{test.title}</h1>
          <div style={{ display: "flex", gap: 8, marginTop: 6, flexWrap: "wrap", alignItems: "center" }}>
            <span className={`cz-badge ${test.state === "running" ? "cz-badge-success" : test.state === "cancelled" ? "cz-badge-danger" : "cz-badge-info"}`}>{test.state}</span>
            <span className="cz-badge cz-badge-neutral">{test.duration_minutes} min</span>
            <span className="cz-badge cz-badge-neutral">Scoring: {test.scoring_mode}</span>
            <span className="cz-badge cz-badge-warning">Strict mode ON</span>
            <span style={{ fontSize: "0.75rem", color: "var(--cz-text-muted)" }}>
              <span className="cz-status-dot online" /> Live sync
            </span>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {test.state === "draft" && (
            <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" disabled={busyAction} onClick={() => action(`/api/tests/${id}/publish`, "POST", undefined, "Test published & code generated.")}>Publish & Issue Code</button>
          )}
          {["waiting", "running"].includes(test.state) && (
            <>
              <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={busyAction} onClick={() => action(`/api/tests/${id}/rotate-code`, "POST", undefined, "Join code rotated.")}>
                <RefreshCw size={14} /> Rotate Code
              </button>
              <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={busyAction} onClick={() => action(`/api/tests/${id}/${test.locked ? "unlock" : "lock"}`, "POST", undefined, test.locked ? "Room unlocked." : "Room locked.")}>
                {test.locked ? <><Unlock size={14} /> Unlock</> : <><Lock size={14} /> Lock</>}
              </button>
            </>
          )}
          {test.state === "waiting" && (
            <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" disabled={busyAction} onClick={() => action(`/api/tests/${id}/start`, "POST", undefined, "Exam started for all participants.")}>
              <Play size={14} /> Start Exam
            </button>
          )}
          <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" disabled={busyAction} onClick={() => action(`/api/tests/${id}/results`, "POST", { release_to_students: true }, "Immutable result version published & released.")}>
            Publish Results
          </button>
          {["draft", "waiting", "running"].includes(test.state) && (
            <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" disabled={busyAction} onClick={() => setCancelModal(true)}>
              <Ban size={14} /> Cancel Test
            </button>
          )}
        </div>
      </div>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      <div className="cz-kpi-grid">
        <div className="cz-kpi-card">
          <div style={{ width: "100%" }}>
            <div className="cz-kpi-label">6-Digit Join Code</div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <div className="cz-kpi-value" style={{ fontFamily: "var(--cz-font-mono)", color: "var(--cz-primary)" }}>
                {test.active_join_code || (test.locked ? "LOCKED" : "—")}
              </div>
              {test.active_join_code && (
                <button type="button" className="cz-icon-btn" aria-label="Copy join code" onClick={() => copyCode(test.active_join_code)}>
                  <Copy size={16} />
                </button>
              )}
            </div>
            <span className="cz-kpi-sub">{test.join_code_expires_at ? `Expires ${formatDateTime(test.join_code_expires_at)}` : "Inactive"}</span>
          </div>
        </div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Joined / Capacity</div><div className="cz-kpi-value">{test.joined_count} / {test.seat_limit}</div><span className="cz-kpi-sub">Atomic seat guard</span></div></div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Attempted / Submitted</div><div className="cz-kpi-value">{monitor?.attempted_count ?? 0} / {monitor?.submitted_count ?? 0}</div><span className="cz-kpi-sub">{monitor?.flagged_count ?? 0} disconnect flagged</span></div></div>
        <div className="cz-kpi-card"><div><div className="cz-kpi-label">Server Remaining</div><div className="cz-kpi-value">{monitor?.remaining_seconds != null && test.state === "running" ? `${Math.floor(monitor.remaining_seconds / 60)}m ${monitor.remaining_seconds % 60}s` : "—"}</div><span className="cz-kpi-sub">Authoritative UTC clock</span></div></div>
      </div>

      <section className="cz-card">
        <h2 className="cz-card-title" style={{ marginBottom: 12 }}>Roster ({roster.length})</h2>
        {roster.length === 0 ? <div className="cz-empty">No students have joined yet. Share the 6-digit code above.</div> : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Name</th><th>Email</th><th>Roll</th><th>Status</th><th>Rules</th><th>Action</th></tr></thead>
              <tbody>
                {roster.map((m) => (
                  <tr key={m.user_id}>
                    <td>{m.full_name}</td>
                    <td>{m.email}</td>
                    <td>{m.roll_number || "—"}</td>
                    <td><span className={`cz-badge ${m.status === "active" ? "cz-badge-success" : "cz-badge-danger"}`}>{m.status}</span></td>
                    <td>{m.rules_accepted ? "Accepted" : "Pending"}</td>
                    <td>
                      {m.status === "active" ? (
                        <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => setRemoveTarget(m)}><UserX size={13} /> Remove</button>
                      ) : (
                        <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => action(`/api/tests/${id}/members/${m.user_id}/approve`, "POST", undefined, "Member re-approved.")}><UserCheck size={13} /> Approve Rejoin</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="cz-card">
        <div className="cz-card-header" style={{ flexWrap: "wrap" }}>
          <h2 className="cz-card-title">Results & Exports {results?.result_version ? `(v${results.result_version})` : "(Live Preview)"}</h2>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <a className="cz-btn cz-btn-secondary cz-btn-sm" href={`/api/tests/${id}/results/export?format=csv`}><Download size={13} /> CSV</a>
            <a className="cz-btn cz-btn-secondary cz-btn-sm" href={`/api/tests/${id}/results/export?format=xlsx`}><Download size={13} /> XLSX</a>
            <a className="cz-btn cz-btn-secondary cz-btn-sm" href={`/api/tests/${id}/results/export?format=pdf`}><Download size={13} /> PDF</a>
          </div>
        </div>
        {results?._stale_snapshot && (
          <div className="cz-alert cz-alert-success" style={{ marginBottom: 12 }}>
            <div>
              Background grading has completed for previously pending submission(s). Click <strong>Publish Results</strong> above to save an updated result version with the latest scores.
            </div>
          </div>
        )}
        {!results?._stale_snapshot && results?.pending_infra_count > 0 && (
          <div className="cz-alert cz-alert-warning" style={{ marginBottom: 12 }}>
            <div>
              {results.pending_infra_count} submission(s) were queued or encountered a runner error when this snapshot was saved. Refresh shortly and click <strong>Publish Results</strong> once grading finishes.
            </div>
          </div>
        )}
        {!results?.rows?.length ? (
          <div className="cz-empty">No attempts recorded yet.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Rank</th><th>Roll</th><th>Name</th><th>Score</th><th>Elapsed</th><th>Status</th><th>Reason</th><th>Actions</th></tr></thead>
              <tbody>
                {results.rows.map((r) => (
                  <tr key={r.attempt_id}>
                    <td><strong>#{r.rank}</strong></td>
                    <td>{r.roll_number || "—"}</td>
                    <td>{r.name}</td>
                    <td><strong>{r.total_score} / {r.max_marks}</strong> {r.pending_infra_error && <span className="cz-badge cz-badge-warning">Infra Pending</span>}</td>
                    <td>{r.elapsed_server_seconds} s</td>
                    <td>{r.completion_status}</td>
                    <td>{r.finalize_reason}</td>
                    <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={() => inspectSource(r.attempt_id)}><Eye size={13} /> Source</button>
                      {test.state === "running" && r.completion_status !== "active" && (
                        <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => setReplaceTarget(r)}>Grant Replacement</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {drilldown && (
        <div
          className="cz-modal-overlay"
          role="dialog"
          aria-modal="true"
          onClick={(e) => e.target === e.currentTarget && setDrilldown(null)}
        >
          <div className="cz-modal cz-modal-anim" style={{ maxWidth: 680, maxHeight: "85vh", overflowY: "auto" }}>
            <div className="cz-card-header">
              <h3 className="cz-card-title">Submitted Source — {drilldown.student_name}</h3>
              <button type="button" className="cz-icon-btn" aria-label="Close" onClick={() => setDrilldown(null)}><X size={18} /></button>
            </div>
            <p style={{ fontSize: "0.84rem", color: "var(--cz-text-muted)", marginBottom: 12 }}>
              Reason: {drilldown.finalize_reason || drilldown.state} · Ambiguous blur events: {drilldown.blur_count}
            </p>
            {(drilldown.answers || []).map((a) => (
              <div key={a.problem_id} style={{ marginBottom: 14 }}>
                <strong>{a.title} ({a.language || "—"}) — {a.verdict} ({a.passed_count}/{a.total_count})</strong>
                <pre className="cz-sample-box">{a.source || "(blank / unanswered)"}</pre>
              </div>
            ))}
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(removeTarget)}
        title="Remove Participant"
        message={removeTarget ? `Remove "${removeTarget.full_name}" from this test room? They will not be able to rejoin without host approval.` : ""}
        confirmLabel="Remove"
        danger
        busy={busyAction}
        onConfirm={async () => {
          const target = removeTarget;
          setRemoveTarget(null);
          await action(`/api/tests/${id}/members/${target.user_id}/remove`, "POST", undefined, "Participant removed.");
        }}
        onCancel={() => setRemoveTarget(null)}
      />

      <ConfirmModal
        open={Boolean(replaceTarget)}
        title="Authorize Replacement Attempt"
        message={replaceTarget ? `Grant a new attempt to "${replaceTarget.name}" after reviewing their previous finalization (${replaceTarget.finalize_reason}). This action is recorded in the audit log.` : ""}
        confirmLabel="Grant Replacement"
        inputLabel="Review Reason"
        inputPlaceholder="e.g., Confirmed lab browser crash"
        inputRequired
        minInputLength={5}
        busy={busyAction}
        onConfirm={async (reason) => {
          const target = replaceTarget;
          setReplaceTarget(null);
          await action(`/api/tests/${id}/attempts/${target.attempt_id}/grant-replacement`, "POST", { reason }, "Replacement attempt authorized.");
        }}
        onCancel={() => setReplaceTarget(null)}
      />

      <ConfirmModal
        open={cancelModal}
        title="Cancel Test Room"
        message="Cancelling stops the exam immediately, locks the room, and finalizes any open attempts."
        confirmLabel="Cancel Test"
        danger
        busy={busyAction}
        onConfirm={async () => {
          setCancelModal(false);
          await action(`/api/tests/${id}/cancel`, "POST", undefined, "Test room cancelled.");
        }}
        onCancel={() => setCancelModal(false)}
      />

      {monitor?.recent_events?.length > 0 && (
        <section className="cz-card">
          <h2 className="cz-card-title" style={{ marginBottom: 12 }}>Recent Exam Events</h2>
          <div className="cz-practice-list">
            {monitor.recent_events.slice(0, 12).map((ev) => (
              <div key={ev.id} className="cz-practice-row">
                <div><strong>{ev.event_type}</strong> <span style={{ color: "var(--cz-text-muted)", fontSize: "0.82rem" }}>{ev.detail}</span></div>
                <span style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>{formatRelativeTime(ev.created_at)}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export function FacultyBatchesPage() {
  const toast = useToast();
  const [batches, setBatches] = useState([]);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [rosterModal, setRosterModal] = useState(null);
  const [memberIdent, setMemberIdent] = useState("");
  const [addingMember, setAddingMember] = useState(false);
  const [rosterError, setRosterError] = useState("");
  const [error, setError] = useState("");

  async function load() {
    setLoading(true);
    try {
      const res = await apiRequest("/api/batches");
      setBatches(res.items || []);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, []);

  async function create(e) {
    e.preventDefault();
    setError("");
    try {
      const res = await apiRequest("/api/batches", { method: "POST", body: { name, description } });
      setName("");
      setDescription("");
      toast.success(`Created batch "${res.batch.name}".`);
      await load();
    } catch (err) {
      setError(err.message);
    }
  }

  async function openRoster(batchId) {
    setRosterError("");
    try {
      const res = await apiRequest(`/api/batches/${batchId}`);
      setRosterModal(res);
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function rotateCode(batchId) {
    try {
      await apiRequest(`/api/batches/${batchId}/rotate-code`, { method: "POST" });
      toast.success("Batch invite code rotated.");
      await load();
    } catch (e) {
      toast.error(e.message);
    }
  }

  async function addMember(e) {
    e.preventDefault();
    if (!rosterModal) return;
    const ident = memberIdent.trim();
    if (!ident) return;
    setRosterError("");
    setAddingMember(true);
    try {
      const res = await apiRequest(`/api/batches/${rosterModal.batch.id}/members`, {
        method: "POST",
        body: { identifier: ident },
      });
      setMemberIdent("");
      if (res.already_member) {
        toast.info(`${res.member?.full_name || ident} is already active in this batch.`);
      } else if (res.restored) {
        toast.success(`Re-added ${res.member?.full_name || ident} to batch.`);
      } else {
        toast.success(`Added ${res.member?.full_name || ident} to batch.`);
      }
      await openRoster(rosterModal.batch.id);
      await load();
    } catch (err) {
      setRosterError(err.message);
    } finally {
      setAddingMember(false);
    }
  }

  async function removeMember(batchId, userId) {
    setRosterError("");
    try {
      await apiRequest(`/api/batches/${batchId}/members/${userId}`, { method: "DELETE" });
      toast.success("Member removed from batch.");
      await openRoster(batchId);
      await load();
    } catch (e) {
      setRosterError(e.message);
      toast.error(e.message);
    }
  }

  async function restoreMember(batchId, userId) {
    setRosterError("");
    try {
      await apiRequest(`/api/batches/${batchId}/members/${userId}/restore`, { method: "POST" });
      toast.success("Member re-added to batch.");
      await openRoster(batchId);
      await load();
    } catch (e) {
      setRosterError(e.message);
      toast.error(e.message);
    }
  }

  async function copyInvite(code) {
    try {
      await navigator.clipboard.writeText(code);
      toast.success(`Copied ${code}`);
    } catch {
      toast.warning("Copy blocked by browser.");
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>My Batches</h1>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      <form className="cz-card cz-form-grid" onSubmit={create} style={{ maxWidth: 640 }}>
        <div className="cz-field"><label htmlFor="b-name">Batch Name</label><input id="b-name" className="cz-input" value={name} onChange={(e) => setName(e.target.value)} required /></div>
        <div className="cz-field"><label htmlFor="b-desc">Description</label><input id="b-desc" className="cz-input" value={description} onChange={(e) => setDescription(e.target.value)} /></div>
        <button type="submit" className="cz-btn cz-btn-primary" style={{ justifySelf: "start" }}>Create Reusable Batch</button>
      </form>
      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={2} />
        ) : batches.length === 0 ? (
          <div className="cz-empty">No batches created yet.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead><tr><th>Batch</th><th>Invite Code</th><th>Members</th><th>Actions</th></tr></thead>
              <tbody>
                {batches.map((b) => (
                  <tr key={b.id}>
                    <td><strong>{b.name}</strong><div style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>{b.description}</div></td>
                    <td>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        <span style={{ fontFamily: "var(--cz-font-mono)", fontWeight: 700 }}>{b.invite_code}</span>
                        <button type="button" className="cz-icon-btn" aria-label={`Copy invite code for ${b.name}`} onClick={() => copyInvite(b.invite_code)}>
                          <Copy size={14} />
                        </button>
                      </div>
                    </td>
                    <td>{b.member_count}</td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => openRoster(b.id)}>
                          <Users size={13} /> Roster
                        </button>
                        <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={() => rotateCode(b.id)}>
                          <RefreshCw size={13} /> Rotate Code
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {rosterModal && (
        <div
          className="cz-modal-overlay"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setRosterModal(null);
              setMemberIdent("");
              setRosterError("");
            }
          }}
        >
          <div className="cz-modal cz-modal-anim" style={{ maxWidth: 680, maxHeight: "85vh", overflowY: "auto" }}>
            <div className="cz-card-header">
              <h2 className="cz-card-title">Batch Roster — {rosterModal.batch.name}</h2>
              <button
                type="button"
                className="cz-icon-btn"
                aria-label="Close"
                onClick={() => {
                  setRosterModal(null);
                  setMemberIdent("");
                  setRosterError("");
                }}
              >
                <X size={18} />
              </button>
            </div>

            <form
              onSubmit={addMember}
              style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 14 }}
            >
              <div className="cz-field" style={{ flex: "1 1 240px" }}>
                <label htmlFor="batch-add-student">Add or Re-add Student (email or username)</label>
                <input
                  id="batch-add-student"
                  className="cz-input"
                  placeholder="student@example.com or username"
                  value={memberIdent}
                  onChange={(e) => setMemberIdent(e.target.value)}
                  required
                />
              </div>
              <button type="submit" className="cz-btn cz-btn-primary cz-btn-sm" disabled={addingMember} style={{ minHeight: 38 }}>
                <UserCheck size={14} /> {addingMember ? "Adding…" : "Add Student"}
              </button>
            </form>

            {rosterError && <div className="cz-alert cz-alert-error" role="alert" style={{ marginBottom: 12 }}>{rosterError}</div>}

            {!rosterModal.members?.length ? (
              <div className="cz-empty">No enrolled members yet. Share invite code <code>{rosterModal.batch.invite_code}</code> or add a student above.</div>
            ) : (
              <div className="cz-table-wrap">
                <table className="cz-table">
                  <thead><tr><th>Name</th><th>Email</th><th>Status</th><th>Action</th></tr></thead>
                  <tbody>
                    {rosterModal.members.map((m) => (
                      <tr key={m.user_id}>
                        <td>{m.full_name}</td>
                        <td>{m.email}</td>
                        <td><span className={`cz-badge ${m.status === "active" ? "cz-badge-success" : "cz-badge-danger"}`}>{m.status}</span></td>
                        <td>
                          {m.status === "active" ? (
                            <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => removeMember(rosterModal.batch.id, m.user_id)}>
                              Remove
                            </button>
                          ) : (
                            <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => restoreMember(rosterModal.batch.id, m.user_id)}>
                              <UserCheck size={13} /> Re-add
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
