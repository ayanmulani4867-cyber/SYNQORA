import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Calendar,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  Clock,
  Code2,
  Cpu,
  HardDrive,
  Server,
  ShieldCheck,
  Trophy,
  UserCheck,
  Users,
} from "lucide-react";
import { apiRequest, formatDateTime, formatRelativeTime } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { getSwrData, getSwrGen, makeSwrScope, prefetchSwr, setSwrData } from "../swrCache.js";
import ProgressRing from "../components/ProgressRing.jsx";
import { SkeletonKpis, SkeletonRows } from "../components/UiHelpers.jsx";
import heroLaptop from "../assets/hero-laptop.webp";

function KpiTile({ icon: Icon, tone, label, value, subtitle, explain }) {
  return (
    <div className="cz-kpi-card" title={explain}>
      <div className={`cz-kpi-icon ${tone}`} aria-hidden="true">
        <Icon size={20} />
      </div>
      <div style={{ minWidth: 0 }}>
        <div className="cz-kpi-label">{label}</div>
        <div className="cz-kpi-value">{value}</div>
        {subtitle && <span className="cz-kpi-sub">{subtitle}</span>}
      </div>
    </div>
  );
}

function StudentDashboard({ user, sessionMode, onOpenJoinTest }) {
  const scope = makeSwrScope(user, sessionMode);
  const path = user ? "/api/dashboard/student" : "/api/problems?limit=5";
  const initialCached = getSwrData(scope, path, 60000);
  const [data, setData] = useState(user ? initialCached : null);
  const [publicProblems, setPublicProblems] = useState(!user ? initialCached?.items || [] : []);
  const [loading, setLoading] = useState(!initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    const cached = getSwrData(scope, path, 60000);
    if (cached) {
      if (user) {
        setData(cached);
        setPublicProblems([]);
      } else {
        setPublicProblems(cached.items || []);
        setData(null);
      }
      setLoading(false);
    } else {
      setLoading(true);
      setData(null);
      setPublicProblems([]);
    }

    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    async function load() {
      setError("");
      try {
        const payload = await apiRequest(path, { signal: controller.signal });
        if (gen === getSwrGen()) {
          setSwrData(scope, path, payload);
        }
        if (active) {
          if (user) setData(payload);
          else setPublicProblems(payload.items || []);
        }
      } catch (err) {
        if (err.name === "AbortError") return;
        if (active && !cached) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [scope, path, user?.id]);

  const metrics = data?.metrics || {
    problems_solved: 0,
    total_public_problems: publicProblems.length,
    tests_attempted: 0,
    accepted_submissions: 0,
    leaderboard_rank: null,
  };
  const practiceItems = user ? data?.continue_practice || [] : publicProblems;
  const upcomingTests = data?.upcoming_tests || [];
  const activity = data?.recent_activity || [];

  return (
    <>
      <section className="cz-hero" aria-label="Welcome banner">
        <div>
          <p className="cz-hero-kicker">{user ? "Welcome back," : "Welcome to"}</p>
          <h1>{user ? user.display_name || user.username : "SYNQORA"}</h1>
          <p className="cz-hero-subtitle">
            {user
              ? "Continue your coding journey from a blank editor and build complete programs."
              : "Practice full programs from a blank editor or sign in to join a timed classroom test."}
          </p>
          <div className="cz-hero-actions">
            <Link to="/problems" className="cz-btn cz-btn-primary">
              Explore Problems <ArrowRight size={16} aria-hidden="true" />
            </Link>
            {user ? (
              <button type="button" className="cz-btn cz-btn-secondary" onClick={onOpenJoinTest}>
                Join Test
              </button>
            ) : (
              <Link to="/register" className="cz-btn cz-btn-secondary">
                Create Account
              </Link>
            )}
          </div>
        </div>
        <div className="cz-hero-media">
          <img
            src={heroLaptop}
            width={800}
            height={450}
            decoding="async"
            fetchPriority="high"
            alt="Original illustration of a laptop showing syntax-highlighted code next to a small potted plant"
            className="cz-hero-img"
          />
        </div>
      </section>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      {loading ? (
        <SkeletonKpis count={4} />
      ) : (
        <section className="cz-kpi-grid" aria-label="Summary metrics">
          <KpiTile
            icon={Code2}
            tone="blue"
            label="Problems Solved"
            value={metrics.problems_solved}
            subtitle="Distinct accepted public problems"
            explain="Counted once per distinct public problem with at least one accepted judged submission."
          />
          <KpiTile
            icon={ClipboardList}
            tone="indigo"
            label="Tests Attempted"
            value={metrics.tests_attempted}
            subtitle="Formal timed room attempts"
            explain="Total classroom exam attempts started under your verified account."
          />
          <KpiTile
            icon={CheckCircle2}
            tone="green"
            label="Accepted Submissions"
            value={metrics.accepted_submissions}
            subtitle="Judged practice runs only"
            explain="Total practice submissions passing every hidden test case."
          />
          <KpiTile
            icon={Trophy}
            tone="amber"
            label="Leaderboard Rank"
            value={metrics.leaderboard_rank ? `#${metrics.leaderboard_rank}` : "—"}
            subtitle={metrics.leaderboard_rank ? "Public practice standings" : "Solve a problem to rank"}
            explain="Based strictly on public practice solved count (private exams never affect global rank)."
          />
        </section>
      )}

      <div className="cz-grid-mid">
        <section className="cz-card" aria-label="Continue Practice">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Continue Practice</h2>
            <Link to="/problems" style={{ fontSize: "0.84rem", fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 2 }}>
              View All <ChevronRight size={15} />
            </Link>
          </div>
          {loading ? (
            <SkeletonRows count={3} />
          ) : practiceItems.length === 0 ? (
            <div className="cz-empty">
              {user
                ? "No unsolved public problems right now. Check the problem library or check back after your instructor publishes problems."
                : "No public problems are published yet. Check back soon or contact your instructor."}
            </div>
          ) : (
            <div className="cz-practice-list">
              {practiceItems.map((p) => (
                <div key={p.id} className="cz-practice-row">
                  <div className="cz-practice-left">
                    <span className="cz-code-icon" aria-hidden="true">
                      <Code2 size={16} />
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div className="cz-practice-title">{p.title}</div>
                      <div className="cz-practice-meta">
                        <span className={`cz-badge cz-badge-${p.difficulty}`}>{p.difficulty}</span>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <Clock size={12} /> {(p.time_limit_ms / 1000).toFixed(1)} s
                        </span>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <HardDrive size={12} /> {p.memory_limit_mb} MB
                        </span>
                      </div>
                    </div>
                  </div>
                  <Link
                    to={`/practice/${p.id}`}
                    className="cz-btn cz-btn-soft cz-btn-sm"
                    onMouseEnter={() => {
                      import("./PracticeWorkspace.jsx").catch(() => null);
                      const pPath = `/api/problems/${p.id}`;
                      prefetchSwr(scope, pPath, () => apiRequest(pPath), { minAgeMs: 10000 });
                    }}
                    onFocus={() => {
                      import("./PracticeWorkspace.jsx").catch(() => null);
                      const pPath = `/api/problems/${p.id}`;
                      prefetchSwr(scope, pPath, () => apiRequest(pPath), { minAgeMs: 10000 });
                    }}
                  >
                    Solve <ChevronRight size={14} />
                  </Link>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="cz-card" aria-label="Your Progress">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Your Progress</h2>
            <span className="cz-badge cz-badge-neutral">All Time</span>
          </div>
          <ProgressRing
            solved={metrics.problems_solved}
            total={metrics.total_public_problems}
            breakdown={data?.progress_by_difficulty}
          />
        </section>
      </div>

      <div className="cz-grid-bot">
        <section className="cz-card" aria-label="Upcoming Tests">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Upcoming Tests</h2>
            <Link to="/tests" style={{ fontSize: "0.84rem", fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 2 }}>
              View All <ChevronRight size={15} />
            </Link>
          </div>
          {upcomingTests.length === 0 ? (
            <div className="cz-practice-row">
              <div>
                <div className="cz-practice-title">Join a classroom test room</div>
                <p style={{ fontSize: "0.82rem", color: "var(--cz-text-muted)", marginTop: 4 }}>
                  No upcoming joined tests yet. Use the six-digit code shared by your faculty host.
                </p>
              </div>
              <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" onClick={onOpenJoinTest}>
                Join Test <ArrowRight size={14} />
              </button>
            </div>
          ) : (
            <div className="cz-practice-list">
              {upcomingTests.map((t) => (
                <div key={t.id} className="cz-practice-row">
                  <div className="cz-practice-left">
                    <span className="cz-code-icon" aria-hidden="true">
                      <ClipboardList size={16} />
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div className="cz-practice-title">
                        {t.title}{" "}
                        <span className="cz-badge cz-badge-info" style={{ marginLeft: 6 }}>
                          {t.visibility === "public" ? "Public" : "Class Test"}
                        </span>
                      </div>
                      <div className="cz-practice-meta">
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <Calendar size={12} /> {t.scheduled_start_at ? formatDateTime(t.scheduled_start_at) : t.state}
                        </span>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          <Clock size={12} /> {t.duration_minutes} Minutes
                        </span>
                      </div>
                    </div>
                  </div>
                  {t.joined ? (
                    <Link to={`/tests/${t.id}/lobby`} className="cz-btn cz-btn-primary cz-btn-sm">
                      Open Lobby <ArrowRight size={14} />
                    </Link>
                  ) : (
                    <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" onClick={onOpenJoinTest}>
                      Join Test <ArrowRight size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="cz-card" aria-label="Recent Activity">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Recent Activity</h2>
            <Link to="/submissions" style={{ fontSize: "0.84rem", fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 2 }}>
              View All <ChevronRight size={15} />
            </Link>
          </div>
          {activity.length === 0 ? (
            <div className="cz-empty">
              {user
                ? "No submissions or exam activity yet. Start solving a problem from a blank editor."
                : "Sign in to track your submissions and test attempts."}
            </div>
          ) : (
            <div className="cz-practice-list">
              {activity.map((item) => (
                <div key={item.id} className="cz-practice-row">
                  <div className="cz-practice-left">
                    <span className="cz-code-icon" aria-hidden="true">
                      {item.status === "accepted" ? <CheckCircle2 size={16} /> : <ClipboardList size={16} />}
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <div className="cz-practice-title">{item.title}</div>
                      <div className="cz-practice-meta">{item.status}</div>
                    </div>
                  </div>
                  <span style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)", whiteSpace: "nowrap" }}>
                    {formatRelativeTime(item.timestamp)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function FacultyDashboard({ user, sessionMode }) {
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/dashboard/faculty";
  const initialCached = getSwrData(scope, path, 60000);
  const [data, setData] = useState(initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    const cached = getSwrData(scope, path, 60000);
    if (cached) setData(cached);
    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    apiRequest(path, { signal: controller.signal })
      .then((res) => {
        if (gen === getSwrGen()) setSwrData(scope, path, res);
        if (active) setData(res);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && active && !cached) setError(err.message);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [scope]);

  const isPending = user.faculty_status !== "approved";
  const metrics = data?.metrics || { owned_tests: 0, owned_batches: 0, private_problems: 0, pending_evaluations: 0 };

  return (
    <>
      <section className="cz-hero">
        <div>
          <p className="cz-hero-kicker">Faculty Workspace</p>
          <h1>{user.display_name || user.username}</h1>
          <p className="cz-hero-subtitle">
            {isPending
              ? "Your email is verified, but an administrator must approve your account before you can create classroom tests or private question banks."
              : "Manage owned classroom tests, reusable student batches, private question banks, and live proctoring reviews."}
          </p>
          <div className="cz-hero-actions">
            {!isPending && (
              <>
                <Link to="/faculty/tests/new" className="cz-btn cz-btn-primary">
                  Create Test <ArrowRight size={16} />
                </Link>
                <Link to="/bank" className="cz-btn cz-btn-secondary">
                  Question Bank
                </Link>
              </>
            )}
          </div>
        </div>
        <div className="cz-hero-media">
          <img src={heroLaptop} width={800} height={450} decoding="async" fetchPriority="high" alt="Illustration of coding laptop" className="cz-hero-img" />
        </div>
      </section>

      {isPending && (
        <div className="cz-alert cz-alert-warning" role="status">
          <div>
            Faculty approval status: <strong>{user.faculty_status || "pending"}</strong>. Teaching endpoints remain locked server-side until approved by an Admin.
          </div>
        </div>
      )}
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      <section className="cz-kpi-grid">
        <KpiTile icon={ClipboardList} tone="blue" label="Owned Tests" value={metrics.owned_tests} subtitle="Draft, active, and completed" />
        <KpiTile icon={Users} tone="indigo" label="Owned Batches" value={metrics.owned_batches} subtitle="Reusable invite rosters" />
        <KpiTile icon={Code2} tone="green" label="Private Problems" value={metrics.private_problems} subtitle="Owned bank questions" />
        <KpiTile icon={Cpu} tone="amber" label="Pending Evaluations" value={metrics.pending_evaluations} subtitle="Queued or infra-pending" />
      </section>

      <div className="cz-grid-bot">
        <section className="cz-card">
          <div className="cz-card-header">
            <h2 className="cz-card-title">My Tests & Attendance</h2>
            <Link to="/faculty/tests" style={{ fontSize: "0.84rem", fontWeight: 600 }}>View All →</Link>
          </div>
          {!data?.tests?.length ? (
            <div className="cz-empty">No tests created yet.</div>
          ) : (
            <div className="cz-table-wrap">
              <table className="cz-table">
                <thead>
                  <tr>
                    <th>Test</th>
                    <th>State</th>
                    <th>Joined</th>
                    <th>Absent</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tests.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <Link to={`/faculty/tests/${t.id}`}>{t.title}</Link>
                      </td>
                      <td><span className="cz-badge cz-badge-info">{t.state}</span></td>
                      <td>{t.joined_count}</td>
                      <td>{t.absent_count === null ? "Open room (N/A)" : t.absent_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="cz-card">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Violation & Exam Events</h2>
          </div>
          {!data?.violations?.length ? (
            <div className="cz-empty">No recent exam violation events recorded.</div>
          ) : (
            <div className="cz-practice-list">
              {data.violations.map((v) => (
                <div key={v.id} className="cz-practice-row">
                  <div>
                    <div className="cz-practice-title">{v.event_type}</div>
                    <div className="cz-practice-meta">{v.detail || "Recorded event"}</div>
                  </div>
                  <span style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>{formatRelativeTime(v.created_at)}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function AdminDashboard({ user, sessionMode }) {
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/admin/overview";
  const initialCached = getSwrData(scope, path, 60000);
  const [data, setData] = useState(initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    const cached = getSwrData(scope, path, 60000);
    if (cached) setData(cached);
    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    apiRequest(path, { signal: controller.signal })
      .then((res) => {
        if (gen === getSwrGen()) setSwrData(scope, path, res);
        if (active) setData(res);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && active && !cached) setError(err.message);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [scope]);

  const m = data?.metrics || { total_users: 0, pending_faculty: 0, public_problems: 0, queued_jobs: 0, failed_jobs: 0 };

  return (
    <>
      <section className="cz-hero">
        <div>
          <p className="cz-hero-kicker">Administrator Console</p>
          <h1>{user.display_name || user.username}</h1>
          <p className="cz-hero-subtitle">
            Review faculty verification requests, govern accounts, schedule public contests, and monitor worker health.
          </p>
          <div className="cz-hero-actions">
            <Link to="/admin/approvals" className="cz-btn cz-btn-primary">
              Faculty Approvals <ArrowRight size={16} />
            </Link>
            <Link to="/bank" className="cz-btn cz-btn-secondary">
              Public Problems
            </Link>
          </div>
        </div>
        <div className="cz-hero-media">
          <img src={heroLaptop} width={800} height={450} decoding="async" fetchPriority="high" alt="Illustration of coding laptop" className="cz-hero-img" />
        </div>
      </section>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      <section className="cz-kpi-grid">
        <KpiTile icon={Users} tone="blue" label="Total Accounts" value={m.total_users} subtitle="Students, faculty, admins" />
        <KpiTile icon={UserCheck} tone="amber" label="Pending Faculty" value={m.pending_faculty} subtitle="Awaiting approval" />
        <KpiTile icon={Code2} tone="green" label="Public Problems" value={m.public_problems} subtitle="Published library items" />
        <KpiTile icon={Server} tone="indigo" label="Queued Jobs" value={m.queued_jobs} subtitle={`${m.failed_jobs} failed`} />
      </section>

      <div className="cz-grid-bot">
        <section className="cz-card">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Recent Privileged Audit Log</h2>
            <Link to="/admin/audit" style={{ fontSize: "0.84rem", fontWeight: 600 }}>Full Log →</Link>
          </div>
          {!data?.recent_audit_logs?.length ? (
            <div className="cz-empty">No audit entries yet.</div>
          ) : (
            <div className="cz-practice-list">
              {data.recent_audit_logs.map((log) => (
                <div key={log.id} className="cz-practice-row">
                  <div className="cz-practice-left">
                    <span className="cz-code-icon"><ShieldCheck size={16} /></span>
                    <div>
                      <div className="cz-practice-title">{log.action}</div>
                      <div className="cz-practice-meta">{log.target_type} · by {log.actor_role}</div>
                    </div>
                  </div>
                  <span style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>{formatRelativeTime(log.created_at)}</span>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="cz-card">
          <div className="cz-card-header">
            <h2 className="cz-card-title">Worker Heartbeats</h2>
            <Link to="/admin/health" style={{ fontSize: "0.84rem", fontWeight: 600 }}>Details →</Link>
          </div>
          {!data?.workers?.length ? (
            <div className="cz-empty">No background worker heartbeats reported yet. Run `python -m backend.worker`.</div>
          ) : (
            <div className="cz-practice-list">
              {data.workers.map((w) => (
                <div key={w.worker_name} className="cz-practice-row">
                  <div>
                    <div className="cz-practice-title">{w.worker_name}</div>
                    <div className="cz-practice-meta">Last seen {formatRelativeTime(w.last_seen_at)}</div>
                  </div>
                  <span className={`cz-badge ${w.status === "online" ? "cz-badge-success" : "cz-badge-neutral"}`}>
                    {w.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

export default function DashboardPage({ onOpenJoinTest }) {
  const { user, loading, sessionMode } = useAuth();
  if (loading) {
    return (
      <>
        <section className="cz-hero" aria-label="Loading dashboard">
          <div>
            <p className="cz-hero-kicker">Welcome to</p>
            <h1>SYNQORA</h1>
            <p className="cz-hero-subtitle">
              Practice full programs from a blank editor or sign in to join a timed classroom test.
            </p>
            <div className="cz-hero-actions">
              <Link to="/problems" className="cz-btn cz-btn-primary">
                Explore Problems <ArrowRight size={16} aria-hidden="true" />
              </Link>
            </div>
          </div>
          <div className="cz-hero-media">
            <img
              src={heroLaptop}
              width={800}
              height={450}
              decoding="async"
              fetchPriority="high"
              alt="Original illustration of a laptop showing syntax-highlighted code next to a small potted plant"
              className="cz-hero-img"
            />
          </div>
        </section>
        <SkeletonKpis count={4} />
      </>
    );
  }
  if (user?.role === "admin") return <AdminDashboard user={user} sessionMode={sessionMode} />;
  if (user?.role === "faculty") return <FacultyDashboard user={user} sessionMode={sessionMode} />;
  return <StudentDashboard user={user} sessionMode={sessionMode} onOpenJoinTest={onOpenJoinTest} />;
}
