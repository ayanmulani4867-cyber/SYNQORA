import { createContext, memo, useCallback, useContext, useEffect, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { AlertCircle, CheckCircle2, Info, ShieldAlert, X } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";

/* ── Toast Notification System ── */
const ToastContext = createContext(null);

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const dismiss = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const push = useCallback(
    (message, type = "info", duration = 3600) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-3), { id, message, type }]);
      if (duration > 0) {
        setTimeout(() => dismiss(id), duration);
      }
      return id;
    },
    [dismiss]
  );

  const api = {
    toast: push,
    success: (m, d) => push(m, "success", d),
    error: (m, d) => push(m, "error", d ?? 4800),
    info: (m, d) => push(m, "info", d),
    warning: (m, d) => push(m, "warning", d ?? 4200),
    dismiss,
  };

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="cz-toast-stack" aria-live="polite" aria-atomic="false">
        {toasts.map((t) => (
          <div key={t.id} className={`cz-toast cz-toast-${t.type}`} role="status">
            <span className="cz-toast-icon" aria-hidden="true">
              {t.type === "success" && <CheckCircle2 size={17} />}
              {t.type === "error" && <AlertCircle size={17} />}
              {t.type === "warning" && <ShieldAlert size={17} />}
              {t.type === "info" && <Info size={17} />}
            </span>
            <span className="cz-toast-msg">{t.message}</span>
            <button
              type="button"
              className="cz-toast-close"
              aria-label="Dismiss notification"
              onClick={() => dismiss(t.id)}
            >
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return {
      toast: () => {},
      success: () => {},
      error: () => {},
      info: () => {},
      warning: () => {},
      dismiss: () => {},
    };
  }
  return ctx;
}

/* ── Accessible In-App Confirmation / Reason Prompt Modal ── */
export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  danger = false,
  inputLabel = "",
  inputPlaceholder = "",
  inputRequired = false,
  minInputLength = 0,
  busy = false,
  onConfirm,
  onCancel,
}) {
  const [text, setText] = useState("");
  const [localError, setLocalError] = useState("");

  useEffect(() => {
    if (open) {
      setText("");
      setLocalError("");
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onKey(e) {
      if (e.key === "Escape" && !busy) onCancel?.();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onCancel]);

  if (!open) return null;

  function submit(e) {
    e?.preventDefault();
    if (inputLabel) {
      const cleaned = text.trim();
      if (inputRequired && !cleaned) {
        setLocalError("Please enter a reason to continue.");
        return;
      }
      if (minInputLength > 0 && cleaned.length < minInputLength) {
        setLocalError(`Please enter at least ${minInputLength} characters.`);
        return;
      }
      onConfirm?.(cleaned);
      return;
    }
    onConfirm?.();
  }

  return (
    <div
      className="cz-modal-overlay"
      role="dialog"
      aria-modal="true"
      aria-labelledby="cz-confirm-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel?.();
      }}
    >
      <form className="cz-modal cz-modal-anim" onSubmit={submit}>
        <div className="cz-card-header" style={{ marginBottom: 10 }}>
          <h2 id="cz-confirm-title" className="cz-card-title">{title}</h2>
          <button
            type="button"
            className="cz-icon-btn"
            aria-label="Close dialog"
            disabled={busy}
            onClick={onCancel}
          >
            <X size={18} />
          </button>
        </div>
        {message && (
          <p style={{ fontSize: "0.9rem", color: "var(--cz-text-secondary)", marginBottom: inputLabel ? 14 : 20 }}>
            {message}
          </p>
        )}
        {localError && <div className="cz-alert cz-alert-error" role="alert" style={{ marginBottom: 12 }}>{localError}</div>}
        {inputLabel && (
          <div className="cz-field" style={{ marginBottom: 18 }}>
            <label htmlFor="cz-confirm-input">{inputLabel}</label>
            <textarea
              id="cz-confirm-input"
              rows={3}
              className="cz-textarea"
              placeholder={inputPlaceholder}
              value={text}
              autoFocus
              onChange={(e) => {
                setText(e.target.value);
                if (localError) setLocalError("");
              }}
              style={{ fontFamily: "var(--cz-font-sans)" }}
            />
          </div>
        )}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="button" className="cz-btn cz-btn-secondary" disabled={busy} onClick={onCancel}>
            {cancelLabel}
          </button>
          <button
            type="submit"
            className={`cz-btn ${danger ? "cz-btn-danger-solid" : "cz-btn-primary"}`}
            disabled={busy}
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </div>
  );
}

/* ── Shimmer Skeleton Loaders ── */
export function SkeletonRows({ count = 4 }) {
  return (
    <div className="cz-practice-list" aria-busy="true" aria-label="Loading content">
      {Array.from({ length: count }).map((_, idx) => (
        <div key={idx} className="cz-skeleton-row">
          <div className="cz-skeleton cz-skeleton-icon" />
          <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 8 }}>
            <div className="cz-skeleton" style={{ width: `${55 + (idx % 3) * 12}%`, height: 14 }} />
            <div className="cz-skeleton" style={{ width: "35%", height: 11 }} />
          </div>
          <div className="cz-skeleton" style={{ width: 68, height: 30, borderRadius: 8 }} />
        </div>
      ))}
    </div>
  );
}

export function SkeletonKpis({ count = 4 }) {
  return (
    <div className="cz-kpi-grid" aria-busy="true" aria-label="Loading metrics">
      {Array.from({ length: count }).map((_, idx) => (
        <div key={idx} className="cz-kpi-card">
          <div className="cz-skeleton" style={{ width: 44, height: 44, borderRadius: "50%", flexShrink: 0 }} />
          <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 8 }}>
            <div className="cz-skeleton" style={{ width: "65%", height: 11 }} />
            <div className="cz-skeleton" style={{ width: "40%", height: 22 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

/* ── Render inline `code` spans cleanly without raw markdown backticks ── */
export const InlineCodeText = memo(function InlineCodeText({ text }) {
  if (!text) return null;
  const parts = String(text).split(/(`[^`]+`)/g);
  return (
    <>
      {parts.map((part, idx) =>
        part.startsWith("`") && part.endsWith("`") && part.length > 2 ? (
          <code key={idx} className="cz-inline-code">
            {part.slice(1, -1)}
          </code>
        ) : (
          <span key={idx}>{part}</span>
        )
      )}
    </>
  );
});

/* ── Role & Auth Route Guard ── */
export function RoleGuard({ roles, requireApprovedFaculty = false, children }) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="cz-card">
        <SkeletonRows count={3} />
      </div>
    );
  }

  if (!user) {
    const next = encodeURIComponent(`${location.pathname}${location.search}`);
    return <Navigate to={`/login?next=${next}`} replace />;
  }

  if (user.must_change_password && location.pathname !== "/change-password") {
    return <Navigate to="/change-password" replace />;
  }

  if (roles && !roles.includes(user.role)) {
    return (
      <section className="cz-card cz-guard-card">
        <span className="cz-guard-icon warn" aria-hidden="true"><ShieldAlert size={24} /></span>
        <h1 style={{ fontSize: "1.3rem", fontWeight: 700 }}>Access restricted</h1>
        <p style={{ color: "var(--cz-text-secondary)", maxWidth: 420 }}>
          Your account role ({user.role}) does not have permission to open this section.
        </p>
        <Link to="/" className="cz-btn cz-btn-primary" style={{ marginTop: 8 }}>Return to Dashboard</Link>
      </section>
    );
  }

  if (requireApprovedFaculty && user.role === "faculty" && user.faculty_status !== "approved") {
    return (
      <section className="cz-card cz-guard-card">
        <span className="cz-guard-icon warn" aria-hidden="true"><ShieldAlert size={24} /></span>
        <h1 style={{ fontSize: "1.3rem", fontWeight: 700 }}>Faculty approval pending</h1>
        <p style={{ color: "var(--cz-text-secondary)", maxWidth: 460 }}>
          Your email is verified, and teaching features (question bank, batches, and classroom tests) unlock automatically once an administrator approves your account.
        </p>
        <Link to="/" className="cz-btn cz-btn-primary" style={{ marginTop: 8 }}>Back to Dashboard</Link>
      </section>
    );
  }

  return children;
}

/* ── Shared Execution Outcome & Submission Verdict Formatters ── */
const RUN_OUTCOME_LABELS = {
  ok: "Executed Successfully",
  completed: "Executed Successfully",
  compile_error: "Compilation Error",
  runtime_error: "Runtime Error",
  timeout: "Time Limit Exceeded",
  memory_limit: "Memory Limit Exceeded",
  infra_error: "Execution Service Error",
};

const VERDICT_LABELS = {
  accepted: "Accepted",
  wrong_answer: "Wrong Answer",
  compile_error: "Compilation Error",
  runtime_error: "Runtime Error",
  timeout: "Time Limit Exceeded",
  memory_limit: "Memory Limit Exceeded",
  infra_error: "Internal Judge Error",
  queued: "Queued",
  grading: "Grading…",
  running: "Running…",
  failed: "Internal Judge Error",
};

export function formatRunOutcome(outcome) {
  const key = String(outcome || "").trim().toLowerCase();
  return RUN_OUTCOME_LABELS[key] || (key ? key.replace(/_/g, " ") : "Unknown");
}

export function formatVerdict(verdict, status = "") {
  const key = String(verdict || status || "").trim().toLowerCase();
  return VERDICT_LABELS[key] || (key ? key.replace(/_/g, " ") : "Pending");
}

export function formatExecutionMode(mode) {
  const m = String(mode || "auto").trim().toLowerCase();
  if (m === "standalone") return "Standalone";
  if (m === "stdin") return "Standard I/O";
  if (m === "function") return "Function Mode";
  return "Auto (Function / I/O)";
}

export function formatCheckerMode(mode, checkerConfig = null) {
  const m = String(mode || "exact").trim().toLowerCase();
  if (m === "token") return "Token";
  if (m === "float") return `Float (±${checkerConfig?.float_tolerance ?? 1e-6})`;
  if (m === "json") return "JSON / Structured";
  if (m === "unordered_tokens") return "Unordered Tokens";
  if (m === "unordered_lines") return "Unordered Lines";
  if (m === "numeric_set") return "Unordered Array";
  if (m === "case_insensitive") return "Case-Insensitive";
  if (m === "one_of") return "Multiple Valid Answers";
  if (m === "regex") return "Regex Pattern";
  return "Exact";
}

export function verdictBadgeClass(value) {
  const key = String(value || "").trim().toLowerCase();
  if (key === "accepted" || key === "ok" || key === "completed") return "cz-badge-success";
  if (key === "wrong_answer" || key === "compile_error" || key === "runtime_error") return "cz-badge-danger";
  if (key === "timeout" || key === "memory_limit" || key === "infra_error" || key === "failed") return "cz-badge-warning";
  return "cz-badge-info";
}

export function normalizeSampleOutput(text, checkerMode = "exact") {
  let normalized = String(text ?? "")
    .replace(/\u00a0/g, " ")
    .replace(/[\u200b\u200c\u200d\u2060\ufeff]/g, "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n");
  if (normalized.endsWith("\n")) {
    normalized = normalized.slice(0, -1);
  }
  if (checkerMode === "token" || checkerMode === "unordered_tokens") {
    return normalized.trim().replace(/\s+/g, " ");
  }
  if (checkerMode === "case_insensitive") {
    return normalized.trim().replace(/\s+/g, " ").toLowerCase();
  }
  return normalized
    .split("\n")
    .map((line) => line.replace(/[ \t]+$/, ""))
    .join("\n");
}

function floatsClose(a, b, tol) {
  if (Number.isNaN(a) || Number.isNaN(b)) return false;
  if (!Number.isFinite(a) || !Number.isFinite(b)) return a === b;
  return Math.abs(a - b) <= Math.max(tol, tol * Math.max(Math.abs(a), Math.abs(b)));
}

function deepEqualWithTol(a, b, tol) {
  if (typeof a === "boolean" || typeof b === "boolean") return a === b;
  if (typeof a === "number" && typeof b === "number") return floatsClose(a, b, tol);
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((v, i) => deepEqualWithTol(v, b[i], tol));
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b).sort();
    return ka.length === kb.length && ka.every((k, i) => k === kb[i] && deepEqualWithTol(a[k], b[k], tol));
  }
  return a === b;
}

export function compareSampleOutput(actual, expected, checkerMode = "exact", checkerConfig = null) {
  const mode = String(checkerMode || "exact").trim().toLowerCase();
  const tol = Number(checkerConfig?.float_tolerance ?? 1e-6);

  if (mode === "exact" || mode === "token" || mode === "case_insensitive") {
    return normalizeSampleOutput(actual, mode) === normalizeSampleOutput(expected, mode);
  }
  if (mode === "float") {
    const aToks = normalizeSampleOutput(actual, "token").split(" ").filter(Boolean);
    const eToks = normalizeSampleOutput(expected, "token").split(" ").filter(Boolean);
    if (aToks.length !== eToks.length) return false;
    return aToks.every((tok, idx) => {
      const an = Number(tok);
      const en = Number(eToks[idx]);
      if (Number.isNaN(an) || Number.isNaN(en)) return tok === eToks[idx];
      return floatsClose(an, en, tol);
    });
  }
  if (mode === "json") {
    try {
      const ja = JSON.parse(normalizeSampleOutput(actual, "exact").trim());
      const je = JSON.parse(normalizeSampleOutput(expected, "exact").trim());
      return deepEqualWithTol(ja, je, tol);
    } catch {
      return normalizeSampleOutput(actual, "token") === normalizeSampleOutput(expected, "token");
    }
  }
  if (mode === "unordered_tokens") {
    const a = normalizeSampleOutput(actual, "token").split(" ").filter(Boolean).sort();
    const e = normalizeSampleOutput(expected, "token").split(" ").filter(Boolean).sort();
    return a.length === e.length && a.every((v, i) => v === e[i]);
  }
  if (mode === "unordered_lines") {
    const a = normalizeSampleOutput(actual, "exact").split("\n").map((l) => l.trim()).filter(Boolean).sort();
    const e = normalizeSampleOutput(expected, "exact").split("\n").map((l) => l.trim()).filter(Boolean).sort();
    return a.length === e.length && a.every((v, i) => v === e[i]);
  }
  if (mode === "numeric_set") {
    try {
      const a = JSON.parse(normalizeSampleOutput(actual, "exact").trim());
      const e = JSON.parse(normalizeSampleOutput(expected, "exact").trim());
      if (!Array.isArray(a) || !Array.isArray(e) || a.length !== e.length) return false;
      const rem = [...e];
      return a.every((item) => {
        const idx = rem.findIndex((cand) => deepEqualWithTol(item, cand, tol));
        if (idx < 0) return false;
        rem.splice(idx, 1);
        return true;
      });
    } catch {
      return false;
    }
  }
  if (mode === "one_of") {
    const opts = String(expected || "").split("||").map((s) => s.trim()).filter(Boolean);
    if (Array.isArray(checkerConfig?.accepted_outputs)) {
      opts.push(...checkerConfig.accepted_outputs.map((s) => String(s).trim()).filter(Boolean));
    }
    const actNorm = normalizeSampleOutput(actual, "token");
    return opts.some((opt) => actNorm === normalizeSampleOutput(opt, "token"));
  }
  if (mode === "regex") {
    const pat = String(checkerConfig?.pattern || normalizeSampleOutput(expected, "exact"));
    try {
      return new RegExp(`^(?:${pat})$`).test(normalizeSampleOutput(actual, "exact"));
    } catch {
      return false;
    }
  }
  return normalizeSampleOutput(actual, "exact") === normalizeSampleOutput(expected, "exact");
}

export function inspectStdinWarnings(value) {
  const text = value == null ? "" : String(value);
  if (!text) return [];
  const warnings = [];
  if (/[\u00a0\u200b\u200c\u200d\u2060\ufeff]/.test(text)) {
    warnings.push("Contains invisible Unicode characters (NBSP, BOM, or zero-width space).");
  }
  if (/\\[ntr]/.test(text)) {
    warnings.push("Contains literal escape text like \\n or \\t — press Enter instead of typing backslash escapes.");
  }
  if (/^\s*(?:input|output|sample|example)\s*:/im.test(text) || /\b[a-zA-Z]\s*=\s*-?\d/.test(text)) {
    warnings.push("Contains text labels or assignments (e.g. 'Input:' or 'a = 10'). Use raw values only.");
  }
  if (/^\s*[\[{]/.test(text) || /"(?:input|stdin)"\s*:/i.test(text)) {
    warnings.push("Looks like JSON/bracket formatting instead of plain stdin values.");
  }
  if (/\d\s*,\s*-?\d/.test(text)) {
    warnings.push("Contains comma-separated numbers (e.g. '10, 20'). Java Scanner.nextInt() expects spaces or newlines.");
  }
  return warnings;
}

export function utf8ByteLength(text) {
  try {
    return new TextEncoder().encode(String(text ?? "")).length;
  } catch {
    return String(text ?? "").length;
  }
}

export function programReadsStdin(language, source) {
  const code = String(source || "");
  if (!code.trim()) return false;
  if (language === "java") {
    return /\bScanner\b|\bSystem\.in\b|\bBufferedReader\b|\bDataInputStream\b|\bConsole\b/.test(code);
  }
  if (language === "python") {
    return /\binput\s*\(|\bsys\.stdin\b|\bfileinput\b/.test(code);
  }
  if (language === "c") {
    return /\bscanf\s*\(|\bfscanf\s*\(\s*stdin|\bgetchar\s*\(|\bfgets\s*\(|\bgetline\s*\(|\bgets\s*\(/.test(code);
  }
  if (language === "cpp") {
    return /\bcin\b|\bgetline\s*\(|\bscanf\s*\(|\bgetchar\s*\(|\bfgets\s*\(/.test(code);
  }
  return false;
}

export function programDefinesFunction(language, source, functionSpec) {
  if (!functionSpec) return false;
  const code = String(source || "");
  if (!code.trim()) return false;
  if (language === "python") {
    return /^\s*def\s+[A-Za-z_]\w*\s*\(/m.test(code) || /^\s*[A-Za-z_]\w*\s*=\s*lambda\b/m.test(code);
  }
  if (language === "c" || language === "cpp") {
    return /(?:^|[\n;{}:])\s*(?:(?:static|inline|public|private|protected|virtual|constexpr)\s+)*(?:std::vector\s*<\s*int\s*>|vector\s*<\s*int\s*>|std::string|string|const\s+char\s*\*|char\s*\*|long\s+long|long|double|float|bool|int)\s+[A-Za-z_]\w*\s*\([^;{}]*\)\s*(?:const\s*)?\{/.test(code);
  }
  if (language === "java") {
    return /\b(?:public\s+)?class\s+Solution\b/.test(code) && /\b(?:int\s*\[\s*\]|long|double|float|boolean|String|int)\s+[A-Za-z_]\w*\s*\([^;{}]*\)\s*\{/.test(code);
  }
  return false;
}

export function formatFunctionSignature(language, functionSpec) {
  if (!functionSpec?.name || !Array.isArray(functionSpec?.params)) return "";
  const { name, params, return_type: retType = "int" } = functionSpec;
  const pyArgs = params.map((p) => p.name).join(", ");
  const cType = (t) => {
    if (t === "long") return "long long";
    if (t === "float" || t === "double") return "double";
    if (t === "bool") return "bool";
    if (t === "string") return "const char*";
    return "int";
  };
  const cppType = (t) => {
    if (t === "long") return "long long";
    if (t === "float" || t === "double") return "double";
    if (t === "bool") return "bool";
    if (t === "string") return "std::string";
    if (t === "int_list") return "std::vector<int>";
    return "int";
  };
  const jType = (t) => {
    if (t === "long") return "long";
    if (t === "float" || t === "double") return "double";
    if (t === "bool") return "boolean";
    if (t === "string") return "String";
    if (t === "int_list") return "int[]";
    return "int";
  };
  const cArgs = params.map((p) => `${cType(p.type)} ${p.name}`).join(", ");
  const cppArgs = params.map((p) => `${cppType(p.type)} ${p.name}`).join(", ");
  const jArgs = params.map((p) => `${jType(p.type)} ${p.name}`).join(", ");

  if (language === "python") {
    return `def ${name}(${pyArgs}):`;
  }
  if (language === "c") {
    return `${cType(retType)} ${name}(${cArgs})`;
  }
  if (language === "cpp") {
    return `class Solution { public: ${cppType(retType)} ${name}(${cppArgs}); };`;
  }
  if (language === "java") {
    return `class Solution { public ${jType(retType)} ${name}(${jArgs}) }`;
  }
  return "";
}

export function formatSampleCall(functionSpec, sampleCase) {
  if (!functionSpec?.name || !sampleCase) return "";
  const tokens = String(sampleCase.input ?? "").trim().split(/\s+/).filter(Boolean);
  const expectedCount = Array.isArray(functionSpec.params) ? functionSpec.params.length : 0;
  if (!tokens.length || (expectedCount > 0 && tokens.length < expectedCount)) return "";
  const args = expectedCount > 0 ? tokens.slice(0, expectedCount).join(", ") : tokens.join(", ");
  const out = String(sampleCase.output ?? "").trim();
  return out ? `${functionSpec.name}(${args}) → ${out}` : `${functionSpec.name}(${args})`;
}


