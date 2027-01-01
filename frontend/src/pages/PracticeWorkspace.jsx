import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertCircle, ArrowLeft, Check, CheckCircle2, Copy, Play, RotateCcw, Save, Send } from "lucide-react";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ConfirmModal, InlineCodeText, SkeletonRows, useToast } from "../components/UiHelpers.jsx";

const MonacoEditor = lazy(() => import("@monaco-editor/react"));

const LANG_LABELS = {
  python: "Python 3",
  c: "C",
  cpp: "C++",
  java: "Java",
};

const MONACO_LANG_MAP = {
  python: "python",
  c: "c",
  cpp: "cpp",
  java: "java",
};

export default function PracticeWorkspace() {
  const { id } = useParams();
  const { user, runnerConfigured } = useAuth();
  const toast = useToast();
  const [problem, setProblem] = useState(null);
  const [language, setLanguage] = useState("python");
  // Blank start guarantee: ALWAYS empty string initially (zero source characters).
  const [source, setSource] = useState("");
  const [revision, setRevision] = useState(0);
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | retry
  const [stdin, setStdin] = useState("");
  const [consoleOut, setConsoleOut] = useState(null);
  const [subResult, setSubResult] = useState(null);
  const [usePlainEditor, setUsePlainEditor] = useState(false);
  const [splitPct, setSplitPct] = useState(44);
  const [busyAction, setBusyAction] = useState("");
  const [clearModalOpen, setClearModalOpen] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState(-1);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const saveTimerRef = useRef(null);
  const revRef = useRef(0);
  const sourceRef = useRef("");
  const ctxRef = useRef({ id, language });
  revRef.current = revision;
  sourceRef.current = source;
  ctxRef.current = { id, language };

  // Load problem metadata (public fields only — never hidden tests).
  useEffect(() => {
    let active = true;
    async function loadProb() {
      setLoading(true);
      setError("");
      try {
        const res = await apiRequest(`/api/problems/${id}`);
        if (!active) return;
        const p = res.problem;
        setProblem(p);
        if (p.allowed_languages?.length && !p.allowed_languages.includes(language)) {
          setLanguage(p.allowed_languages[0]);
        }
        if (p.sample_cases?.[0]?.input) {
          setStdin(p.sample_cases[0].input);
        }
      } catch (err) {
        if (active) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    loadProb();
    return () => {
      active = false;
    };
  }, [id]);

  // Cancel any pending debounced save immediately on problem/language switch so drafts never cross-contaminate.
  useEffect(() => {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    let active = true;
    async function loadDraft() {
      setSource("");
      setRevision(0);
      setSaveState("idle");
      if (!user) return;
      try {
        const res = await apiRequest(
          `/api/drafts?context_type=practice&context_id=global&problem_id=${id}&language=${language}`
        );
        if (!active) return;
        setSource(res.draft.source || "");
        setRevision(res.draft.revision || 0);
        setSaveState(res.draft.revision > 0 ? "saved" : "idle");
      } catch {
        if (active) setSaveState("idle");
      }
    }
    loadDraft();
    return () => {
      active = false;
      if (saveTimerRef.current) {
        clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
      }
    };
  }, [id, language, user]);

  const persistDraft = useCallback(
    async (text, baseRev, targetId = ctxRef.current.id, targetLang = ctxRef.current.language) => {
      if (!user) return;
      setSaveState("saving");
      try {
        const res = await apiRequest("/api/drafts", {
          method: "PUT",
          body: {
            context_type: "practice",
            context_id: "global",
            problem_id: targetId,
            language: targetLang,
            source: text,
            base_revision: baseRev,
          },
        });
        // Ignore stale response if user switched language/problem mid-flight.
        if (ctxRef.current.id !== targetId || ctxRef.current.language !== targetLang) return;
        setRevision(res.draft.revision);
        setSaveState("saved");
      } catch (err) {
        if (ctxRef.current.id !== targetId || ctxRef.current.language !== targetLang) return;
        if (err.code === "stale_revision" && err.data?.current_revision !== undefined) {
          setRevision(err.data.current_revision);
        }
        setSaveState("retry");
      }
    },
    [user]
  );

  // Ctrl+S / Cmd+S immediate draft save shortcut
  useEffect(() => {
    function onKeyDown(e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (user) {
          if (saveTimerRef.current) {
            clearTimeout(saveTimerRef.current);
            saveTimerRef.current = null;
          }
          persistDraft(sourceRef.current, revRef.current, ctxRef.current.id, ctxRef.current.language);
          toast.info("Saving draft…", 1800);
        }
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [user, persistDraft, toast]);

  function handleCodeChange(nextVal) {
    const val = nextVal ?? "";
    setSource(val);
    if (!user) return;
    setSaveState("saving");
    const targetId = ctxRef.current.id;
    const targetLang = ctxRef.current.language;
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      persistDraft(val, revRef.current, targetId, targetLang);
    }, 650);
  }

  async function confirmClearDraft() {
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    setClearModalOpen(false);
    setSource("");
    if (!user) {
      toast.info("Editor cleared.");
      return;
    }
    try {
      await apiRequest(
        `/api/drafts?context_type=practice&context_id=global&problem_id=${id}&language=${language}`,
        { method: "DELETE" }
      );
      setRevision(0);
      setSaveState("idle");
      toast.success(`Cleared ${LANG_LABELS[language] || language} draft.`);
    } catch {
      setSaveState("retry");
      toast.error("Could not clear saved draft on server.");
    }
  }

  async function copySample(text, idx) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(-1), 1500);
    } catch {
      toast.warning("Copy blocked by browser.");
    }
  }

  async function pollRun(runId) {
    for (let i = 0; i < 20; i += 1) {
      await new Promise((r) => setTimeout(r, 700));
      const data = await apiRequest(`/api/runs/${runId}`);
      if (["completed", "failed"].includes(data.run.status)) {
        setConsoleOut(data.run);
        return;
      }
    }
    setConsoleOut({ outcome: "timeout", message: "Run is still processing. Check back shortly." });
  }

  async function handleRun() {
    if (!user) {
      toast.warning("Sign in to run or submit code.");
      return;
    }
    if (!source.trim()) {
      toast.warning("Write a program before running.");
      return;
    }
    setBusyAction("run");
    setError("");
    setConsoleOut(null);
    setSubResult(null);
    try {
      const res = await apiRequest("/api/runs", {
        method: "POST",
        body: { problem_id: id, language, source, stdin },
      });
      await pollRun(res.job_id);
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    } finally {
      setBusyAction("");
    }
  }

  async function pollSubmission(subId) {
    for (let i = 0; i < 25; i += 1) {
      await new Promise((r) => setTimeout(r, 800));
      const data = await apiRequest(`/api/submissions/${subId}`);
      if (["graded", "infra_error", "failed"].includes(data.submission.status)) {
        setSubResult(data.submission);
        return;
      }
    }
  }

  async function handleSubmit() {
    if (!user) {
      toast.warning("Sign in to submit code for grading.");
      return;
    }
    if (!source.trim()) {
      toast.warning("Write a program before submitting.");
      return;
    }
    setBusyAction("submit");
    setError("");
    setConsoleOut(null);
    setSubResult(null);
    const reqId = (crypto.randomUUID && crypto.randomUUID()) || `${Date.now()}-${Math.random()}`;
    try {
      const res = await apiRequest("/api/submissions", {
        method: "POST",
        body: { problem_id: id, language, source, client_request_id: reqId },
      });
      setSubResult(res.submission);
      await pollSubmission(res.submission.id);
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    } finally {
      setBusyAction("");
    }
  }

  function startSplitDrag(e) {
    e.preventDefault();
    document.body.style.cursor = "col-resize";
    const onMove = (ev) => {
      const pct = (ev.clientX / window.innerWidth) * 100;
      setSplitPct(Math.max(25, Math.min(70, pct)));
    };
    const onUp = () => {
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  const lineCount = source ? source.split("\n").length : 0;

  if (loading) {
    return (
      <div className="cz-workspace" style={{ padding: 24 }}>
        <div className="cz-card"><SkeletonRows count={5} /></div>
      </div>
    );
  }
  if (!problem) {
    return (
      <div className="cz-auth-page">
        <div className="cz-card cz-guard-card" style={{ maxWidth: 460 }}>
          <h1 style={{ fontSize: "1.3rem", fontWeight: 700 }}>Problem unavailable</h1>
          <p style={{ color: "var(--cz-text-secondary)" }}>{error || "Problem not found."}</p>
          <Link to="/problems" className="cz-btn cz-btn-primary">Back to Problem Library</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="cz-workspace">
      <header className="cz-ws-header">
        <div style={{ display: "flex", alignItems: "center", gap: 12, minWidth: 0 }}>
          <Link to="/problems" className="cz-btn cz-btn-secondary cz-btn-sm">
            <ArrowLeft size={14} /> Library
          </Link>
          <strong style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {problem.title}
          </strong>
          <span className={`cz-badge cz-badge-${problem.difficulty}`}>{problem.difficulty}</span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {user && (
            <>
              {saveState === "saving" && <span className="cz-save-pill saving" role="status">Saving…</span>}
              {saveState === "saved" && <span className="cz-save-pill saved" role="status"><Save size={12} /> Saved (rev {revision})</span>}
              {saveState === "retry" && (
                <button
                  type="button"
                  className="cz-btn cz-btn-danger cz-btn-sm"
                  onClick={() => persistDraft(source, revRef.current, ctxRef.current.id, ctxRef.current.language)}
                >
                  Retry Save
                </button>
              )}
            </>
          )}
          <button
            type="button"
            className="cz-btn cz-btn-secondary cz-btn-sm"
            disabled={!runnerConfigured || Boolean(busyAction)}
            onClick={handleRun}
            title={runnerConfigured ? "Run with custom input" : "Isolated runner not configured yet"}
          >
            <Play size={14} /> {busyAction === "run" ? "Running…" : "Run"}
          </button>
          <button
            type="button"
            className="cz-btn cz-btn-primary cz-btn-sm"
            disabled={!runnerConfigured || Boolean(busyAction)}
            onClick={handleSubmit}
            title={runnerConfigured ? "Grade against hidden test cases" : "Isolated runner not configured yet"}
          >
            <Send size={14} /> {busyAction === "submit" ? "Submitting…" : "Submit"}
          </button>
        </div>
      </header>

      <div className="cz-ws-body">
        <section className="cz-ws-left" style={{ width: `${splitPct}%` }} aria-label="Problem statement">
          {!runnerConfigured && (
            <div className="cz-alert cz-alert-warning" style={{ marginBottom: 14 }}>
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <div>
                Execution is currently unavailable because no isolated runner endpoint (<code>RUNNER_URL</code>) is configured. Draft saving still works normally.
              </div>
            </div>
          )}
          {error && <div className="cz-alert cz-alert-error" role="alert" style={{ marginBottom: 14 }}>{error}</div>}

          <h1 style={{ fontSize: "1.25rem", fontWeight: 700 }}>{problem.title}</h1>
          <div style={{ display: "flex", gap: 10, fontSize: "0.8rem", color: "var(--cz-text-muted)", margin: "6px 0 16px" }}>
            <span>Topic: {problem.topic}</span>
            <span>Time: {(problem.time_limit_ms / 1000).toFixed(1)} s</span>
            <span>Memory: {problem.memory_limit_mb} MB</span>
          </div>

          <p style={{ whiteSpace: "pre-wrap", fontSize: "0.92rem", color: "var(--cz-text)" }}>
            <InlineCodeText text={problem.statement} />
          </p>

          <div className="cz-alert cz-alert-info" style={{ marginTop: 14 }}>
            <div>
              <strong>Java requirement:</strong> Name your public entry class <code>Main</code> with <code>public static void main(String[] args)</code>. Every language starts completely blank.
            </div>
          </div>

          <h2 style={{ fontSize: "0.92rem", fontWeight: 700, marginTop: 18 }}>Input Format</h2>
          <p style={{ fontSize: "0.88rem", color: "var(--cz-text-secondary)", marginTop: 4 }}>{problem.input_format}</p>

          <h2 style={{ fontSize: "0.92rem", fontWeight: 700, marginTop: 14 }}>Output Format</h2>
          <p style={{ fontSize: "0.88rem", color: "var(--cz-text-secondary)", marginTop: 4 }}>{problem.output_format}</p>

          {problem.constraints && (
            <>
              <h2 style={{ fontSize: "0.92rem", fontWeight: 700, marginTop: 14 }}>Constraints</h2>
              <pre className="cz-sample-box">{problem.constraints}</pre>
            </>
          )}

          <h2 style={{ fontSize: "0.92rem", fontWeight: 700, marginTop: 18 }}>Examples</h2>
          {(problem.sample_cases || []).map((c, idx) => (
            <div key={idx} style={{ marginTop: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: "0.82rem" }}>Sample {idx + 1}</strong>
                <button
                  type="button"
                  className="cz-btn cz-btn-secondary cz-btn-sm"
                  style={{ padding: "3px 8px", fontSize: "0.75rem" }}
                  onClick={() => copySample(c.input, idx)}
                >
                  {copiedIdx === idx ? <><Check size={12} /> Copied</> : <><Copy size={12} /> Copy input</>}
                </button>
              </div>
              <div className="cz-sample-box">
                <div><strong>Input:</strong>{"\n"}{c.input}</div>
                <div style={{ marginTop: 8 }}><strong>Output:</strong>{"\n"}{c.output}</div>
                {c.explanation && <div style={{ marginTop: 8, fontFamily: "var(--cz-font-sans)", color: "var(--cz-text-secondary)" }}>{c.explanation}</div>}
              </div>
            </div>
          ))}
        </section>

        <div
          className="cz-ws-splitter"
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize statement and editor panes"
          tabIndex={0}
          onMouseDown={startSplitDrag}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft") setSplitPct((p) => Math.max(25, p - 3));
            if (e.key === "ArrowRight") setSplitPct((p) => Math.min(70, p + 3));
          }}
        />

        <section className="cz-ws-right" aria-label="Code editor and console">
          <div className="cz-editor-toolbar">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <label htmlFor="practice-lang" className="sr-only">Language</label>
              <select
                id="practice-lang"
                className="cz-select"
                style={{ width: 140, padding: "5px 10px" }}
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                {(problem.allowed_languages || ["python", "c", "cpp", "java"]).map((l) => (
                  <option key={l} value={l}>{LANG_LABELS[l] || l}</option>
                ))}
              </select>
              <button
                type="button"
                className="cz-btn cz-btn-secondary cz-btn-sm"
                aria-pressed={usePlainEditor}
                onClick={() => setUsePlainEditor((v) => !v)}
              >
                {usePlainEditor ? "Use Monaco Editor" : "Plain Textarea Fallback"}
              </button>
              <span style={{ fontSize: "0.75rem", color: "var(--cz-text-muted)", fontFamily: "var(--cz-font-mono)" }}>
                {source.length} chars · {lineCount} {lineCount === 1 ? "line" : "lines"}
              </span>
            </div>
            <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={() => setClearModalOpen(true)}>
              <RotateCcw size={13} /> Clear Draft
            </button>
          </div>

          <div className="cz-editor-area">
            {usePlainEditor ? (
              <textarea
                aria-label="Source code editor"
                value={source}
                onChange={(e) => handleCodeChange(e.target.value)}
                spellCheck={false}
                placeholder=""
                style={{
                  width: "100%",
                  height: "100%",
                  minHeight: 280,
                  border: "none",
                  padding: 14,
                  fontFamily: "var(--cz-font-mono)",
                  fontSize: "0.9rem",
                  resize: "none",
                  outline: "none",
                  lineHeight: 1.55,
                }}
              />
            ) : (
              <Suspense
                fallback={
                  <textarea
                    aria-label="Source code editor fallback"
                    value={source}
                    onChange={(e) => handleCodeChange(e.target.value)}
                    style={{ width: "100%", height: "100%", border: "none", padding: 14, fontFamily: "var(--cz-font-mono)" }}
                  />
                }
              >
                <MonacoEditor
                  height="100%"
                  language={MONACO_LANG_MAP[language] || "plaintext"}
                  value={source}
                  onChange={handleCodeChange}
                  options={{
                    minimap: { enabled: false },
                    fontSize: 14,
                    automaticLayout: true,
                    scrollBeyondLastLine: false,
                    smoothScrolling: true,
                  }}
                />
              </Suspense>
            )}
          </div>

          <div className="cz-console">
            <div className="cz-field">
              <label htmlFor="custom-stdin">Custom Input (for Run only)</label>
              <textarea
                id="custom-stdin"
                rows={5}
                className="cz-textarea"
                value={stdin}
                onChange={(e) => setStdin(e.target.value)}
                placeholder="Enter stdin…"
              />
            </div>

            <div className="cz-field" aria-live="polite">
              <label>Output / Submission Result</label>
              <div className="cz-sample-box" style={{ marginTop: 0, minHeight: 112 }}>
                {!consoleOut && !subResult && (
                  <span style={{ color: "var(--cz-text-muted)" }}>
                    Run executes against custom input. Submit grades against hidden test cases.
                  </span>
                )}
                {consoleOut && (
                  <>
                    <div><strong>Outcome:</strong> {consoleOut.outcome} {consoleOut.runtime_ms != null ? `(${consoleOut.runtime_ms} ms)` : ""} {consoleOut.memory_kb != null ? `(${consoleOut.memory_kb} KB)` : ""}</div>
                    {consoleOut.compile_output && <div style={{ color: "var(--cz-danger)", marginTop: 6 }}>{consoleOut.compile_output}</div>}
                    {consoleOut.stdout && <div style={{ marginTop: 6 }}><strong>stdout:</strong>{"\n"}{consoleOut.stdout}</div>}
                    {consoleOut.stderr && <div style={{ color: "var(--cz-danger)", marginTop: 6 }}>{consoleOut.stderr}</div>}
                    {consoleOut.message && <div style={{ marginTop: 6 }}>{consoleOut.message}</div>}
                  </>
                )}
                {subResult && (
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {subResult.verdict === "accepted" && <CheckCircle2 size={15} color="#16a34a" />}
                      <strong>Verdict: {subResult.verdict || subResult.status}</strong>
                    </div>
                    <div style={{ marginTop: 4 }}>
                      Hidden cases passed: {subResult.passed_count} / {subResult.total_count}
                    </div>
                    {subResult.compile_error_summary && (
                      <div style={{ color: "var(--cz-danger)", marginTop: 6 }}>{subResult.compile_error_summary}</div>
                    )}
                    {subResult.infra_error && (
                      <div style={{ color: "var(--cz-warning)", marginTop: 6 }}>
                        Infrastructure fault occurred — not counted as wrong answer.
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      </div>

      <ConfirmModal
        open={clearModalOpen}
        title="Clear Draft"
        message={`Clear all code in your ${LANG_LABELS[language] || language} draft for "${problem.title}"? This cannot be undone.`}
        confirmLabel="Clear Draft"
        danger
        onConfirm={confirmClearDraft}
        onCancel={() => setClearModalOpen(false)}
      />
    </div>
  );
}
