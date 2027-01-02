import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { apiRequest, formatDateTime } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ThemeToggle, useTheme } from "../context/ThemeContext.jsx";
import { getSwrData, getSwrGen, invalidateSwrPath, makeSwrScope, setSwrData } from "../swrCache.js";
import { ConfirmModal, InlineCodeText, SkeletonRows, useToast } from "../components/UiHelpers.jsx";

const MonacoEditor = lazy(() => import("@monaco-editor/react"));

const EXAM_MONACO_OPTIONS = {
  minimap: { enabled: false },
  quickSuggestions: false,
  suggestOnTriggerCharacters: false,
  snippetSuggestions: "none",
  wordBasedSuggestions: "off",
  contextmenu: false,
  dragAndDrop: false,
  codeLens: false,
  links: false,
  glyphMargin: false,
  overviewRulerLanes: 0,
  hideCursorInOverviewRuler: true,
  stickyScroll: { enabled: false },
  renderValidationDecorations: "off",
  foldingStrategy: "indentation",
  scrollBeyondLastLine: false,
  fontSize: 14,
  automaticLayout: true,
  smoothScrolling: false,
};

export function StudentTestsPage({ onOpenJoinTest }) {
  const { user, sessionMode, loading: authLoading } = useAuth();
  const scope = makeSwrScope(user, sessionMode);
  const path = "/api/tests?scope=mine";
  const toast = useToast();
  const initialCached = user ? getSwrData(scope, path, 60000) : null;
  const [tests, setTests] = useState(initialCached?.items || []);
  const [loading, setLoading] = useState(!initialCached);
  const [batchCode, setBatchCode] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async ({ silent = false } = {}) => {
    if (!user) {
      setTests([]);
      setError("");
      setLoading(false);
      return;
    }
    const cached = getSwrData(scope, path, 60000);
    if (cached && !silent) {
      setTests(cached.items || []);
      setLoading(false);
    } else if (!cached) {
      setLoading(true);
    }
    setError("");
    const gen = getSwrGen();
    try {
      const res = await apiRequest(path);
      if (gen === getSwrGen()) setSwrData(scope, path, res);
      setTests(res.items || []);
    } catch (e) {
      if (!cached) setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [user, scope]);

  useEffect(() => {
    if (authLoading) return;
    load();
  }, [authLoading, load]);

  async function joinBatch(e) {
    e.preventDefault();
    setError("");
    try {
      const res = await apiRequest("/api/batches/join", { method: "POST", body: { code: batchCode.trim() } });
      toast.success(`Enrolled in batch: ${res.batch.name}`);
      setBatchCode("");
      invalidateSwrPath(scope, path);
      await load({ silent: true });
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Tests & Rooms</h1>
        {user ? (
          <button type="button" className="cz-btn cz-btn-primary" onClick={onOpenJoinTest}>Join Test by 6-Digit Code</button>
        ) : (
          <Link to="/login?next=%2Ftests" className="cz-btn cz-btn-primary">Sign In to Join Tests</Link>
        )}
      </div>
      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
      {user ? (
        <form className="cz-card" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }} onSubmit={joinBatch}>
          <div className="cz-field" style={{ flex: "1 1 240px" }}>
            <label htmlFor="join-batch-code">Reusable Batch Invite Code</label>
            <input id="join-batch-code" className="cz-input" placeholder="CZB-XXXXXX" value={batchCode} onChange={(e) => setBatchCode(e.target.value)} required />
          </div>
          <button type="submit" className="cz-btn cz-btn-secondary">Enroll in Batch</button>
        </form>
      ) : null}
      <section className="cz-card">
        {authLoading || loading ? (
          <SkeletonRows count={3} />
        ) : !user ? (
          <div className="cz-empty">
            Sign in to view your enrolled classroom tests and join rooms with a 6-digit code.
          </div>
        ) : tests.length === 0 ? (
          <div className="cz-empty">No joined or open tests yet.</div>
        ) : (
          <div className="cz-practice-list">
            {tests.map((t) => (
              <div key={t.id} className="cz-practice-row">
                <div>
                  <div className="cz-practice-title">{t.title}</div>
                  <div className="cz-practice-meta">
                    <span className={`cz-badge ${t.state === "running" ? "cz-badge-success" : "cz-badge-info"}`}>{t.state}</span>
                    <span>{t.duration_minutes} min</span>
                    <span>Scoring: {t.scoring_mode}</span>
                  </div>
                </div>
                {t.joined ? (
                  <Link to={`/tests/${t.id}/lobby`} className="cz-btn cz-btn-primary cz-btn-sm">Open Lobby</Link>
                ) : (
                  <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={onOpenJoinTest}>Join Room</button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

export function TestLobbyPage() {
  const { testId } = useParams();
  const navigate = useNavigate();
  const [status, setStatus] = useState(null);
  const [acceptedBox, setAcceptedBox] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const fullscreenSupported = Boolean(document.documentElement?.requestFullscreen);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let delay = 3000;
    let timer;
    async function poll() {
      if (!active) return;
      if (!document.hidden) {
        try {
          const res = await apiRequest(`/api/tests/${testId}/status`, { signal: controller.signal });
          if (!active) return;
          setStatus(res);
          setError("");
          delay = 3000;
        } catch (e) {
          if (e.name === "AbortError" || !active) return;
          setError(e.message);
          delay = Math.min(12000, delay * 2);
        }
      }
      if (active) timer = setTimeout(poll, delay);
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [testId]);

  async function handleStartExam() {
    setError("");
    setStarting(true);
    try {
      if (!status?.rules_accepted) {
        if (!acceptedBox) {
          setError("Check the box confirming you understand the strict-mode examination rules.");
          setStarting(false);
          return;
        }
        await apiRequest(`/api/exams/${testId}/accept-rules`, { method: "POST" });
      }
      if (fullscreenSupported && !document.fullscreenElement) {
        await document.documentElement.requestFullscreen().catch(() => null);
      }
      navigate(`/exam/${testId}`);
    } catch (e) {
      setError(e.message);
      setStarting(false);
    }
  }

  if (!status) {
    return (
      <div className="cz-card">
        {error ? <div className="cz-alert cz-alert-error">{error}</div> : <SkeletonRows count={3} />}
      </div>
    );
  }

  return (
    <div style={{ maxWidth: 720, margin: "0 auto", width: "100%", display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="cz-card">
        <div className="cz-card-header">
          <h1 style={{ fontSize: "1.4rem", fontWeight: 700 }}>{status.title}</h1>
          <span className={`cz-badge ${status.state === "running" ? "cz-badge-success" : "cz-badge-info"}`}>{status.state}</span>
        </div>
        <p style={{ fontSize: "0.9rem", color: "var(--cz-text-secondary)" }}>
          Server UTC time: <strong>{formatDateTime(status.server_time)}</strong> · Duration: <strong>{status.duration_minutes} minutes</strong> · Scoring: <strong>{status.scoring_mode}</strong>
        </p>

        <div className="cz-alert cz-alert-warning" style={{ marginTop: 16 }}>
          <ShieldAlert size={18} style={{ flexShrink: 0, marginTop: 2 }} />
          <div>
            <strong>Strict Examination Mode Rules</strong>
            <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
              <li>Switching tabs (<code>visibilitychange</code> to hidden) or exiting fullscreen immediately freezes and finalizes your attempt.</li>
              <li>Copy, cut, paste, drag/drop, suggestions, and snippets are disabled inside the exam editor.</li>
              <li>Disconnects without a server heartbeat are flagged after 15 seconds and finalized after 60 seconds (or at the exam deadline).</li>
              <li>Window blur alone is logged ambiguously for host review and does not automatically end your attempt.</li>
              <li>Every new question starts blank. Use manual typing only.</li>
            </ul>
          </div>
        </div>

        {!fullscreenSupported && (
          <div className="cz-alert cz-alert-info" style={{ marginTop: 12 }}>
            <div>Your browser does not support the Fullscreen API. You may still start, and this will be recorded with your attempt.</div>
          </div>
        )}

        {error && <div className="cz-alert cz-alert-error" style={{ marginTop: 12 }}>{error}</div>}

        {status.attempt_state === "finalized" ? (
          <div className="cz-alert cz-alert-success" style={{ marginTop: 16 }}>
            <div>Attempt finalized ({status.finalize_reason}). <Link to={`/exam/${testId}`} style={{ marginLeft: 8 }}>View Receipt →</Link></div>
          </div>
        ) : (
          <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 12 }}>
            {!status.rules_accepted && (
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
                <input type="checkbox" checked={acceptedBox} onChange={(e) => setAcceptedBox(e.target.checked)} />
                I have read and accept the strict-mode examination rules and consequences.
              </label>
            )}
            {status.state === "waiting" ? (
              <p style={{ fontSize: "0.9rem", color: "var(--cz-text-muted)" }}>
                <span className="cz-status-dot online" /> Waiting for the host to start the exam (polling server every 3 seconds)…
              </p>
            ) : status.state === "running" ? (
              <button type="button" className="cz-btn cz-btn-primary" disabled={starting} onClick={handleStartExam}>
                {starting ? "Starting…" : "Enter Strict Exam Workspace"}
              </button>
            ) : (
              <p style={{ color: "var(--cz-text-muted)" }}>Exam state: {status.state}</p>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

export function StrictExamPage() {
  const { testId } = useParams();
  const navigate = useNavigate();
  const [attempt, setAttempt] = useState(null);
  const [activeIdx, setActiveIdx] = useState(0);
  const [answers, setAnswers] = useState({});
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | retry
  const [saveLabel, setSaveLabel] = useState("");
  const [remaining, setRemaining] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [finishModal, setFinishModal] = useState(false);
  const [usePlainEditor, setUsePlainEditor] = useState(false);
  const [error, setError] = useState("");

  const finalizedRef = useRef(false);
  const { isDark } = useTheme();
  const wasFullscreenRef = useRef(Boolean(document.fullscreenElement));
  const saveTimersRef = useRef({});
  const lastBoundedSaveRef = useRef({});
  const answersRef = useRef({});
  answersRef.current = answers;

  useEffect(() => {
    let active = true;
    async function init() {
      try {
        const res = await apiRequest(`/api/exams/${testId}/attempt`, {
          method: "POST",
          body: { fullscreen_supported: Boolean(document.documentElement?.requestFullscreen) },
        });
        if (!active) return;
        const att = res.attempt;
        setAttempt(att);
        setRemaining(att.remaining_seconds);
        const initAns = {};
        (att.questions || []).forEach((q) => {
          initAns[q.problem_id] = {
            language: q.saved_answer?.language || q.allowed_languages?.[0] || "python",
            source: q.saved_answer?.source || "",
            revision: q.saved_answer?.revision || 0,
          };
        });
        setAnswers(initAns);
        if (att.state !== "active") {
          finalizedRef.current = true;
          setReceipt(att.receipt);
        }
      } catch (err) {
        if (!active) return;
        if (err.status === 401) {
          navigate(`/login?next=${encodeURIComponent(`/exam/${testId}`)}`, { replace: true });
          return;
        }
        if (err.data?.receipt) {
          finalizedRef.current = true;
          setReceipt(err.data.receipt);
          setAttempt(err.data.attempt || null);
        } else {
          setError(err.message);
        }
      }
    }
    init();
    return () => {
      active = false;
      Object.values(saveTimersRef.current).forEach(clearTimeout);
    };
  }, [testId, navigate]);

  const sendStrictEvent = useCallback(
    async (eventType) => {
      if (finalizedRef.current && eventType !== "window_blur") return;
      if (eventType === "visibility_hidden" || eventType === "fullscreen_exit") {
        finalizedRef.current = true;
      }
      try {
        const res = await apiRequest(`/api/exams/${testId}/events`, {
          method: "POST",
          body: { event_type: eventType },
          keepalive: true,
        });
        if (res.finalized) {
          setReceipt(res.receipt);
          setAttempt((prev) => (prev ? { ...prev, state: "finalized", finalize_reason: res.finalize_reason } : prev));
        }
      } catch {
        // Keepalive errors handled silently on page teardown.
      }
    },
    [testId]
  );

  // Strict-mode listeners armed ONLY while attempt is active
  useEffect(() => {
    if (!attempt || attempt.state !== "active" || finalizedRef.current) return;

    function onVisibility() {
      if (document.hidden && !finalizedRef.current) {
        sendStrictEvent("visibility_hidden");
      }
    }
    function onFullscreen() {
      if (document.fullscreenElement) {
        wasFullscreenRef.current = true;
      } else if (wasFullscreenRef.current && !finalizedRef.current) {
        sendStrictEvent("fullscreen_exit");
      }
    }
    function onBlur() {
      if (!finalizedRef.current) sendStrictEvent("window_blur");
    }
    function blockClipboard(e) {
      e.preventDefault();
      sendStrictEvent("clipboard_blocked");
    }

    document.addEventListener("visibilitychange", onVisibility);
    document.addEventListener("fullscreenchange", onFullscreen);
    window.addEventListener("blur", onBlur);
    document.addEventListener("copy", blockClipboard);
    document.addEventListener("cut", blockClipboard);
    document.addEventListener("paste", blockClipboard);
    document.addEventListener("drop", blockClipboard);
    document.addEventListener("contextmenu", blockClipboard);

    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      document.removeEventListener("fullscreenchange", onFullscreen);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("copy", blockClipboard);
      document.removeEventListener("cut", blockClipboard);
      document.removeEventListener("paste", blockClipboard);
      document.removeEventListener("drop", blockClipboard);
      document.removeEventListener("contextmenu", blockClipboard);
    };
  }, [attempt?.state, sendStrictEvent]);

  const sendHeartbeat = useCallback(async () => {
    if (finalizedRef.current) return;
    try {
      const res = await apiRequest(`/api/exams/${testId}/heartbeat`, { method: "POST" });
      if (res.state !== "active") {
        finalizedRef.current = true;
        const rec = await apiRequest(`/api/exams/${testId}/receipt`).catch(() => null);
        if (rec) setReceipt(rec.receipt);
        setAttempt((prev) => (prev ? { ...prev, state: res.state, finalize_reason: res.finalize_reason } : prev));
      } else {
        setRemaining(res.remaining_seconds);
      }
    } catch {
      setSaveState("retry");
      setSaveLabel("Offline — pending confirmation");
    }
  }, [testId]);

  // Server heartbeat every 10s + countdown display synced to server
  useEffect(() => {
    if (!attempt || attempt.state !== "active" || finalizedRef.current) return;
    const tick = setInterval(() => {
      setRemaining((r) => {
        if (r == null) return r;
        if (r <= 1) {
          sendHeartbeat();
          return 0;
        }
        return r - 1;
      });
    }, 1000);
    const hb = setInterval(sendHeartbeat, 10000);
    return () => {
      clearInterval(tick);
      clearInterval(hb);
    };
  }, [attempt?.state, sendHeartbeat]);

  const flushSave = useCallback(
    async (pid, nextEntry) => {
      if (finalizedRef.current || !nextEntry) return;
      setSaveState("saving");
      setSaveLabel("Saving…");
      try {
        const res = await apiRequest(`/api/exams/${testId}/answers`, {
          method: "PUT",
          body: {
            problem_id: pid,
            language: nextEntry.language,
            source: nextEntry.source,
            base_revision: nextEntry.revision,
          },
        });
        setAnswers((prev) => ({
          ...prev,
          [pid]: { ...prev[pid], revision: res.saved.revision },
        }));
        setSaveState("saved");
        setSaveLabel(`Last saved ${new Date(res.saved.saved_at).toLocaleTimeString()}`);
        lastBoundedSaveRef.current[pid] = Date.now();
      } catch (err) {
        if (err.code === "attempt_finalized" || err.code === "time_expired") {
          finalizedRef.current = true;
          const rec = await apiRequest(`/api/exams/${testId}/receipt`).catch(() => null);
          if (rec) setReceipt(rec.receipt);
        } else {
          setSaveState("retry");
          setSaveLabel("Save failed — retrying");
        }
      }
    },
    [testId]
  );

  function updateAnswer(pid, patch) {
    if (finalizedRef.current) return;
    const nextEntry = { ...(answersRef.current[pid] || { language: "python", source: "", revision: 0 }), ...patch };
    answersRef.current = { ...answersRef.current, [pid]: nextEntry };
    setAnswers((prev) => ({ ...prev, [pid]: nextEntry }));

    if (saveTimersRef.current[pid]) clearTimeout(saveTimersRef.current[pid]);
    const lastTs = lastBoundedSaveRef.current[pid] || 0;
    if (lastTs > 0 && Date.now() - lastTs > 8000) {
      flushSave(pid, nextEntry);
    } else {
      saveTimersRef.current[pid] = setTimeout(() => {
        delete saveTimersRef.current[pid];
        flushSave(pid, answersRef.current[pid]);
      }, 650);
    }
  }

  function switchQuestion(nextIdx) {
    const curQ = attempt?.questions?.[activeIdx];
    if (curQ && saveTimersRef.current[curQ.problem_id]) {
      clearTimeout(saveTimersRef.current[curQ.problem_id]);
      delete saveTimersRef.current[curQ.problem_id];
      flushSave(curQ.problem_id, answersRef.current[curQ.problem_id]);
    }
    setActiveIdx(nextIdx);
  }

  async function confirmFinish() {
    setFinishModal(false);
    finalizedRef.current = true;
    Object.values(saveTimersRef.current).forEach(clearTimeout);
    try {
      const res = await apiRequest(`/api/exams/${testId}/finish`, { method: "POST" });
      setReceipt(res.receipt);
      setAttempt((prev) => (prev ? { ...prev, state: "finalized", finalize_reason: res.finalize_reason } : prev));
    } catch (err) {
      setError(err.message);
    }
  }

  if (receipt) {
    return (
      <div style={{ maxWidth: 600, margin: "48px auto", padding: 20 }}>
        <section className="cz-card cz-modal-anim">
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
            {receipt.reason === "manual_finish" ? <CheckCircle2 color="#16a34a" size={24} /> : <AlertTriangle color="#d97706" size={24} />}
            <h1 style={{ fontSize: "1.35rem", fontWeight: 700 }}>Exam Attempt Finalized</h1>
          </div>
          <p style={{ fontSize: "0.9rem", color: "var(--cz-text-secondary)" }}>
            Your saved answers are frozen and queued for grading. Reason: <strong>{receipt.reason}</strong>.
          </p>
          <div className="cz-sample-box" style={{ marginTop: 14 }}>
            <div><strong>Attempt ID:</strong> {receipt.attempt_id}</div>
            <div><strong>Finalized At (UTC):</strong> {receipt.finalized_at}</div>
            <div><strong>Elapsed Server Seconds:</strong> {receipt.elapsed_server_seconds}</div>
            <div><strong>Saved Questions:</strong> {receipt.saved_questions}</div>
          </div>
          <Link to="/" className="cz-btn cz-btn-primary" style={{ marginTop: 18 }}>Back to Dashboard</Link>
        </section>
      </div>
    );
  }

  if (!attempt) {
    return (
      <div className="cz-auth-page">
        <div className="cz-card cz-guard-card" style={{ maxWidth: 460 }}>
          {error ? (
            <>
              <h1 style={{ fontSize: "1.25rem", fontWeight: 700 }}>Cannot start exam</h1>
              <p style={{ color: "var(--cz-text-secondary)" }}>{error}</p>
              <Link to="/" className="cz-btn cz-btn-primary">Back to Dashboard</Link>
            </>
          ) : (
            <SkeletonRows count={3} />
          )}
        </div>
      </div>
    );
  }

  const q = attempt.questions[activeIdx];
  const curAns = answers[q.problem_id] || { language: "python", source: "", revision: 0 };
  const mins = Math.floor((remaining ?? 0) / 60);
  const secs = (remaining ?? 0) % 60;
  const urgent = remaining != null && remaining <= 120;

  return (
    <div className="cz-workspace">
      <header className="cz-ws-header">
        <div className="cz-ws-header-left">
          <strong className="cz-ws-title">{attempt.test_title}</strong>
          <span className="cz-badge cz-badge-warning">Strict Mode</span>
          <span
            className={`cz-badge ${urgent ? "cz-badge-danger" : "cz-badge-info"}`}
            style={{ fontFamily: "var(--cz-font-mono)", fontWeight: 700, fontSize: "0.85rem" }}
          >
            <Clock size={14} /> {String(mins).padStart(2, "0")}:{String(secs).padStart(2, "0")}
          </span>
        </div>
        <div className="cz-ws-header-actions">
          {saveLabel && (
            <span className={`cz-save-pill ${saveState !== "idle" ? saveState : ""}`} role="status">
              {saveLabel}
            </span>
          )}
          <ThemeToggle compact />
          <button type="button" className="cz-btn cz-btn-primary cz-btn-sm" onClick={() => setFinishModal(true)}>Finish Test</button>
        </div>
      </header>

      <div style={{ display: "flex", gap: 8, padding: "8px 16px", background: "var(--cz-surface)", borderBottom: "1px solid var(--cz-border)", flexWrap: "wrap" }}>
        {attempt.questions.map((item, idx) => (
          <button
            key={item.problem_id}
            type="button"
            className={`cz-btn cz-btn-sm ${idx === activeIdx ? "cz-btn-primary" : "cz-btn-secondary"}`}
            onClick={() => switchQuestion(idx)}
          >
            Q{idx + 1}. {item.title} ({item.marks}m)
          </button>
        ))}
      </div>

      <div className="cz-ws-body">
        <section className="cz-ws-left" style={{ width: "42%" }}>
          <h1 style={{ fontSize: "1.2rem", fontWeight: 700 }}>{q.title}</h1>
          <p style={{ marginTop: 10, whiteSpace: "pre-wrap", fontSize: "0.9rem" }}>
            <InlineCodeText text={q.statement} />
          </p>
          <div className="cz-alert cz-alert-info" style={{ marginTop: 12 }}>
            <div>
              Java requirement: public class <code>Main</code>. Every question starts blank.
            </div>
          </div>
          {(q.sample_cases || []).map((c, idx) => (
            <div key={idx} className="cz-sample-box" style={{ marginTop: 12 }}>
              <strong>Sample {idx + 1} Input:</strong>{"\n"}{c.input}{"\n\n"}<strong>Output:</strong>{"\n"}{c.output}
            </div>
          ))}
        </section>

        <section className="cz-ws-right">
          <div className="cz-editor-toolbar">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <select
                className="cz-select"
                style={{ width: 130, padding: "5px 10px" }}
                value={curAns.language}
                onChange={(e) => updateAnswer(q.problem_id, { language: e.target.value })}
              >
                {(q.allowed_languages || ["python", "c", "cpp", "java"]).map((l) => (
                  <option key={l} value={l}>{l.toUpperCase()}</option>
                ))}
              </select>
              <button
                type="button"
                className="cz-btn cz-btn-secondary cz-btn-sm"
                aria-pressed={usePlainEditor}
                onClick={() => setUsePlainEditor((v) => !v)}
              >
                {usePlainEditor ? "Monaco Editor" : "Plain Textarea"}
              </button>
            </div>
            <span style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>
              Copy/cut/paste, suggestions & snippets disabled in strict mode
            </span>
          </div>
          <div className="cz-editor-area">
            {usePlainEditor ? (
              <textarea
                aria-label="Exam source code editor"
                value={curAns.source}
                onChange={(e) => updateAnswer(q.problem_id, { source: e.target.value })}
                spellCheck={false}
                style={{
                  width: "100%",
                  height: "100%",
                  border: "none",
                  padding: 14,
                  fontFamily: "var(--cz-font-mono)",
                  fontSize: "0.9rem",
                  resize: "none",
                  outline: "none",
                  background: "var(--cz-surface)",
                  color: "var(--cz-text)",
                }}
              />
            ) : (
              <Suspense fallback={<textarea value={curAns.source} onChange={(e) => updateAnswer(q.problem_id, { source: e.target.value })} style={{ width: "100%", height: "100%", border: "none", padding: 14, fontFamily: "var(--cz-font-mono)", background: "var(--cz-surface)", color: "var(--cz-text)" }} />}>
                <MonacoEditor
                  height="100%"
                  language={curAns.language === "cpp" ? "cpp" : curAns.language}
                  theme={isDark ? "vs-dark" : "light"}
                  value={curAns.source}
                  onChange={(val) => updateAnswer(q.problem_id, { source: val ?? "" })}
                  onMount={(editor, monaco) => {
                    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyC, () => sendStrictEvent("clipboard_blocked"));
                    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyX, () => sendStrictEvent("clipboard_blocked"));
                    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyV, () => sendStrictEvent("clipboard_blocked"));
                  }}
                  options={EXAM_MONACO_OPTIONS}
                />
              </Suspense>
            )}
          </div>
        </section>
      </div>

      <ConfirmModal
        open={finishModal}
        title="Finish Examination"
        message="Finish and submit your test now? All answers will be frozen immediately and no further edits will be allowed."
        confirmLabel="Finish & Submit"
        onConfirm={confirmFinish}
        onCancel={() => setFinishModal(false)}
      />
    </div>
  );
}
