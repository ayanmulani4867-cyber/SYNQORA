import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";

function AuthShell({ title, subtitle, children }) {
  return (
    <div className="cz-auth-page">
      <div className="cz-auth-card">
        <Link to="/" className="cz-brand" style={{ padding: 0, height: "auto", marginBottom: 18 }}>
          <span className="cz-brand-badge" aria-hidden="true">
            &lt;/&gt;
          </span>
          <span>CodeZero</span>
        </Link>
        <h1 style={{ fontSize: "1.4rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{title}</h1>
        {subtitle && (
          <p style={{ color: "var(--cz-text-secondary)", fontSize: "0.875rem", marginTop: 4, marginBottom: 20 }}>
            {subtitle}
          </p>
        )}
        {children}
      </div>
    </div>
  );
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await login(identifier, password);
      navigate("/");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Sign in to CodeZero" subtitle="Use your verified email or username.">
      <form className="cz-form-grid" onSubmit={onSubmit}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        <div className="cz-field">
          <label htmlFor="login-ident">Email or Username</label>
          <input
            id="login-ident"
            type="text"
            autoComplete="username"
            className="cz-input"
            value={identifier}
            onChange={(e) => setIdentifier(e.target.value)}
            required
          />
        </div>
        <div className="cz-field">
          <label htmlFor="login-pw">Password</label>
          <input
            id="login-pw"
            type="password"
            autoComplete="current-password"
            className="cz-input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign In"}
        </button>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem", marginTop: 6 }}>
          <Link to="/forgot-password">Forgot password?</Link>
          <Link to="/register">Create account</Link>
        </div>
      </form>
    </AuthShell>
  );
}

export function RegisterPage() {
  const navigate = useNavigate();
  const [form, setForm] = useState({
    full_name: "",
    username: "",
    email: "",
    password: "",
    role: "student",
    department: "",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await apiRequest("/api/auth/register", { method: "POST", body: form });
      navigate(`/verify?email=${encodeURIComponent(form.email)}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Create your account" subtitle="We send a 6-digit email OTP before activating any account.">
      <form className="cz-form-grid" onSubmit={onSubmit}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        <div className="cz-field">
          <label htmlFor="reg-role">Account Role</label>
          <select
            id="reg-role"
            className="cz-select"
            value={form.role}
            onChange={(e) => setForm({ ...form, role: e.target.value })}
          >
            <option value="student">Student</option>
            <option value="faculty">Faculty (requires admin approval)</option>
          </select>
        </div>
        {form.role === "faculty" && (
          <div className="cz-alert cz-alert-info">
            After email verification, faculty accounts remain pending until an administrator approves classroom test creation.
          </div>
        )}
        <div className="cz-field">
          <label htmlFor="reg-name">Full Name</label>
          <input
            id="reg-name"
            className="cz-input"
            value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            required
          />
        </div>
        <div className="cz-field">
          <label htmlFor="reg-user">Username</label>
          <input
            id="reg-user"
            className="cz-input"
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value })}
            required
          />
        </div>
        <div className="cz-field">
          <label htmlFor="reg-email">Email</label>
          <input
            id="reg-email"
            type="email"
            className="cz-input"
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
            required
          />
        </div>
        <div className="cz-field">
          <label htmlFor="reg-pw">Password (8+ chars, letter & number)</label>
          <input
            id="reg-pw"
            type="password"
            className="cz-input"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            required
          />
        </div>
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>
          {busy ? "Sending code…" : "Register & Send OTP"}
        </button>
        <p style={{ textAlign: "center", fontSize: "0.85rem", color: "var(--cz-text-muted)" }}>
          Already verified? <Link to="/login">Sign in</Link>
        </p>
      </form>
    </AuthShell>
  );
}

export function VerifyOtpPage() {
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get("email") || "");
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onVerify(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    setBusy(true);
    try {
      const res = await apiRequest("/api/auth/verify", {
        method: "POST",
        body: { email, code },
      });
      setMsg(res.message);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function onResend() {
    setError("");
    setMsg("");
    try {
      const res = await apiRequest("/api/auth/resend", { method: "POST", body: { email } });
      setMsg(res.message);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <AuthShell title="Verify your email" subtitle="Codes expire in 5 minutes (maximum 5 attempts).">
      <form className="cz-form-grid" onSubmit={onVerify}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        {msg && <div className="cz-alert cz-alert-success" role="status">{msg}</div>}
        <div className="cz-field">
          <label htmlFor="ver-email">Email</label>
          <input id="ver-email" type="email" className="cz-input" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <div className="cz-field">
          <label htmlFor="ver-code">6-Digit OTP</label>
          <input
            id="ver-code"
            inputMode="numeric"
            maxLength={6}
            className="cz-input"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/[^\d]/g, "").slice(0, 6))}
            required
            style={{ fontFamily: "var(--cz-font-mono)", fontSize: "1.2rem", letterSpacing: "0.2em", textAlign: "center" }}
          />
        </div>
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>
          {busy ? "Verifying…" : "Verify Email"}
        </button>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem" }}>
          <button type="button" className="cz-btn cz-btn-secondary cz-btn-sm" onClick={onResend}>
            Resend Code
          </button>
          <Link to="/login" style={{ alignSelf: "center" }}>Proceed to Sign In →</Link>
        </div>
      </form>
    </AuthShell>
  );
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [step, setStep] = useState(1);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  async function sendCode(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    try {
      const res = await apiRequest("/api/auth/forgot-password", { method: "POST", body: { email } });
      setMsg(res.message);
      setStep(2);
    } catch (err) {
      setError(err.message);
    }
  }

  async function submitReset(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    try {
      const res = await apiRequest("/api/auth/reset-password", {
        method: "POST",
        body: { email, code, new_password: newPassword },
      });
      setMsg(res.message);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <AuthShell title="Reset your password" subtitle="Request a 6-digit code to choose a new password.">
      <form className="cz-form-grid" onSubmit={step === 1 ? sendCode : submitReset}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        {msg && <div className="cz-alert cz-alert-success" role="status">{msg}</div>}
        <div className="cz-field">
          <label htmlFor="fp-email">Email</label>
          <input id="fp-email" type="email" className="cz-input" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </div>
        {step === 2 && (
          <>
            <div className="cz-field">
              <label htmlFor="fp-code">6-Digit Code</label>
              <input id="fp-code" maxLength={6} className="cz-input" value={code} onChange={(e) => setCode(e.target.value.replace(/[^\d]/g, "").slice(0, 6))} required />
            </div>
            <div className="cz-field">
              <label htmlFor="fp-pw">New Password</label>
              <input id="fp-pw" type="password" className="cz-input" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required />
            </div>
          </>
        )}
        <button type="submit" className="cz-btn cz-btn-primary">
          {step === 1 ? "Send Reset Code" : "Update Password"}
        </button>
        <Link to="/login" style={{ textAlign: "center", fontSize: "0.85rem" }}>Back to Sign In</Link>
      </form>
    </AuthShell>
  );
}
