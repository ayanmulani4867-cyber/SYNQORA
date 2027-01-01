import { useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { Eye, EyeOff } from "lucide-react";
import { apiRequest, safeNextPath } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { useToast } from "../components/UiHelpers.jsx";

function AuthShell({ title, subtitle, children }) {
  return (
    <div className="cz-auth-page">
      <div className="cz-auth-card cz-modal-anim">
        <Link to="/" className="cz-brand" style={{ padding: 0, height: "auto", marginBottom: 18 }}>
          <span className="cz-brand-badge" aria-hidden="true">
            &lt;/&gt;
          </span>
          <span>SYNQORA</span>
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

function PasswordInput({ id, value, onChange, autoComplete = "current-password", placeholder = "" }) {
  const [show, setShow] = useState(false);
  return (
    <div className="cz-pw-wrap">
      <input
        id={id}
        type={show ? "text" : "password"}
        autoComplete={autoComplete}
        className="cz-input"
        placeholder={placeholder}
        value={value}
        onChange={onChange}
        required
      />
      <button
        type="button"
        className="cz-pw-toggle"
        aria-label={show ? "Hide password" : "Show password"}
        onClick={() => setShow((v) => !v)}
      >
        {show ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </div>
  );
}

export function LoginPage() {
  const { user, loading, login, logout, sessionMode } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const nextPath = safeNextPath(params.get("next"));
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [isolated, setIsolated] = useState(false);
  const [switchMode, setSwitchMode] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const signedInUser = await login(identifier.trim(), password, { isolated });
      toast.success(`Welcome back, ${signedInUser.display_name || signedInUser.username}`);
      if (signedInUser.must_change_password) {
        navigate("/change-password", { replace: true });
      } else {
        navigate(nextPath, { replace: true });
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOut() {
    setBusy(true);
    try {
      await logout();
      setSwitchMode(false);
    } finally {
      setBusy(false);
    }
  }

  if (!loading && user && !switchMode) {
    return (
      <AuthShell
        title="Already signed in"
        subtitle={`This tab is currently signed in as ${user.username}${sessionMode === "tab_header" ? " (tab-isolated)" : ""}.`}
      >
        <div className="cz-form-grid">
          <button
            type="button"
            className="cz-btn cz-btn-primary"
            onClick={() => navigate(user.must_change_password ? "/change-password" : nextPath, { replace: true })}
          >
            {user.must_change_password ? "Change Initial Password" : "Continue to Dashboard"}
          </button>
          <button
            type="button"
            className="cz-btn cz-btn-secondary"
            onClick={() => {
              setIsolated(true);
              setSwitchMode(true);
            }}
          >
            Sign in to another account (isolated tab)
          </button>
          <button type="button" className="cz-btn cz-btn-secondary" disabled={busy} onClick={handleSignOut}>
            {busy ? "Signing out…" : "Sign Out"}
          </button>
        </div>
      </AuthShell>
    );
  }

  return (
    <AuthShell
      title={switchMode ? "Isolated tab sign-in" : "Sign in to SYNQORA"}
      subtitle="Use your verified email or username."
    >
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
            autoFocus
            required
          />
        </div>
        <div className="cz-field">
          <label htmlFor="login-pw">Password</label>
          <PasswordInput
            id="login-pw"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <label style={{ display: "flex", alignItems: "flex-start", gap: 8, fontSize: "0.82rem", color: "var(--cz-text-secondary)" }}>
          <input
            id="login-isolated"
            type="checkbox"
            checked={isolated}
            onChange={(e) => setIsolated(e.target.checked)}
            style={{ marginTop: 2 }}
          />
          <span>
            Keep this login isolated to this tab (same-browser multi-account)
          </span>
        </label>
        {isolated && (
          <div className="cz-alert cz-alert-info" style={{ fontSize: "0.8rem" }}>
            <div>
              This tab uses an independent server-issued token in <code>sessionStorage</code> so it does not overwrite cookies in other tabs. For maximum protection against browser script attacks, prefer separate browser profiles with default cookie sessions.
            </div>
          </div>
        )}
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
  const toast = useToast();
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
      toast.success("Verification code sent to your email.");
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
            <div>
              After email verification, faculty accounts remain pending until an administrator approves classroom test creation.
            </div>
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
            placeholder="letters, digits, '.', '_' or '-'"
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
          <label htmlFor="reg-dept">Department (optional)</label>
          <input
            id="reg-dept"
            className="cz-input"
            placeholder="e.g., CSE"
            value={form.department}
            onChange={(e) => setForm({ ...form, department: e.target.value })}
          />
        </div>
        <div className="cz-field">
          <label htmlFor="reg-pw">Password (8+ chars, letter & number)</label>
          <PasswordInput
            id="reg-pw"
            autoComplete="new-password"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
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
  const navigate = useNavigate();
  const toast = useToast();
  const [email, setEmail] = useState(params.get("email") || "");
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [cooldown, setCooldown] = useState(params.get("email") ? 60 : 0);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  async function onVerify(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    setBusy(true);
    try {
      const res = await apiRequest("/api/auth/verify", {
        method: "POST",
        body: { email: email.trim(), code },
      });
      setMsg(res.message);
      toast.success("Email verified! Redirecting to Sign In…");
      setTimeout(() => navigate("/login"), 1200);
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
      const res = await apiRequest("/api/auth/resend", { method: "POST", body: { email: email.trim() } });
      setMsg(res.message);
      setCooldown(res.resend_cooldown_seconds || 60);
      toast.info("If pending, a new verification code was sent.");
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
            autoFocus
            style={{ fontFamily: "var(--cz-font-mono)", fontSize: "1.2rem", letterSpacing: "0.24em", textAlign: "center" }}
          />
        </div>
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy || code.length !== 6}>
          {busy ? "Verifying…" : "Verify Email"}
        </button>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: "0.85rem" }}>
          <button
            type="button"
            className="cz-btn cz-btn-secondary cz-btn-sm"
            disabled={cooldown > 0 || !email.trim()}
            onClick={onResend}
          >
            {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend Code"}
          </button>
          <Link to="/login">Proceed to Sign In →</Link>
        </div>
      </form>
    </AuthShell>
  );
}

export function ForgotPasswordPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  async function sendCode(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    setBusy(true);
    try {
      const res = await apiRequest("/api/auth/forgot-password", { method: "POST", body: { email: email.trim() } });
      setMsg(res.message);
      setStep(2);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitReset(e) {
    e.preventDefault();
    setError("");
    setMsg("");
    setBusy(true);
    try {
      const res = await apiRequest("/api/auth/reset-password", {
        method: "POST",
        body: { email: email.trim(), code, new_password: newPassword },
      });
      setMsg(res.message);
      toast.success("Password updated! Sign in with your new password.");
      setTimeout(() => navigate("/login"), 1200);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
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
              <input
                id="fp-code"
                inputMode="numeric"
                maxLength={6}
                className="cz-input"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/[^\d]/g, "").slice(0, 6))}
                required
                style={{ fontFamily: "var(--cz-font-mono)", letterSpacing: "0.2em", textAlign: "center" }}
              />
            </div>
            <div className="cz-field">
              <label htmlFor="fp-pw">New Password</label>
              <PasswordInput
                id="fp-pw"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
          </>
        )}
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>
          {busy ? "Please wait…" : step === 1 ? "Send Reset Code" : "Update Password"}
        </button>
        <Link to="/login" style={{ textAlign: "center", fontSize: "0.85rem" }}>Back to Sign In</Link>
      </form>
    </AuthShell>
  );
}

export function ForcePasswordChangePage() {
  const { user, loading, changePassword, logout } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (loading) {
    return (
      <AuthShell title="Checking session…">
        <p style={{ fontSize: "0.875rem", color: "var(--cz-text-muted)" }}>Please wait.</p>
      </AuthShell>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (!user.must_change_password) {
    return <Navigate to="/" replace />;
  }

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    if (newPassword !== confirmPassword) {
      setError("New passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      await changePassword(currentPassword, newPassword);
      toast.success("Password updated. Your session has been refreshed.");
      navigate("/", { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOut() {
    setBusy(true);
    try {
      await logout();
      navigate("/login", { replace: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell
      title="Change initial password"
      subtitle={`Account "${user.username}" must set a new password before continuing.`}
    >
      <form className="cz-form-grid" onSubmit={onSubmit}>
        {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
        <div className="cz-field">
          <label htmlFor="cp-current">Current Password</label>
          <PasswordInput
            id="cp-current"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
          />
        </div>
        <div className="cz-field">
          <label htmlFor="cp-new">New Password (8+ chars, letter & number)</label>
          <PasswordInput
            id="cp-new"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />
        </div>
        <div className="cz-field">
          <label htmlFor="cp-confirm">Confirm New Password</label>
          <PasswordInput
            id="cp-confirm"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
          />
        </div>
        <button type="submit" className="cz-btn cz-btn-primary" disabled={busy}>
          {busy ? "Updating…" : "Update Password & Continue"}
        </button>
        <button type="button" className="cz-btn cz-btn-secondary" disabled={busy} onClick={handleSignOut}>
          Sign Out
        </button>
      </form>
    </AuthShell>
  );
}
