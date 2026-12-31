import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2, ChevronRight, Clock, Code2, HardDrive } from "lucide-react";
import { apiRequest } from "../api.js";

export default function ProblemsPage() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [topic, setTopic] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [solved, setSolved] = useState("");
  const [page, setPage] = useState(1);
  const [res, setRes] = useState({ items: [], total: 0, topics: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setQ(params.get("q") || "");
  }, [params]);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError("");
      const qs = new URLSearchParams({ scope: "public", page: String(page), limit: "12" });
      if (q.trim()) qs.set("q", q.trim());
      if (topic) qs.set("topic", topic);
      if (difficulty) qs.set("difficulty", difficulty);
      if (solved) qs.set("solved", solved);
      try {
        const data = await apiRequest(`/api/problems?${qs}`);
        if (active) setRes(data);
      } catch (err) {
        if (active) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [q, topic, difficulty, solved, page]);

  const totalPages = Math.max(1, Math.ceil((res.total || 0) / 12));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Problem Library</h1>
        <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem", marginTop: 4 }}>
          Every practice problem starts with a completely blank editor — write the full program yourself.
        </p>
      </div>

      <section className="cz-card" style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
        <input
          type="search"
          aria-label="Filter problems by title or topic"
          placeholder="Search title or topic…"
          className="cz-input"
          style={{ flex: "1 1 200px" }}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(1);
            if (e.target.value) setParams({ q: e.target.value });
            else setParams({});
          }}
        />
        <select aria-label="Filter by topic" className="cz-select" style={{ width: 160 }} value={topic} onChange={(e) => { setTopic(e.target.value); setPage(1); }}>
          <option value="">All Topics</option>
          {(res.topics || []).map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <select aria-label="Filter by difficulty" className="cz-select" style={{ width: 150 }} value={difficulty} onChange={(e) => { setDifficulty(e.target.value); setPage(1); }}>
          <option value="">All Difficulties</option>
          <option value="easy">Easy</option>
          <option value="medium">Medium</option>
          <option value="hard">Hard</option>
        </select>
        <select aria-label="Filter by solved status" className="cz-select" style={{ width: 140 }} value={solved} onChange={(e) => { setSolved(e.target.value); setPage(1); }}>
          <option value="">All Status</option>
          <option value="solved">Solved</option>
          <option value="unsolved">Unsolved</option>
        </select>
      </section>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      <section className="cz-card">
        {loading ? (
          <div className="cz-empty">Loading problems…</div>
        ) : res.items.length === 0 ? (
          <div className="cz-empty">No matching public problems found.</div>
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
                <Link to={`/practice/${p.id}`} className="cz-btn cz-btn-soft cz-btn-sm">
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
