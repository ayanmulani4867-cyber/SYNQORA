import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2, ChevronRight, Clock, Code2, HardDrive, X } from "lucide-react";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { getSwrData, getSwrGen, makeSwrScope, prefetchSwr, setSwrData } from "../swrCache.js";
import { SkeletonRows } from "../components/UiHelpers.jsx";

export default function ProblemsPage() {
  const { user, sessionMode } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const [params, setParams] = useSearchParams();
  const [inputQ, setInputQ] = useState(params.get("q") || "");
  const [q, setQ] = useState(params.get("q") || "");
  const [topic, setTopic] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [solved, setSolved] = useState("");
  const [page, setPage] = useState(1);

  const buildPath = () => {
    const qs = new URLSearchParams({ scope: "public", page: String(page), limit: "12" });
    if (q.trim()) qs.set("q", q.trim());
    if (topic) qs.set("topic", topic);
    if (difficulty) qs.set("difficulty", difficulty);
    if (solved) qs.set("solved", solved);
    return `/api/problems?${qs}`;
  };

  const initialPath = buildPath();
  const initialCached = getSwrData(scope, initialPath, 60000);
  const [res, setRes] = useState(initialCached || { items: [], total: 0, topics: [] });
  const [loading, setLoading] = useState(!initialCached);
  const [error, setError] = useState("");

  useEffect(() => {
    const paramQ = params.get("q") || "";
    setInputQ(paramQ);
    setQ(paramQ);
  }, [params]);

  // Fast 180ms debounce for typing search
  useEffect(() => {
    const timer = setTimeout(() => {
      if (inputQ !== q) {
        setQ(inputQ);
        setPage(1);
        if (inputQ.trim()) setParams({ q: inputQ.trim() }, { replace: true });
        else setParams({}, { replace: true });
      }
    }, 180);
    return () => clearTimeout(timer);
  }, [inputQ, q, setParams]);

  useEffect(() => {
    const reqPath = buildPath();
    const cached = getSwrData(scope, reqPath, 60000);
    if (cached) {
      setRes(cached);
      setLoading(false);
    } else {
      setLoading(true);
    }

    const controller = new AbortController();
    const gen = getSwrGen();
    let active = true;
    async function load() {
      setError("");
      try {
        const data = await apiRequest(reqPath, { signal: controller.signal });
        if (gen === getSwrGen()) {
          setSwrData(scope, reqPath, data);
        }
        if (active) setRes(data);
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
  }, [scope, q, topic, difficulty, solved, page]);

  const hasFilters = Boolean(inputQ.trim() || topic || difficulty || solved);
  const totalPages = Math.max(1, Math.ceil((res.total || 0) / 12));

  function clearFilters() {
    setInputQ("");
    setQ("");
    setTopic("");
    setDifficulty("");
    setSolved("");
    setPage(1);
    setParams({}, { replace: true });
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="cz-page-head">
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Problem Library</h1>
            <span className="cz-badge cz-badge-neutral">{res.total || 0} published</span>
          </div>
          <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem", marginTop: 4 }}>
            Every practice problem starts with a completely blank editor — write the full program yourself.
          </p>
        </div>
      </div>

      <section className="cz-card cz-filter-bar">
        <input
          type="search"
          aria-label="Filter problems by title or topic"
          placeholder="Search title or topic…"
          className="cz-input cz-filter-search"
          value={inputQ}
          onChange={(e) => setInputQ(e.target.value)}
        />
        <select aria-label="Filter by topic" className="cz-select cz-filter-select cz-filter-topic" value={topic} onChange={(e) => { setTopic(e.target.value); setPage(1); }}>
          <option value="">All Topics</option>
          {(res.topics || []).map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <select aria-label="Filter by difficulty" className="cz-select cz-filter-select cz-filter-diff" value={difficulty} onChange={(e) => { setDifficulty(e.target.value); setPage(1); }}>
          <option value="">All Difficulties</option>
          <option value="easy">Easy</option>
          <option value="medium">Medium</option>
          <option value="hard">Hard</option>
        </select>
        <select aria-label="Filter by solved status" className={`cz-select cz-filter-select cz-filter-status ${hasFilters ? "has-clear" : ""}`} value={solved} onChange={(e) => { setSolved(e.target.value); setPage(1); }}>
          <option value="">All Status</option>
          <option value="solved">Solved</option>
          <option value="unsolved">Unsolved</option>
        </select>
        {hasFilters && (
          <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm cz-filter-clear" onClick={clearFilters}>
            <X size={14} /> Clear
          </button>
        )}
      </section>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={4} />
        ) : res.items.length === 0 ? (
          <div className="cz-empty">
            <p>No matching public problems found.</p>
            {hasFilters && (
              <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" style={{ marginTop: 10 }} onClick={clearFilters}>
                Reset Filters
              </button>
            )}
          </div>
        ) : (
          <div className="cz-practice-list">
            {res.items.map((p) => (
              <div key={p.id} className="cz-practice-row">
                <div className="cz-practice-left">
                  <span className="cz-code-icon" aria-hidden="true">
                    {p.solved ? <CheckCircle2 size={16} color="#16a34a" /> : <Code2 size={16} />}
                  </span>
                  <div style={{ minWidth: 0 }}>
                    <div className="cz-practice-title">{p.title}</div>
                    <div className="cz-practice-meta">
                      <span className={`cz-badge cz-badge-${p.difficulty}`}>{p.difficulty}</span>
                      <span>{p.topic}</span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <Clock size={12} /> {(p.time_limit_ms / 1000).toFixed(1)} s
                      </span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <HardDrive size={12} /> {p.memory_limit_mb} MB
                      </span>
                      {p.solved && <span className="cz-badge cz-badge-success">Solved</span>}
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

        {totalPages > 1 && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 16 }}>
            <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </button>
            <span style={{ fontSize: "0.84rem", color: "var(--cz-text-muted)" }}>
              Page {page} of {totalPages}
            </span>
            <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
              Next
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
