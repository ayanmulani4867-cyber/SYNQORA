import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Archive, CheckCircle2, Edit3, ExternalLink, History, Plus, Trash2, X } from "lucide-react";
import { apiRequest, formatDateTime } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ConfirmModal, inspectStdinWarnings, SkeletonRows, useToast } from "../components/UiHelpers.jsx";

const ALL_LANGS = [
  { key: "c", label: "C" },
  { key: "cpp", label: "C++" },
  { key: "java", label: "Java" },
  { key: "python", label: "Python 3" },
];

const EXECUTION_MODE_OPTIONS = [
  { value: "auto", label: "Auto (Function / Standard I/O)" },
  { value: "standalone", label: "Standalone (fixed-value program, no stdin required)" },
  { value: "stdin", label: "Standard I/O (stdin → stdout)" },
  { value: "function", label: "Function Mode (LeetCode-style callable required)" },
];

const CHECKER_MODE_OPTIONS = [
  { value: "token", label: "Token (ignores extra spaces/newlines — recommended)" },
  { value: "exact", label: "Exact whitespace" },
  { value: "float", label: "Float (tolerance-based numeric)" },
  { value: "json", label: "JSON / Structured (arrays, dicts, booleans)" },
  { value: "unordered_tokens", label: "Unordered Tokens" },
  { value: "unordered_lines", label: "Unordered Lines" },
  { value: "numeric_set", label: "Unordered Array (JSON list)" },
  { value: "case_insensitive", label: "Case-Insensitive" },
  { value: "one_of", label: "Multiple Valid Answers (|| separated)" },
  { value: "regex", label: "Regex Pattern" },
];

const RETURN_TYPES = ["int", "long", "float", "double", "bool", "string", "int_list"];

const EMPTY_FORM = {
  title: "",
  topic: "Basics",
  difficulty: "easy",
  visibility: "private",
  statement: "",
  input_format: "",
  output_format: "",
  constraints: "",
  allowed_languages: ["c", "cpp", "java", "python"],
  time_limit_ms: 1000,
  memory_limit_mb: 128,
  execution_mode: "auto",
  checker_mode: "token",
  float_tolerance: "1e-6",
  regex_pattern: "",
  accepted_outputs_text: "",
  fn_enabled: false,
  fn_name: "",
  fn_params_text: "a:int, b:int",
  fn_return_type: "int",
  sample_cases: [{ input: "", output: "", explanation: "" }],
  hidden_cases: [{ input: "", output: "" }],
};

function parseFunctionSpecFromForm(form) {
  const shouldInclude = form.execution_mode === "function" || (form.execution_mode === "auto" && form.fn_enabled);
  if (!shouldInclude) return { spec: null, error: null };
  const name = String(form.fn_name || "").trim();
  if (!name) return { spec: null, error: "Function name is required for Function Mode." };
  const parts = String(form.fn_params_text || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length < 1 || parts.length > 8) {
    return { spec: null, error: "Enter 1 to 8 function parameters (e.g. a:int, b:int)." };
  }
  const params = [];
  for (const part of parts) {
    const [rawName, rawType = "int"] = part.split(":").map((s) => s.trim());
    if (!rawName) return { spec: null, error: `Invalid parameter entry "${part}".` };
    params.push({ name: rawName, type: rawType.toLowerCase() || "int" });
  }
  return {
    spec: { name, params, return_type: String(form.fn_return_type || "int").toLowerCase() },
    error: null,
  };
}

function buildCheckerConfigFromForm(form) {
  const cfg = {};
  if (["float", "json", "numeric_set"].includes(form.checker_mode) && String(form.float_tolerance).trim() !== "") {
    cfg.float_tolerance = Number(form.float_tolerance);
  }
  if (form.checker_mode === "regex" && String(form.regex_pattern).trim()) {
    cfg.pattern = String(form.regex_pattern).trim();
  }
  if (form.checker_mode === "one_of" && String(form.accepted_outputs_text).trim()) {
    cfg.accepted_outputs = String(form.accepted_outputs_text)
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return cfg;
}

export default function ProblemBankPage() {
  const { user } = useAuth();
  const toast = useToast();
  const [items, setItems] = useState([]);
  const [scopeFilter, setScopeFilter] = useState("bank"); // bank | mine
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [showEditor, setShowEditor] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formId, setFormId] = useState(() => `f-${Date.now()}`);
  const [archiveTarget, setArchiveTarget] = useState(null);
  const [versionsModal, setVersionsModal] = useState(null);
  const [error, setError] = useState("");

  async function load(nextScope = scopeFilter) {
    setLoading(true);
    try {
      const res = await apiRequest(`/api/problems?scope=${nextScope}&limit=50`);
      setItems(res.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(scopeFilter);
  }, [scopeFilter]);

  function startCreate() {
    setEditingId(null);
    setForm({
      ...EMPTY_FORM,
      visibility: user?.role === "admin" ? "public" : "private",
      sample_cases: [{ input: "", output: "", explanation: "" }],
      hidden_cases: [{ input: "", output: "" }],
    });
    setFormId(`f-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`);
    setShowEditor(true);
    setError("");
  }

  async function startEdit(id) {
    setError("");
    try {
      const res = await apiRequest(`/api/problems/${id}?edit=1`);
      const p = res.problem;
      const fn = p.function_spec;
      const cfg = p.checker_config || {};
      setEditingId(id);
      setForm({
        title: p.title,
        topic: p.topic,
        difficulty: p.difficulty,
        visibility: p.visibility,
        statement: p.statement,
        input_format: p.input_format,
        output_format: p.output_format,
        constraints: p.constraints || "",
        allowed_languages: p.allowed_languages?.length ? p.allowed_languages : ["python"],
        time_limit_ms: p.time_limit_ms,
        memory_limit_mb: p.memory_limit_mb,
        execution_mode: p.execution_mode || "auto",
        checker_mode: p.checker_mode || "exact",
        float_tolerance: cfg.float_tolerance != null ? String(cfg.float_tolerance) : "1e-6",
        regex_pattern: cfg.pattern || "",
        accepted_outputs_text: Array.isArray(cfg.accepted_outputs) ? cfg.accepted_outputs.join("\n") : "",
        fn_enabled: Boolean(fn?.name),
        fn_name: fn?.name || "",
        fn_params_text: Array.isArray(fn?.params) ? fn.params.map((x) => `${x.name}:${x.type}`).join(", ") : "",
        fn_return_type: fn?.return_type || "int",
        sample_cases: p.sample_cases?.length ? p.sample_cases : [{ input: "", output: "", explanation: "" }],
        hidden_cases: p.hidden_cases?.length ? p.hidden_cases : [{ input: "", output: "" }],
      });
      setShowEditor(true);
    } catch (err) {
      setError(err.message);
    }
  }

  async function viewVersions(prob) {
    try {
      const res = await apiRequest(`/api/problems/${prob.id}/versions`);
      setVersionsModal({ title: prob.title, versions: res.versions || [] });
    } catch (err) {
      toast.error(err.message);
    }
  }

  function toggleLang(key) {
    const exists = form.allowed_languages.includes(key);
    if (exists && form.allowed_languages.length === 1) {
      toast.warning("Keep at least one allowed language selected.");
      return;
    }
    setForm({
      ...form,
      allowed_languages: exists
        ? form.allowed_languages.filter((l) => l !== key)
        : [...form.allowed_languages, key],
    });
  }

  async function save(e) {
    e.preventDefault();
    setError("");
    const { spec: function_spec, error: specErr } = parseFunctionSpecFromForm(form);
    if (specErr) {
      setError(specErr);
      return;
    }
    const payload = {
      title: form.title,
      topic: form.topic,
      difficulty: form.difficulty,
      visibility: form.visibility,
      statement: form.statement,
      input_format: form.input_format,
      output_format: form.output_format,
      constraints: form.constraints,
      allowed_languages: form.allowed_languages,
      time_limit_ms: form.time_limit_ms,
      memory_limit_mb: form.memory_limit_mb,
      execution_mode: form.execution_mode,
      checker_mode: form.checker_mode,
      checker_config: buildCheckerConfigFromForm(form),
      function_spec,
      sample_cases: form.sample_cases,
      hidden_cases: form.hidden_cases,
    };
    setSaving(true);
    try {
      if (editingId) {
        await apiRequest(`/api/problems/${editingId}`, { method: "PUT", body: payload });
        toast.success("Saved new immutable problem version.");
      } else {
        await apiRequest("/api/problems", { method: "POST", body: { ...payload, client_form_id: formId } });
        toast.success("Created draft problem.");
      }
      setShowEditor(false);
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function publish(id) {
    setError("");
    try {
      await apiRequest(`/api/problems/${id}/publish`, { method: "POST" });
      toast.success("Problem published.");
      await load();
    } catch (err) {
      setError(err.message);
      toast.error(err.message);
    }
  }

  async function confirmArchive() {
    if (!archiveTarget) return;
    try {
      await apiRequest(`/api/problems/${archiveTarget.id}/archive`, { method: "POST" });
      toast.success(`Archived "${archiveTarget.title}".`);
      setArchiveTarget(null);
      await load();
    } catch (err) {
      toast.error(err.message);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h1 style={{ fontSize: "1.5rem", fontWeight: 700 }}>Question Bank</h1>
          <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.9rem" }}>
            {user?.role === "admin"
              ? "Hidden test cases are stored separately and never returned to students. Starter code is prohibited."
              : "View and reuse public questions added by admins alongside your own drafts. Hidden test cases remain private."}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <button
            type="button"
            className={`cz-btn cz-btn-sm ${scopeFilter === "bank" ? "cz-btn-primary" : "cz-btn-secondary"}`}
            onClick={() => setScopeFilter("bank")}
          >
            All Bank
          </button>
          <button
            type="button"
            className={`cz-btn cz-btn-sm ${scopeFilter === "mine" ? "cz-btn-primary" : "cz-btn-secondary"}`}
            onClick={() => setScopeFilter("mine")}
          >
            My Problems
          </button>
          <button type="button" className="cz-btn cz-btn-primary" onClick={startCreate}>
            <Plus size={16} /> New Problem
          </button>
        </div>
      </div>

      {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}

      {showEditor && (
        <section className="cz-card cz-modal-anim">
          <div className="cz-card-header">
            <h2 className="cz-card-title">
              {editingId ? "Edit Problem (creates new immutable version)" : "Create Problem"}
            </h2>
            <button type="button" className="cz-icon-btn" aria-label="Close editor" onClick={() => setShowEditor(false)}>
              <X size={18} />
            </button>
          </div>
          <form className="cz-form-grid" onSubmit={save}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12 }}>
              <div className="cz-field" style={{ gridColumn: "span 1" }}>
                <label htmlFor="pb-title">Title</label>
                <input id="pb-title" className="cz-input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
              </div>
              <div className="cz-field">
                <label htmlFor="pb-topic">Topic</label>
                <input id="pb-topic" className="cz-input" value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })} required />
              </div>
              <div className="cz-field">
                <label htmlFor="pb-diff">Difficulty</label>
                <select id="pb-diff" className="cz-select" value={form.difficulty} onChange={(e) => setForm({ ...form, difficulty: e.target.value })}>
                  <option value="easy">Easy</option>
                  <option value="medium">Medium</option>
                  <option value="hard">Hard</option>
                </select>
              </div>
            </div>

            <div className="cz-field">
              <label htmlFor="pb-stmt">Statement (use backticks like `Main` for inline code; never include starter code)</label>
              <textarea id="pb-stmt" rows={4} className="cz-textarea" style={{ fontFamily: "var(--cz-font-sans)" }} value={form.statement} onChange={(e) => setForm({ ...form, statement: e.target.value })} required />
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
              <div className="cz-field">
                <label htmlFor="pb-in">Input Format</label>
                <textarea id="pb-in" rows={2} className="cz-textarea" style={{ fontFamily: "var(--cz-font-sans)" }} value={form.input_format} onChange={(e) => setForm({ ...form, input_format: e.target.value })} required />
              </div>
              <div className="cz-field">
                <label htmlFor="pb-out">Output Format</label>
                <textarea id="pb-out" rows={2} className="cz-textarea" style={{ fontFamily: "var(--cz-font-sans)" }} value={form.output_format} onChange={(e) => setForm({ ...form, output_format: e.target.value })} required />
              </div>
            </div>

            <div className="cz-field">
              <label htmlFor="pb-con">Constraints (optional)</label>
              <input id="pb-con" className="cz-input" placeholder="e.g., -1000 <= a, b <= 1000" value={form.constraints} onChange={(e) => setForm({ ...form, constraints: e.target.value })} />
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center" }}>
              <span style={{ fontSize: "0.84rem", fontWeight: 600 }}>Allowed Languages:</span>
              {ALL_LANGS.map((l) => (
                <label key={l.key} style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.875rem" }}>
                  <input
                    type="checkbox"
                    checked={form.allowed_languages.includes(l.key)}
                    onChange={() => toggleLang(l.key)}
                  />
                  {l.label}
                </label>
              ))}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 12 }}>
              <div className="cz-field">
                <label htmlFor="pb-mode">Execution Mode</label>
                <select id="pb-mode" className="cz-select" value={form.execution_mode} onChange={(e) => setForm({ ...form, execution_mode: e.target.value })}>
                  {EXECUTION_MODE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </div>
              <div className="cz-field">
                <label htmlFor="pb-tl">Time Limit (ms)</label>
                <input id="pb-tl" type="number" min={100} max={10000} className="cz-input" value={form.time_limit_ms} onChange={(e) => setForm({ ...form, time_limit_ms: Number(e.target.value) })} />
              </div>
              <div className="cz-field">
                <label htmlFor="pb-ml">Memory Limit (MB)</label>
                <input id="pb-ml" type="number" min={16} max={1024} className="cz-input" value={form.memory_limit_mb} onChange={(e) => setForm({ ...form, memory_limit_mb: Number(e.target.value) })} />
              </div>
              <div className="cz-field">
                <label htmlFor="pb-chk">Checker</label>
                <select id="pb-chk" className="cz-select" value={form.checker_mode} onChange={(e) => setForm({ ...form, checker_mode: e.target.value })}>
                  {CHECKER_MODE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </div>
              {user?.role === "admin" && (
                <div className="cz-field">
                  <label htmlFor="pb-vis">Visibility</label>
                  <select id="pb-vis" className="cz-select" value={form.visibility} onChange={(e) => setForm({ ...form, visibility: e.target.value })}>
                    <option value="public">Public</option>
                    <option value="private">Private</option>
                  </select>
                </div>
              )}
            </div>

            {["float", "json", "numeric_set"].includes(form.checker_mode) && (
              <div className="cz-field" style={{ maxWidth: 260 }}>
                <label htmlFor="pb-tol">Float Tolerance (0 to 1)</label>
                <input id="pb-tol" className="cz-input" placeholder="1e-6" value={form.float_tolerance} onChange={(e) => setForm({ ...form, float_tolerance: e.target.value })} />
              </div>
            )}

            {form.checker_mode === "regex" && (
              <div className="cz-field">
                <label htmlFor="pb-regex">Regex Pattern (full match, max 240 chars)</label>
                <input id="pb-regex" className="cz-input" placeholder="e.g., ^(YES|NO)$" value={form.regex_pattern} onChange={(e) => setForm({ ...form, regex_pattern: e.target.value })} />
              </div>
            )}

            {form.checker_mode === "one_of" && (
              <div className="cz-field">
                <label htmlFor="pb-acc">Additional Accepted Outputs (one per line, optional)</label>
                <textarea id="pb-acc" rows={2} className="cz-textarea" placeholder="Alternative valid outputs" value={form.accepted_outputs_text} onChange={(e) => setForm({ ...form, accepted_outputs_text: e.target.value })} />
              </div>
            )}

            {["auto", "function"].includes(form.execution_mode) && (
              <div className="cz-card" style={{ padding: 12, background: "var(--cz-surface-subtle, rgba(0,0,0,0.02))", border: "1px solid var(--cz-border)" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
                  <strong style={{ fontSize: "0.86rem" }}>
                    Function Signature {form.execution_mode === "function" ? "(Required)" : "(Optional — enables LeetCode-style harness)"}
                  </strong>
                  {form.execution_mode === "auto" && (
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: "0.82rem" }}>
                      <input type="checkbox" checked={form.fn_enabled} onChange={(e) => setForm({ ...form, fn_enabled: e.target.checked })} />
                      Enable function harness
                    </label>
                  )}
                </div>
                {(form.execution_mode === "function" || form.fn_enabled) && (
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 }}>
                    <div className="cz-field">
                      <label htmlFor="pb-fn-name">Function Name</label>
                      <input id="pb-fn-name" className="cz-input" placeholder="e.g., add" value={form.fn_name} onChange={(e) => setForm({ ...form, fn_name: e.target.value })} />
                    </div>
                    <div className="cz-field">
                      <label htmlFor="pb-fn-params">Parameters (name:type, comma-separated)</label>
                      <input id="pb-fn-params" className="cz-input" placeholder="a:int, b:int" value={form.fn_params_text} onChange={(e) => setForm({ ...form, fn_params_text: e.target.value })} />
                    </div>
                    <div className="cz-field">
                      <label htmlFor="pb-fn-ret">Return Type</label>
                      <select id="pb-fn-ret" className="cz-select" value={form.fn_return_type} onChange={(e) => setForm({ ...form, fn_return_type: e.target.value })}>
                        {RETURN_TYPES.map((rt) => (
                          <option key={rt} value={rt}>{rt}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}
              </div>
            )}

            <div>
              <strong>Public Sample Cases ({form.sample_cases.length})</strong>
              <p style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)", marginTop: 2 }}>
                Enter plain stdin values and exact expected stdout only (for example, Input: <code>10 20</code>, Output: <code>30</code> — no labels or commas unless required).
              </p>
              {form.sample_cases.map((c, idx) => {
                const warnings = inspectStdinWarnings(c.input);
                return (
                  <div key={idx} style={{ marginTop: 8 }}>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto", gap: 8, alignItems: "start" }}>
                      <textarea rows={2} placeholder="Sample input" className="cz-textarea" value={c.input} onChange={(e) => {
                        const next = [...form.sample_cases];
                        next[idx] = { ...c, input: e.target.value };
                        setForm({ ...form, sample_cases: next });
                      }} />
                      <textarea rows={2} placeholder="Sample output" className="cz-textarea" value={c.output} onChange={(e) => {
                        const next = [...form.sample_cases];
                        next[idx] = { ...c, output: e.target.value };
                        setForm({ ...form, sample_cases: next });
                      }} />
                      <button
                        type="button"
                        className="cz-icon-btn"
                        aria-label={`Remove sample case ${idx + 1}`}
                        disabled={form.sample_cases.length <= 1}
                        onClick={() => setForm({ ...form, sample_cases: form.sample_cases.filter((_, i) => i !== idx) })}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                    {warnings.length > 0 && (
                      <div className="cz-ide-input-warn" style={{ marginTop: 4, border: "1px solid #fde68a", borderRadius: 6 }} role="alert">
                        <strong>Sample {idx + 1} input warning:</strong> {warnings.join(" ")} Raw value: <code>{JSON.stringify(c.input)}</code>
                      </div>
                    )}
                  </div>
                );
              })}
              <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" style={{ marginTop: 8 }} onClick={() => setForm({ ...form, sample_cases: [...form.sample_cases, { input: "", output: "", explanation: "" }] })}>
                + Add Sample
              </button>
            </div>

            <div>
              <strong>Private Hidden Grading Cases ({form.hidden_cases.length})</strong>
              <p style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)", marginTop: 2 }}>
                Keep the exact same format as sample cases (plain stdin values and expected stdout only).
              </p>
              {form.hidden_cases.map((c, idx) => {
                const warnings = inspectStdinWarnings(c.input);
                return (
                  <div key={idx} style={{ marginTop: 8 }}>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto", gap: 8, alignItems: "start" }}>
                      <textarea rows={2} placeholder="Hidden input" className="cz-textarea" value={c.input} onChange={(e) => {
                        const next = [...form.hidden_cases];
                        next[idx] = { ...c, input: e.target.value };
                        setForm({ ...form, hidden_cases: next });
                      }} />
                      <textarea rows={2} placeholder="Expected output" className="cz-textarea" value={c.output} onChange={(e) => {
                        const next = [...form.hidden_cases];
                        next[idx] = { ...c, output: e.target.value };
                        setForm({ ...form, hidden_cases: next });
                      }} />
                      <button
                        type="button"
                        className="cz-icon-btn"
                        aria-label={`Remove hidden case ${idx + 1}`}
                        disabled={form.hidden_cases.length <= 1}
                        onClick={() => setForm({ ...form, hidden_cases: form.hidden_cases.filter((_, i) => i !== idx) })}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                    {warnings.length > 0 && (
                      <div className="cz-ide-input-warn" style={{ marginTop: 4, border: "1px solid #fde68a", borderRadius: 6 }} role="alert">
                        <strong>Hidden case {idx + 1} input warning:</strong> {warnings.join(" ")} Raw value: <code>{JSON.stringify(c.input)}</code>
                      </div>
                    )}
                  </div>
                );
              })}
              <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" style={{ marginTop: 8 }} onClick={() => setForm({ ...form, hidden_cases: [...form.hidden_cases, { input: "", output: "" }] })}>
                + Add Hidden Case
              </button>
            </div>

            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="cz-btn cz-btn-secondary" onClick={() => setShowEditor(false)}>Cancel</button>
              <button type="submit" className="cz-btn cz-btn-primary" disabled={saving}>
                {saving ? "Saving…" : editingId ? "Save New Version" : "Create Draft"}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="cz-card">
        {loading ? (
          <SkeletonRows count={3} />
        ) : items.length === 0 ? (
          <div className="cz-empty">No problems in your bank yet. Click “New Problem” to create one.</div>
        ) : (
          <div className="cz-table-wrap">
            <table className="cz-table">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Topic</th>
                  <th>Difficulty</th>
                  <th>Mode</th>
                  <th>Visibility</th>
                  <th>Version</th>
                  <th>Hidden</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((p) => {
                  const canManage = user?.role === "admin" || (Boolean(p.owner_id) && p.owner_id === user?.id);
                  return (
                    <tr key={p.id}>
                      <td>
                        <strong>{p.title}</strong>
                        {!canManage && p.visibility === "public" && (
                          <span className="cz-badge cz-badge-info" style={{ marginLeft: 8, fontSize: "0.7rem" }}>
                            Shared
                          </span>
                        )}
                      </td>
                      <td>{p.topic}</td>
                      <td><span className={`cz-badge cz-badge-${p.difficulty}`}>{p.difficulty}</span></td>
                      <td><span className="cz-badge cz-badge-info">{p.execution_mode || "auto"}</span></td>
                      <td>{p.visibility}</td>
                      <td>
                        {canManage ? (
                          <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={() => viewVersions(p)}>
                            <History size={12} /> v{p.latest_version}
                          </button>
                        ) : (
                          <span className="cz-badge cz-badge-info">v{p.latest_version}</span>
                        )}
                      </td>
                      <td>{p.hidden_case_count}</td>
                      <td><span className="cz-badge cz-badge-info">{p.status}</span></td>
                      <td>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                          <Link to={`/practice/${p.id}`} className="cz-btn cz-btn-secondary cz-btn-sm">
                            <ExternalLink size={13} /> Preview
                          </Link>
                          {canManage && (
                            <>
                              <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={() => startEdit(p.id)}>
                                <Edit3 size={13} /> Edit
                              </button>
                              {p.status !== "published" && (
                                <button type="button" className="cz-btn cz-btn-soft cz-btn-sm" onClick={() => publish(p.id)}>
                                  <CheckCircle2 size={13} /> Publish
                                </button>
                              )}
                              {p.status !== "archived" && (
                                <button type="button" className="cz-btn cz-btn-danger cz-btn-sm" onClick={() => setArchiveTarget(p)}>
                                  <Archive size={13} /> Archive
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmModal
        open={Boolean(archiveTarget)}
        title="Archive Problem"
        message={archiveTarget ? `Archive "${archiveTarget.title}"? Existing tests pinned to earlier versions will remain unaffected.` : ""}
        confirmLabel="Archive"
        danger
        onConfirm={confirmArchive}
        onCancel={() => setArchiveTarget(null)}
      />

      {versionsModal && (
        <div
          className="cz-modal-overlay"
          role="dialog"
          aria-modal="true"
          onClick={(e) => e.target === e.currentTarget && setVersionsModal(null)}
        >
          <div className="cz-modal cz-modal-anim">
            <div className="cz-card-header">
              <h2 className="cz-card-title">Immutable Versions — {versionsModal.title}</h2>
              <button type="button" className="cz-icon-btn" aria-label="Close" onClick={() => setVersionsModal(null)}>
                <X size={18} />
              </button>
            </div>
            <div className="cz-practice-list">
              {versionsModal.versions.map((v) => (
                <div key={v.version_id} className="cz-practice-row">
                  <div>
                    <strong>Version {v.version_number}</strong> — {v.title}
                    <div className="cz-practice-meta">
                      <span>{v.hidden_case_count} hidden cases</span>
                      <span>{formatDateTime(v.created_at)}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
