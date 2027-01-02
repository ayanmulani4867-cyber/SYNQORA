import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ThemeToggle, useTheme } from "../context/ThemeContext.jsx";
import { getSwrData, getSwrGen, makeSwrScope, setSwrData } from "../swrCache.js";
import {
  compareSampleOutput,
  ConfirmModal,
  formatCheckerMode,
  formatExecutionMode,
  formatFunctionSignature,
  formatRunOutcome,
  formatSampleCall,
  formatVerdict,
  InlineCodeText,
  inspectStdinWarnings,
  normalizeSampleOutput,
  programDefinesFunction,
  programReadsStdin,
  SkeletonRows,
  useToast,
  utf8ByteLength,
  verdictBadgeClass,
} from "../components/UiHelpers.jsx";

const MonacoEditor = lazy(() => import("@monaco-editor/react"));

const PRACTICE_MONACO_OPTIONS = {
  minimap: { enabled: false },
  fontSize: 14,
  automaticLayout: true,
  scrollBeyondLastLine: false,
  smoothScrolling: false,
  codeLens: false,
  links: false,
  glyphMargin: false,
  overviewRulerLanes: 0,
  hideCursorInOverviewRuler: true,
  stickyScroll: { enabled: false },
  renderValidationDecorations: "off",
  foldingStrategy: "indentation",
  quickSuggestions: { other: true, comments: false, strings: false },
};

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

const RUN_POLL_DEADLINE_MS = 60_000;
const SUBMISSION_POLL_DEADLINE_MS = 90_000;

function sleepAbortable(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      cleanup();
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      cleanup();
      reject(new DOMException("Aborted", "AbortError"));
    };
    const cleanup = () => {
      signal?.removeEventListener("abort", onAbort);
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export default function PracticeWorkspace() {
  const { id } = useParams();
  const { user, sessionMode, loading: authLoading, runnerConfigured, readyChecked, refreshReady } = useAuth();
  const { isDark } = useTheme();
  const swrScope = makeSwrScope(user, sessionMode);
  const toast = useToast();
  const initialProb = getSwrData(swrScope, `/api/problems/${id}`, 60000)?.problem || null;
  const [problem, setProblem] = useState(initialProb);
  const [language, setLanguage] = useState(initialProb?.allowed_languages?.[0] || "python");
  // Blank start guarantee: ALWAYS empty string initially (zero source characters).
  const [source, setSource] = useState("");
  const [revision, setRevision] = useState(0);
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | retry
  const [inputMode, setInputMode] = useState("sample"); // sample | custom
  const [selectedSampleIdx, setSelectedSampleIdx] = useState(0);
  const [showEscapedSample, setShowEscapedSample] = useState(false);
  const [customStdin, setCustomStdin] = useState("");
  const [customInputErr, setCustomInputErr] = useState("");
  const [consoleOut, setConsoleOut] = useState(null);
  const [subResult, setSubResult] = useState(null);
  const [lastRunMeta, setLastRunMeta] = useState({ input_source: "custom", sample_index: null, stdin: "" });
  const [lastJob, setLastJob] = useState(null); // { kind: "run"|"submit", id }
  const [checkingRunner, setCheckingRunner] = useState(false);
  const [usePlainEditor, setUsePlainEditor] = useState(false);
  const [splitPct, setSplitPct] = useState(44);
  const [busyAction, setBusyAction] = useState("");
  const [statusNote, setStatusNote] = useState("");
  const [clearModalOpen, setClearModalOpen] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState(-1);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!initialProb);

  const saveTimerRef = useRef(null);
  const draftDirtyRef = useRef(false);
  const revRef = useRef(0);
  const sourceRef = useRef("");
  const customStdinRef = useRef("");
  const customStdinElRef = useRef(null);
  const inputModeRef = useRef("sample");
  const selectedSampleIdxRef = useRef(0);
  const problemRef = useRef(null);
  const ctxRef = useRef({ id, language });
  const busyRef = useRef(false);
  const pollAbortRef = useRef(null);
  const actionSeqRef = useRef(0);
  const handleRunRef = useRef(null);

  revRef.current = revision;
  sourceRef.current = source;
  customStdinRef.current = customStdin;
  inputModeRef.current = inputMode;
  selectedSampleIdxRef.current = selectedSampleIdx;
  problemRef.current = problem;
  ctxRef.current = { id, language };

  const cancelActivePoll = useCallback(() => {
    actionSeqRef.current += 1;
    if (pollAbortRef.current) {
      pollAbortRef.current.abort();
      pollAbortRef.current = null;
    }
    busyRef.current = false;
  }, []);

  // Cancel any in-flight poll on unmount.
  useEffect(() => () => cancelActivePoll(), [cancelActivePoll]);

  // Re-check runner readiness when entering workspace if not yet confirmed configured.
  const recheckRunner = useCallback(async () => {
    setCheckingRunner(true);
    try {
      await refreshReady?.();
    } finally {
      setCheckingRunner(false);
    }
  }, [refreshReady]);

  useEffect(() => {
    if (!runnerConfigured) {
      refreshReady?.();
    }
  }, [id, runnerConfigured, refreshReady]);

  // Load problem metadata (public fields only — never hidden tests).
  useEffect(() => {
    cancelActivePoll();
    setConsoleOut(null);
    setSubResult(null);
    setLastJob(null);
    setBusyAction("");
    setStatusNote("");
    const probPath = `/api/problems/${id}`;
    const cachedRes = getSwrData(swrScope, probPath, 60000);
    if (cachedRes?.problem) {
      setProblem(cachedRes.problem);
      setLoading(false);
      if (cachedRes.problem.allowed_languages?.length && !cachedRes.problem.allowed_languages.includes(ctxRef.current.language)) {
        setLanguage(cachedRes.problem.allowed_languages[0]);
      }
      setSelectedSampleIdx(0);
      setShowEscapedSample(false);
      setCustomStdin("");
      customStdinRef.current = "";
    } else if (problemRef.current?.id !== id) {
      setLoading(true);
    }
    const gen = getSwrGen();
    let active = true;
    async function loadProb() {
      setError("");
      try {
        const res = await apiRequest(probPath);
        if (gen === getSwrGen()) setSwrData(swrScope, probPath, res);
        if (!active) return;
        const p = res.problem;
        setProblem(p);
        if (p.allowed_languages?.length && !p.allowed_languages.includes(ctxRef.current.language)) {
          setLanguage(p.allowed_languages[0]);
        }
        // Keep Sample Input and Custom Input completely separate; never silently copy or modify either.
        if (!cachedRes?.problem) {
          setSelectedSampleIdx(0);
          setShowEscapedSample(false);
          setCustomStdin("");
          customStdinRef.current = "";
        }
        if (!cachedRes?.problem) {
          setCustomInputErr("");
          const initialMode = p.sample_cases?.length ? "sample" : "custom";
          inputModeRef.current = initialMode;
          setInputMode(initialMode);
        }
      } catch (err) {
        if (active && !cachedRes?.problem) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    loadProb();
    return () => {
      active = false;
    };
  }, [id, swrScope, cancelActivePoll]);

  // Cancel any pending debounced save immediately on problem/language switch so drafts never cross-contaminate.
  useEffect(() => {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    let active = true;
    draftDirtyRef.current = false;
    async function loadDraft() {
      setSource("");
      setRevision(0);
      setSaveState("idle");
      if (!user) return;
      try {
        const res = await apiRequest(
          `/api/drafts?context_type=practice&context_id=global&problem_id=${id}&language=${language}`
        );
        if (!active || draftDirtyRef.current) return;
        setSource(res.draft.source || "");
        setRevision(res.draft.revision || 0);
        setSaveState(res.draft.revision > 0 ? "saved" : "idle");
      } catch {
        if (active && !draftDirtyRef.current) setSaveState("idle");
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

  // Ctrl+S / Cmd+S immediate draft save; Ctrl+Enter / Cmd+Enter runs code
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
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        handleRunRef.current?.();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [user, persistDraft, toast]);

  function handleCodeChange(nextVal) {
    const val = nextVal ?? "";
    sourceRef.current = val;
    draftDirtyRef.current = true;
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
    sourceRef.current = "";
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

  async function pollRun(runId, seq, signal) {
    const start = Date.now();
    let delay = 200;
    while (Date.now() - start < RUN_POLL_DEADLINE_MS) {
      await sleepAbortable(delay, signal);
      const data = await apiRequest(`/api/runs/${runId}`, { signal });
      if (seq !== actionSeqRef.current) return;
      const run = data.run;
      if (run.status === "running") {
        setStatusNote("Compiling & executing code…");
      } else if (run.status === "queued") {
        setStatusNote(run.message || "Waiting for execution runner…");
      }
      if (["completed", "failed"].includes(run.status)) {
        setConsoleOut(run);
        setLastJob(null);
        setStatusNote("");
        return;
      }
      delay = Math.min(800, Math.round(delay * 1.25));
    }
    if (seq === actionSeqRef.current) {
      setConsoleOut({
        status: "pending",
        outcome: "timeout",
        message: "Execution is taking longer than expected. Click Check Status to fetch the latest result.",
      });
      setLastJob({ kind: "run", id: runId });
      setStatusNote("");
    }
  }

  function loadSampleIntoCustom(idx = selectedSampleIdxRef.current) {
    const samples = problemRef.current?.sample_cases || [];
    if (!samples.length) return;
    const safeIdx = Math.max(0, Math.min(samples.length - 1, idx));
    const raw = samples[safeIdx]?.input == null ? "" : String(samples[safeIdx].input);
    customStdinRef.current = raw;
    setCustomStdin(raw);
    setCustomInputErr("");
    selectedSampleIdxRef.current = safeIdx;
    setSelectedSampleIdx(safeIdx);
    inputModeRef.current = "custom";
    setInputMode("custom");
    toast.info(`Loaded Sample ${safeIdx + 1} raw input into Custom Input.`, 1800);
  }

  async function handleRun() {
    if (busyRef.current) return;
    if (!user) {
      toast.warning("Sign in to run or submit code.");
      return;
    }
    const currentSource = sourceRef.current;
    if (!currentSource.trim()) {
      toast.warning("Write a program before running.");
      return;
    }

    const samples = problemRef.current?.sample_cases || [];
    const usingSample = inputModeRef.current === "sample" && samples.length > 0;
    const sampleIdx = usingSample
      ? Math.max(0, Math.min(samples.length - 1, selectedSampleIdxRef.current))
      : null;
    // Read live DOM textarea value when mounted so rapid typing/IME/autofill before React re-render is never lost.
    const liveCustom =
      customStdinElRef.current != null
        ? customStdinElRef.current.value
        : customStdinRef.current;
    // Send exact raw input verbatim — never silently strip or modify characters.
    const runStdin = usingSample
      ? (samples[sampleIdx]?.input == null ? "" : String(samples[sampleIdx].input))
      : liveCustom;
    const inputSource = usingSample ? "sample" : "custom";

    const isStandalone = problemRef.current?.execution_mode === "standalone";
    if (!isStandalone && !usingSample && runStdin.trim() === "" && programReadsStdin(language, currentSource)) {
      const msg =
        samples.length > 0
          ? "Custom Input is empty. Enter input values (e.g. 10 on line 1, 20 on line 2), click Load Sample 1, or switch to the Sample Input tab."
          : "Custom Input is empty. Enter input values (e.g. 10 on line 1, 20 on line 2) before running a program that reads stdin.";
      setCustomInputErr(msg);
      toast.warning(msg);
      customStdinElRef.current?.focus();
      return;
    }
    setCustomInputErr("");

    cancelActivePoll();
    const seq = actionSeqRef.current;
    const controller = new AbortController();
    pollAbortRef.current = controller;
    busyRef.current = true;

    setBusyAction("run");
    setStatusNote(
      usingSample
        ? `Running against Sample ${sampleIdx + 1} input…`
        : "Running with Custom Input (STDIN)…"
    );
    setError("");
    setConsoleOut(null);
    setSubResult(null);
    setLastJob(null);
    setLastRunMeta({ input_source: inputSource, sample_index: sampleIdx, stdin: runStdin });
    try {
      const reqBody = usingSample
        ? { problem_id: id, language, source: currentSource, input_source: "sample", sample_index: sampleIdx, stdin: runStdin }
        : { problem_id: id, language, source: currentSource, input_source: "custom", stdin: runStdin };
      const res = await apiRequest("/api/runs", {
        method: "POST",
        body: reqBody,
        signal: controller.signal,
      });
      if (seq !== actionSeqRef.current) return;
      const runId = res.job_id || res.run?.id;
      setLastJob({ kind: "run", id: runId });
      if (res.run && ["completed", "failed"].includes(res.run.status)) {
        setConsoleOut(res.run);
        setLastJob(null);
        setStatusNote("");
      } else {
        await pollRun(runId, seq, controller.signal);
      }
    } catch (err) {
      if (err.name === "AbortError" || seq !== actionSeqRef.current) return;
      if (err.code === "runner_unavailable") {
        refreshReady?.();
      }
      setError(err.message);
      setConsoleOut({
        status: "failed",
        outcome: "infra_error",
        message: err.message,
      });
      toast.error(err.message);
    } finally {
      if (seq === actionSeqRef.current) {
        busyRef.current = false;
        pollAbortRef.current = null;
        setBusyAction("");
        setStatusNote("");
      }
    }
  }

  handleRunRef.current = handleRun;

  async function pollSubmission(subId, seq, signal) {
    const start = Date.now();
    let delay = 250;
    while (Date.now() - start < SUBMISSION_POLL_DEADLINE_MS) {
      await sleepAbortable(delay, signal);
      const data = await apiRequest(`/api/submissions/${subId}`, { signal });
      if (seq !== actionSeqRef.current) return;
      const sub = data.submission;
      setSubResult(sub);
      if (sub.status === "grading") {
        setStatusNote("Grading against hidden test cases…");
      } else if (sub.status === "queued") {
        setStatusNote("Queued for grading…");
      }
      if (["graded", "infra_error", "failed"].includes(sub.status)) {
        setLastJob(null);
        setStatusNote("");
        if (sub.verdict === "accepted") {
          toast.success(`Accepted! Passed ${sub.passed_count} / ${sub.total_count} test cases.`);
        } else if (sub.verdict === "compile_error") {
          toast.error("Compilation error. Check compiler output below.");
        }
        return;
      }
      delay = Math.min(1000, Math.round(delay * 1.2));
    }
    if (seq === actionSeqRef.current) {
      setLastJob({ kind: "submit", id: subId });
      setStatusNote("Grading is still running on the server. Click Check Status to refresh.");
    }
  }

  async function handleSubmit() {
    if (busyRef.current) return;
    if (!user) {
      toast.warning("Sign in to submit code for grading.");
      return;
    }
    const currentSource = sourceRef.current;
    if (!currentSource.trim()) {
      toast.warning("Write a program before submitting.");
      return;
    }
    cancelActivePoll();
    const seq = actionSeqRef.current;
    const controller = new AbortController();
    pollAbortRef.current = controller;
    busyRef.current = true;

    setBusyAction("submit");
    setStatusNote("Creating submission…");
    setError("");
    setConsoleOut(null);
    setSubResult(null);
    setLastJob(null);
    const reqId = (crypto.randomUUID && crypto.randomUUID()) || `${Date.now()}-${Math.random()}`;
    try {
      const res = await apiRequest("/api/submissions", {
        method: "POST",
        body: { problem_id: id, language, source: currentSource, client_request_id: reqId },
        signal: controller.signal,
      });
      if (seq !== actionSeqRef.current) return;
      const sub = res.submission;
      setSubResult(sub);
      setLastJob({ kind: "submit", id: sub.id });
      if (["graded", "infra_error", "failed"].includes(sub.status)) {
        setLastJob(null);
        setStatusNote("");
        if (sub.verdict === "accepted") {
          toast.success(`Accepted! Passed ${sub.passed_count} / ${sub.total_count} test cases.`);
        } else if (sub.verdict === "compile_error") {
          toast.error("Compilation error. Check compiler output below.");
        }
      } else {
        setStatusNote("Queued for grading…");
        await pollSubmission(sub.id, seq, controller.signal);
      }
    } catch (err) {
      if (err.name === "AbortError" || seq !== actionSeqRef.current) return;
      if (err.code === "runner_unavailable") {
        refreshReady?.();
      }
      setError(err.message);
      toast.error(err.message);
    } finally {
      if (seq === actionSeqRef.current) {
        busyRef.current = false;
        pollAbortRef.current = null;
        setBusyAction("");
      }
    }
  }

  async function handleCheckPendingStatus() {
    if (!lastJob || busyRef.current) return;
    cancelActivePoll();
    const seq = actionSeqRef.current;
    const controller = new AbortController();
    pollAbortRef.current = controller;
    busyRef.current = true;
    setBusyAction(lastJob.kind === "run" ? "run" : "submit");
    setStatusNote("Checking latest status…");
    try {
      if (lastJob.kind === "run") {
        await pollRun(lastJob.id, seq, controller.signal);
      } else {
        await pollSubmission(lastJob.id, seq, controller.signal);
      }
    } catch (err) {
      if (err.name !== "AbortError" && seq === actionSeqRef.current) {
        setError(err.message);
      }
    } finally {
      if (seq === actionSeqRef.current) {
        busyRef.current = false;
        pollAbortRef.current = null;
        setBusyAction("");
      }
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
  const sampleCases = problem?.sample_cases || [];
  const safeSampleIdx = sampleCases.length ? Math.max(0, Math.min(sampleCases.length - 1, selectedSampleIdx)) : 0;
  const activeSampleInput = sampleCases[safeSampleIdx]?.input == null ? "" : String(sampleCases[safeSampleIdx].input);
  const activeSampleDisplay = activeSampleInput.endsWith("\n") ? activeSampleInput.slice(0, -1) : activeSampleInput;
  const activeSampleLineCount = activeSampleDisplay ? activeSampleDisplay.split("\n").length : 0;
  const activeSampleBytes = utf8ByteLength(activeSampleInput);
  const activeSampleWarnings = inspectStdinWarnings(activeSampleInput);
  const customLineCount = customStdin ? customStdin.split("\n").length : 0;
  const customBytes = utf8ByteLength(customStdin);
  const customWarnings = inspectStdinWarnings(customStdin);

  const exactRunSource = consoleOut?.input_source || lastRunMeta.input_source || "custom";
  const exactRunSampleIdx =
    exactRunSource === "sample"
      ? (typeof consoleOut?.sample_index === "number" ? consoleOut.sample_index : (lastRunMeta.sample_index ?? 0))
      : null;
  const exactRunStdin =
    typeof consoleOut?.stdin === "string" ? consoleOut.stdin : String(lastRunMeta.stdin ?? "");
  const exactRunBytes =
    typeof consoleOut?.stdin_bytes === "number" ? consoleOut.stdin_bytes : utf8ByteLength(exactRunStdin);
  const exactRunSourceLabel =
    exactRunSource === "sample"
      ? `Sample ${(exactRunSampleIdx ?? 0) + 1} Input`
      : "Custom Input";
  const exactRunWarnings = inspectStdinWarnings(exactRunStdin);
  const stdinPreviewMismatch =
    exactRunStdin.length > 0 && exactRunStdin.length <= 160
      ? JSON.stringify(exactRunStdin)
      : exactRunStdin
        ? `${JSON.stringify(exactRunStdin.slice(0, 160))}…`
        : '"" (empty)';

  const matchedSampleIdx =
    consoleOut && ["ok", "completed"].includes(consoleOut.outcome) && sampleCases.length
      ? exactRunSource === "sample" && exactRunSampleIdx !== null && exactRunSampleIdx < sampleCases.length
        ? exactRunSampleIdx
        : sampleCases.findIndex(
          (c) =>
            String(c.input ?? "").replace(/\r\n/g, "\n").trim() ===
            String(exactRunStdin ?? "").replace(/\r\n/g, "\n").trim()
        )
      : -1;
  const matchedSamplePass =
    matchedSampleIdx >= 0
      ? compareSampleOutput(
        consoleOut.stdout,
        problem.sample_cases[matchedSampleIdx].output,
        problem.checker_mode,
        problem.checker_config
      )
      : null;

  let sampleDiffHint = "";
  let sampleWhitespaceDetail = "";
  if (matchedSampleIdx >= 0 && matchedSamplePass === false) {
    const actualNorm = normalizeSampleOutput(consoleOut.stdout, problem.checker_mode);
    const expectedNorm = normalizeSampleOutput(problem.sample_cases[matchedSampleIdx].output, problem.checker_mode);
    if (!actualNorm.trim()) {
      sampleDiffHint = "Your program produced no output. Make sure you print the final answer to stdout.";
    } else if (actualNorm.trim() === expectedNorm.trim() || actualNorm.replace(/\s+/g, " ").trim() === expectedNorm.replace(/\s+/g, " ").trim()) {
      sampleDiffHint = "Whitespace mismatch: remove extra spaces, leading spaces, or blank lines.";
      sampleWhitespaceDetail = `Actual: ${JSON.stringify(actualNorm)} vs Expected: ${JSON.stringify(expectedNorm)}`;
    } else if (actualNorm.toLowerCase().trim() === expectedNorm.toLowerCase().trim()) {
      sampleDiffHint = "Letter-case mismatch: match exact uppercase/lowercase spelling.";
    } else if (expectedNorm.trim() && actualNorm.includes(expectedNorm.trim())) {
      sampleDiffHint = "Extra text printed: output ONLY the answer (avoid prompt strings in input() or labels like 'Sum =').";
    } else {
      sampleDiffHint = "Output does not match the sample's expected output. Check your logic and output format.";
    }
  }

  const submissionScorePct = subResult
    ? typeof subResult.score_percent === "number"
      ? subResult.score_percent
      : subResult.total_count > 0
        ? Math.round((subResult.passed_count / subResult.total_count) * 1000) / 10
        : 0
    : 0;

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

  const runBlocked = readyChecked && !runnerConfigured;

  return (
    <div className="cz-workspace">
      <header className="cz-ws-header">
        <div className="cz-ws-header-left">
          <Link to="/problems" className="cz-btn cz-btn-secondary cz-btn-sm cz-ws-back">
            <ArrowLeft size={14} /> Library
          </Link>
          <strong className="cz-ws-title" title={problem.title}>
            {problem.title}
          </strong>
          <span className={`cz-badge cz-badge-${problem.difficulty}`}>{problem.difficulty}</span>
        </div>

        <div className="cz-ws-header-actions">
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
          <ThemeToggle compact />
          <button
            type="button"
            className="cz-btn cz-btn-secondary cz-btn-sm"
            disabled={runBlocked || !readyChecked || authLoading || Boolean(busyAction)}
            onClick={handleRun}
            title={
              authLoading
                ? "Checking session status…"
                : !readyChecked
                  ? "Checking execution runner status…"
                  : runBlocked
                    ? "Isolated runner not configured yet"
                    : "Run code with Custom Input STDIN (Ctrl+Enter)"
            }
          >
            {busyAction === "run" ? <Loader2 size={14} className="cz-spin" /> : <Play size={14} />}
            {busyAction === "run" ? "Running…" : "Run Code"}
          </button>
          <button
            type="button"
            className="cz-btn cz-btn-primary cz-btn-sm"
            disabled={runBlocked || !readyChecked || authLoading || Boolean(busyAction)}
            onClick={handleSubmit}
            title={
              authLoading
                ? "Checking session status…"
                : !readyChecked
                  ? "Checking execution runner status…"
                  : runBlocked
                    ? "Isolated runner not configured yet"
                    : "Submit solution against hidden test cases"
            }
          >
            {busyAction === "submit" ? <Loader2 size={14} className="cz-spin" /> : <Send size={14} />}
            {busyAction === "submit" ? "Submitting…" : "Submit Solution"}
          </button>
        </div>
      </header>

      <div className="cz-ws-body">
        <section className="cz-ws-left" style={{ width: `${splitPct}%` }} aria-label="Problem statement">
          {runBlocked && (
            <div className="cz-alert cz-alert-warning" style={{ marginBottom: 14, justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 8, flex: "1 1 200px" }}>
                <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  Execution is currently unavailable because no isolated runner credential (<code>ONLINECOMPILER_API_KEY</code> or <code>RUNNER_URL</code>) is configured. Draft saving still works normally.
                </div>
              </div>
              <button
                type="button"
                className="cz-btn cz-btn-secondary cz-btn-sm"
                disabled={checkingRunner}
                onClick={recheckRunner}
              >
                <RefreshCw size={13} className={checkingRunner ? "cz-spin" : ""} /> Re-check
              </button>
            </div>
          )}
          {error && <div className="cz-alert cz-alert-error" role="alert" style={{ marginBottom: 14 }}>{error}</div>}

          <h1 style={{ fontSize: "1.3rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{problem.title}</h1>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: "0.8rem", color: "var(--cz-text-muted)", margin: "6px 0 18px" }}>
            <span>Topic: {problem.topic}</span>
            <span>Mode: {formatExecutionMode(problem.execution_mode)}</span>
            <span>Time: {(problem.time_limit_ms / 1000).toFixed(1)} s</span>
            <span>Memory: {problem.memory_limit_mb} MB</span>
            <span>Checker: {formatCheckerMode(problem.checker_mode, problem.checker_config)}</span>
          </div>

          <p style={{ whiteSpace: "pre-wrap", fontSize: "0.93rem", lineHeight: 1.65, color: "var(--cz-text)" }}>
            <InlineCodeText text={problem.statement} />
          </p>

          {problem.execution_mode === "standalone" && (
            <div className="cz-alert cz-alert-info" style={{ marginTop: 16 }}>
              <div>
                <strong>Standalone mode:</strong> Write any complete program (variables, one-liner, loop, function, or class) that prints the expected output. No <code>input()</code> or predefined template is required.
              </div>
            </div>
          )}

          {problem.function_spec && !["standalone", "stdin"].includes(problem.execution_mode) && (
            <div className="cz-alert cz-alert-info" style={{ marginTop: 16 }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                  <strong>
                    {problem.execution_mode === "function"
                      ? "Function mode (required for this problem):"
                      : "Function mode (recommended — no manual input needed):"}
                  </strong>
                  <button
                    type="button"
                    className="cz-btn cz-btn-secondary cz-btn-sm"
                    style={{ padding: "3px 8px", fontSize: "0.75rem" }}
                    onClick={() => copySample(formatFunctionSignature(language, problem.function_spec), 999)}
                  >
                    {copiedIdx === 999 ? <><Check size={12} /> Copied</> : <><Copy size={12} /> Copy signature</>}
                  </button>
                </div>
                <pre className="cz-sample-box" style={{ marginTop: 8, padding: "8px 10px" }}>
                  {formatFunctionSignature(language, problem.function_spec)}
                </pre>
                <div style={{ marginTop: 6, fontSize: "0.8rem", color: "var(--cz-text-secondary)" }}>
                  {formatSampleCall(problem.function_spec, sampleCases[0]) && (
                    <>Example call: <code className="cz-inline-code">{formatSampleCall(problem.function_spec, sampleCases[0])}</code> · </>
                  )}
                  Return the result for <strong>any</strong> input passed in (hidden tests check edge cases automatically).
                  {problem.execution_mode !== "function" && <> Full <code>stdin/stdout</code> programs also work.</>}
                </div>
              </div>
            </div>
          )}

          {((!problem.function_spec || ["standalone", "stdin"].includes(problem.execution_mode)) || language === "java") && (
            <div className="cz-alert cz-alert-info" style={{ marginTop: 12 }}>
              <div>
                <strong>Java requirement:</strong> Use <code>class Solution</code> (function mode) or public class <code>Main</code> with <code>public static void main(String[] args)</code>. Every language starts completely blank. <strong>Output tip:</strong> return or print only the final answer (no prompts like <code>input(&quot;Enter: &quot;)</code> or labels like <code>Sum =</code>).
              </div>
            </div>
          )}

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
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <strong style={{ fontSize: "0.82rem" }}>Sample {idx + 1}</strong>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="cz-btn cz-btn-soft cz-btn-sm"
                    style={{ padding: "3px 8px", fontSize: "0.75rem" }}
                    onClick={() => loadSampleIntoCustom(idx)}
                  >
                    Load into Custom Input
                  </button>
                  <button
                    type="button"
                    className="cz-btn cz-btn-secondary cz-btn-sm"
                    style={{ padding: "3px 8px", fontSize: "0.75rem" }}
                    onClick={() => copySample(c.input, idx)}
                  >
                    {copiedIdx === idx ? <><Check size={12} /> Copied</> : <><Copy size={12} /> Copy input</>}
                  </button>
                </div>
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
            <div className="cz-editor-toolbar-left">
              <label htmlFor="practice-lang" className="sr-only">Language</label>
              <select
                id="practice-lang"
                className="cz-select cz-editor-lang"
                value={language}
                disabled={Boolean(busyAction)}
                onChange={(e) => setLanguage(e.target.value)}
              >
                {(problem.allowed_languages || ["python", "c", "cpp", "java"]).map((l) => (
                  <option key={l} value={l}>{LANG_LABELS[l] || l}</option>
                ))}
              </select>
              <button
                type="button"
                className="cz-btn cz-btn-secondary cz-btn-sm cz-editor-fallback-btn"
                aria-pressed={usePlainEditor}
                onClick={() => setUsePlainEditor((v) => !v)}
              >
                {usePlainEditor ? "Use Monaco Editor" : "Plain Textarea Fallback"}
              </button>
              <span className="cz-editor-stats">
                {source.length} chars · {lineCount} {lineCount === 1 ? "line" : "lines"}
              </span>
            </div>
            <button
              type="button"
              className="cz-btn cz-btn-secondary cz-btn-sm cz-editor-clear-btn"
              disabled={Boolean(busyAction)}
              onClick={() => setClearModalOpen(true)}
            >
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
                  background: "var(--cz-surface)",
                  color: "var(--cz-text)",
                }}
              />
            ) : (
              <Suspense
                fallback={
                  <textarea
                    aria-label="Source code editor fallback"
                    value={source}
                    onChange={(e) => handleCodeChange(e.target.value)}
                    style={{ width: "100%", height: "100%", border: "none", padding: 14, fontFamily: "var(--cz-font-mono)", background: "var(--cz-surface)", color: "var(--cz-text)" }}
                  />
                }
              >
                <MonacoEditor
                  height="100%"
                  language={MONACO_LANG_MAP[language] || "plaintext"}
                  theme={isDark ? "vs-dark" : "light"}
                  value={source}
                  onChange={handleCodeChange}
                  options={PRACTICE_MONACO_OPTIONS}
                />
              </Suspense>
            )}
          </div>

          <div className="cz-console">
            <div className="cz-ide-pane" aria-label="Program Input panel">
              <div className="cz-ide-pane-header">
                <div className="cz-ide-tabs" role="tablist" aria-label="Input source">
                  {sampleCases.length > 0 && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={inputMode === "sample"}
                      className={`cz-ide-tab ${inputMode === "sample" ? "active" : ""}`}
                      onClick={() => {
                        inputModeRef.current = "sample";
                        setInputMode("sample");
                        setCustomInputErr("");
                      }}
                    >
                      <Terminal size={12} aria-hidden="true" />
                      Sample Input
                    </button>
                  )}
                  <button
                    type="button"
                    role="tab"
                    aria-selected={inputMode === "custom"}
                    className={`cz-ide-tab ${inputMode === "custom" ? "active" : ""}`}
                    onClick={() => {
                      inputModeRef.current = "custom";
                      setInputMode("custom");
                    }}
                  >
                    Custom Input
                  </button>
                </div>

                {inputMode === "sample" && sampleCases.length > 0 ? (
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    {sampleCases.length > 1 && (
                      <select
                        aria-label="Select sample case"
                        className="cz-select"
                        style={{ width: "auto", padding: "2px 6px", fontSize: "0.72rem" }}
                        value={safeSampleIdx}
                        onChange={(e) => {
                          const nextIdx = Number(e.target.value);
                          selectedSampleIdxRef.current = nextIdx;
                          setSelectedSampleIdx(nextIdx);
                        }}
                      >
                        {sampleCases.map((_, idx) => (
                          <option key={idx} value={idx}>Sample {idx + 1}</option>
                        ))}
                      </select>
                    )}
                    <span className="cz-ide-pane-meta">
                      {activeSampleBytes > 0 ? `${activeSampleBytes} B · ${activeSampleLineCount} ${activeSampleLineCount === 1 ? "line" : "lines"}` : "Empty"}
                    </span>
                    <button
                      type="button"
                      className="cz-btn cz-btn-secondary cz-btn-sm"
                      style={{ padding: "2px 7px", fontSize: "0.72rem" }}
                      aria-pressed={showEscapedSample}
                      onClick={() => setShowEscapedSample((v) => !v)}
                      title="Inspect raw escaped characters (newlines, tabs, invisible Unicode)"
                    >
                      {showEscapedSample ? "Raw" : "Escaped"}
                    </button>
                    <button
                      type="button"
                      className="cz-btn cz-btn-soft cz-btn-sm"
                      style={{ padding: "2px 7px", fontSize: "0.72rem" }}
                      onClick={() => loadSampleIntoCustom(safeSampleIdx)}
                    >
                      Load into Custom Input
                    </button>
                  </div>
                ) : (
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <span className="cz-ide-pane-meta">
                      {customStdin.length > 0 ? `${customBytes} B · ${customLineCount} ${customLineCount === 1 ? "line" : "lines"}` : "Empty"}
                    </span>
                    {sampleCases.length > 0 && (
                      <button
                        type="button"
                        className="cz-btn cz-btn-soft cz-btn-sm"
                        style={{ padding: "2px 7px", fontSize: "0.72rem" }}
                        onClick={() => loadSampleIntoCustom(safeSampleIdx)}
                      >
                        Load Sample {safeSampleIdx + 1}
                      </button>
                    )}
                    <button
                      type="button"
                      className="cz-btn cz-btn-secondary cz-btn-sm"
                      style={{ padding: "2px 7px", fontSize: "0.72rem" }}
                      disabled={!customStdin}
                      onClick={() => {
                        customStdinRef.current = "";
                        setCustomStdin("");
                      }}
                      title="Clear custom input"
                    >
                      <Trash2 size={11} /> Clear
                    </button>
                  </div>
                )}
              </div>

              {inputMode === "sample" && sampleCases.length > 0 ? (
                <>
                  <pre className="cz-ide-sample-pre" aria-label={`Sample ${safeSampleIdx + 1} raw input`}>
                    {showEscapedSample ? JSON.stringify(activeSampleInput) : (activeSampleInput || "(empty)")}
                  </pre>
                  {activeSampleWarnings.length > 0 && (
                    <div className="cz-ide-input-warn" role="alert">
                      <strong>Sample {safeSampleIdx + 1} input format warning:</strong> {activeSampleWarnings.join(" ")} Raw stored value: <code>{JSON.stringify(activeSampleInput)}</code>. Fix in Question Bank → Edit, or click <strong>Load into Custom Input</strong> to test clean values.
                    </div>
                  )}
                  <div className="cz-ide-pane-foot">
                    Runs the exact raw Sample {safeSampleIdx + 1} input stored in MongoDB without modifying it. Switch to Custom Input to type your own.
                  </div>
                </>
              ) : (
                <>
                  <label htmlFor="custom-stdin" className="sr-only">Custom Input (STDIN)</label>
                  <textarea
                    id="custom-stdin"
                    ref={customStdinElRef}
                    rows={5}
                    className="cz-ide-stdin"
                    value={customStdin}
                    spellCheck={false}
                    autoComplete="off"
                    autoCorrect="off"
                    autoCapitalize="off"
                    onChange={(e) => {
                      customStdinRef.current = e.target.value;
                      setCustomStdin(e.target.value);
                      if (customInputErr) setCustomInputErr("");
                    }}
                    placeholder={"Enter raw program input here (supports multiple lines, spaces, tabs, negatives)…\nExample:\n10\n20"}
                  />
                  {customInputErr && (
                    <div className="cz-ide-input-warn is-error" role="alert">
                      <strong>Input required:</strong> {customInputErr}
                    </div>
                  )}
                  {!customInputErr && customStdin.trim() === "" && (
                    <div className="cz-ide-input-warn" role="status">
                      Custom Input is empty. Enter input values above (e.g. <code>10</code> on line 1, <code>20</code> on line 2){sampleCases.length > 0 ? ", click Load Sample 1, or switch to the Sample Input tab." : "."}
                    </div>
                  )}
                  {customWarnings.length > 0 && (
                    <div className="cz-ide-input-warn" role="alert">
                      <strong>Input format notice:</strong> {customWarnings.join(" ")}
                    </div>
                  )}
                  <div className="cz-ide-pane-foot">
                    Custom Input is kept separate from Sample Input and sent verbatim to Java, Python, C &amp; C++ stdin (Ctrl+Enter).
                  </div>
                </>
              )}
            </div>

            <div className="cz-ide-pane" aria-live="polite" aria-label="Output Console">
              <div className="cz-ide-pane-header">
                <span className="cz-ide-pane-title">Output Console</span>
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  {consoleOut && (
                    <>
                      <span className={`cz-badge ${verdictBadgeClass(consoleOut.outcome)}`}>
                        {formatRunOutcome(consoleOut.outcome)}
                      </span>
                      {consoleOut.runtime_ms != null && (
                        <span className="cz-ide-pane-meta">{consoleOut.runtime_ms} ms</span>
                      )}
                      {consoleOut.memory_kb != null && (
                        <span className="cz-ide-pane-meta">{consoleOut.memory_kb} KB</span>
                      )}
                      <span className="cz-ide-pane-meta" title="Exact input source and byte length sent to compiler">
                        {exactRunSource === "sample" ? `Sample ${(exactRunSampleIdx ?? 0) + 1}` : "Custom"}: {exactRunBytes} B
                      </span>
                    </>
                  )}
                  {lastJob && !busyAction && (
                    <button
                      type="button"
                      className="cz-btn cz-btn-secondary cz-btn-sm"
                      style={{ padding: "2px 8px", fontSize: "0.72rem" }}
                      onClick={handleCheckPendingStatus}
                    >
                      <RefreshCw size={11} /> Check Status
                    </button>
                  )}
                </div>
              </div>
              <div className="cz-sample-box cz-console-output">
                {busyAction && !consoleOut && (!subResult || ["queued", "grading"].includes(subResult.status)) && (
                  <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--cz-primary)", fontFamily: "var(--cz-font-sans)", fontWeight: 500 }}>
                    <Loader2 size={16} className="cz-spin" />
                    <span>{statusNote || (busyAction === "run" ? "Executing code…" : "Grading against hidden test cases…")}</span>
                  </div>
                )}

                {!busyAction && !consoleOut && !subResult && (
                  <span style={{ color: "var(--cz-text-muted)", fontFamily: "var(--cz-font-sans)" }}>
                    Enter input and click Run Code, or click Submit Solution to grade against hidden test cases.
                  </span>
                )}

                {consoleOut && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <details className="cz-ide-stdin-details">
                      <summary>Input sent ({exactRunSourceLabel}, {exactRunBytes} B)</summary>
                      <pre>{JSON.stringify(exactRunStdin)}</pre>
                    </details>

                    {matchedSampleIdx >= 0 && (
                      <div className="cz-verdict-row">
                        <span className={`cz-badge ${matchedSamplePass ? "cz-badge-success" : "cz-badge-danger"}`}>
                          {matchedSamplePass ? (
                            <><CheckCircle2 size={12} /> Matches Sample {matchedSampleIdx + 1}</>
                          ) : (
                            <><XCircle size={12} /> Differs from Sample {matchedSampleIdx + 1}</>
                          )}
                        </span>
                      </div>
                    )}

                    {matchedSampleIdx >= 0 && matchedSamplePass === true && problem?.execution_mode !== "standalone" && exactRunStdin.trim() !== "" && source.trim() !== "" && !programReadsStdin(language, source) && !programDefinesFunction(language, source, problem?.function_spec) && (
                      <div className="cz-ide-input-warn" role="note" style={{ borderRadius: 6, border: "1px solid rgba(245, 158, 11, 0.35)" }}>
                        <strong>Heads up:</strong> Your code does not read input or define a function. Hardcoded values (like <code>n = 3</code>) can match Sample {matchedSampleIdx + 1} but will fail hidden test cases on Submit{problem?.function_spec ? <> — define <code>{formatFunctionSignature(language, problem.function_spec)}</code> and <code>return</code> the answer, or read <code>stdin</code>.</> : <> — read input dynamically (e.g. <code>input()</code>, <code>scanf</code>, <code>cin</code>, or <code>Scanner</code>).</>}
                      </div>
                    )}

                    {consoleOut.compile_output && (
                      <div>
                        <strong style={{ fontSize: "0.78rem", color: "var(--cz-danger)" }}>Compiler Output:</strong>
                        <pre className="cz-console-pre error">{consoleOut.compile_output}</pre>
                      </div>
                    )}

                    {consoleOut.stdout ? (
                      <div>
                        <strong style={{ fontSize: "0.78rem" }}>Output (stdout):</strong>
                        <pre className="cz-console-pre">{consoleOut.stdout}</pre>
                      </div>
                    ) : (
                      ["ok", "completed"].includes(consoleOut.outcome) && (
                        <div style={{ fontSize: "0.8rem", color: "var(--cz-text-muted)", fontFamily: "var(--cz-font-sans)" }}>
                          (no output)
                        </div>
                      )
                    )}

                    {consoleOut.stderr && (
                      <div>
                        <strong style={{ fontSize: "0.78rem", color: "var(--cz-danger)" }}>Errors (stderr):</strong>
                        <pre className="cz-console-pre error">{consoleOut.stderr}</pre>
                        {consoleOut.stderr.includes("InputMismatchException") && (
                          <div style={{ fontSize: "0.79rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-warning)", marginTop: 4 }}>
                            Tip: <code>Scanner.nextInt()</code> received non-integer text from <strong>{exactRunSourceLabel}</strong>. Raw input sent: <code className="cz-inline-code">{stdinPreviewMismatch}</code>.
                            {exactRunWarnings.length > 0 && <> {exactRunWarnings.join(" ")}</>}
                            {exactRunSource === "sample"
                              ? " Fix this sample input in Question Bank → Edit, or click Load into Custom Input to test plain numbers."
                              : " Remove labels, commas, or extra words and enter plain numbers (e.g., 10 on line 1, 20 on line 2)."}
                          </div>
                        )}
                        {(consoleOut.stderr.includes("NoSuchElementException") || consoleOut.stderr.includes("EOFError")) && (
                          <div style={{ fontSize: "0.79rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-warning)", marginTop: 4 }}>
                            Tip: Your program tried to read more input than provided in <strong>{exactRunSourceLabel}</strong> (sent: <code className="cz-inline-code">{stdinPreviewMismatch}</code>).
                          </div>
                        )}
                      </div>
                    )}

                    {consoleOut.message && (
                      <div style={{ fontSize: "0.82rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-text-secondary)" }}>
                        {consoleOut.message}
                      </div>
                    )}

                    {matchedSampleIdx >= 0 && matchedSamplePass === false && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 4 }}>
                        <div>
                          <strong style={{ fontSize: "0.78rem" }}>Expected (Sample {matchedSampleIdx + 1}):</strong>
                          <pre className="cz-console-pre">{problem.sample_cases[matchedSampleIdx].output}</pre>
                        </div>
                        <div style={{ fontSize: "0.8rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-warning)" }}>
                          {sampleDiffHint}
                          {sampleWhitespaceDetail && (
                            <div style={{ fontFamily: "var(--cz-font-mono)", fontSize: "0.76rem", marginTop: 4 }}>
                              {sampleWhitespaceDetail}
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {subResult && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <div className="cz-verdict-row">
                      {subResult.verdict === "accepted" && <CheckCircle2 size={16} color="#16a34a" />}
                      {["queued", "grading"].includes(subResult.status) && busyAction === "submit" && (
                        <Loader2 size={15} className="cz-spin" color="#0055ff" />
                      )}
                      <span className={`cz-badge ${verdictBadgeClass(subResult.verdict || subResult.status)}`}>
                        {formatVerdict(subResult.verdict, subResult.status)}
                      </span>
                      {!["queued", "grading"].includes(subResult.status) && (
                        <strong style={{ fontSize: "0.84rem", fontFamily: "var(--cz-font-sans)" }}>
                          Score: {submissionScorePct}% ({subResult.passed_count} / {subResult.total_count} passed)
                        </strong>
                      )}
                    </div>

                    {["queued", "grading"].includes(subResult.status) && (
                      <div style={{ fontSize: "0.82rem", color: "var(--cz-text-muted)", fontFamily: "var(--cz-font-sans)" }}>
                        {statusNote || `Executing against ${subResult.total_count || "hidden"} test case(s)…`}
                      </div>
                    )}

                    {!["queued", "grading"].includes(subResult.status) && subResult.case_outcomes?.length > 0 && (
                      <div className="cz-case-grid" aria-label="Test case outcomes">
                        {subResult.case_outcomes.map((c) => (
                          <span key={c.case_index} className={`cz-case-pill ${c.verdict}`}>
                            #{c.case_index + 1}: {formatVerdict(c.verdict)}
                            {c.runtime_ms != null ? ` · ${c.runtime_ms}ms` : ""}
                          </span>
                        ))}
                      </div>
                    )}

                    {subResult.compile_error_summary && (
                      <div>
                        <strong style={{ fontSize: "0.78rem", color: "var(--cz-danger)" }}>Compiler Output:</strong>
                        <pre className="cz-console-pre error">{subResult.compile_error_summary}</pre>
                      </div>
                    )}

                    {subResult.verdict === "wrong_answer" && (
                      <div style={{ fontSize: "0.8rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-text-secondary)" }}>
                        {problem?.execution_mode !== "standalone" && sampleCases.some((c) => String(c.input ?? "").trim() !== "") && source.trim() !== "" && !programReadsStdin(language, source) && !programDefinesFunction(language, source, problem?.function_spec) ? (
                          <>
                            <strong>Your code does not define a function or read <code>stdin</code>.</strong> Do not hardcode values like <code>n = 3</code> or <code>a = 10</code> — {problem?.function_spec ? <>define <code>{formatFunctionSignature(language, problem.function_spec)}</code> and <code>return</code> the result</> : <>read test values using <code>input()</code>, <code>scanf</code>, <code>cin</code>, or <code>Scanner</code></>}.
                          </>
                        ) : (
                          <>
                            Output did not match expected output on {subResult.total_count - subResult.passed_count} test case(s). Print or return only the answer (no prompts like <code>input(&quot;Enter: &quot;)</code> or labels like <code>Sum =</code>), check edge cases (0, negatives, large values), and avoid extra spaces or blank lines.
                          </>
                        )}
                      </div>
                    )}

                    {subResult.infra_error && (
                      <div style={{ fontSize: "0.82rem", fontFamily: "var(--cz-font-sans)", color: "var(--cz-warning)" }}>
                        {subResult.error_summary || "Infrastructure fault occurred — not counted as wrong answer."}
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
