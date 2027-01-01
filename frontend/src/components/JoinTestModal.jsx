import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { X } from "lucide-react";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { useToast } from "./UiHelpers.jsx";

export default function JoinTestModal({ open, onClose }) {
  const { user } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [prn, setPrn] = useState(user?.prn || "");
  const [rollNumber, setRollNumber] = useState(user?.roll_number || "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open) {
      setPrn(user?.prn || "");
      setRollNumber(user?.roll_number || "");
      setError("");
    }
  }, [open, user]);

  useEffect(() => {
    if (!open) return;
    function onKey(e) {
      if (e.key === "Escape" && !submitting) onClose?.();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, submitting, onClose]);

  if (!open) return null;

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    const cleaned = code.trim();
    if (!/^\d{6}$/.test(cleaned)) {
      setError("Enter the exact 6-digit test code (leading zeros preserved).");
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiRequest("/api/tests/join", {
        method: "POST",
        body: { code: cleaned, prn: prn.trim(), roll_number: rollNumber.trim() },
      });
      toast.success(res.already_joined ? `Returned to ${res.test.title}` : `Joined ${res.test.title}`);
      onClose();
      setCode("");
      navigate(`/tests/${res.test.id}/lobby`);
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="cz-modal-overlay"
      role="dialog"
      aria-modal="true"
      aria-labelledby="join-test-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose?.();
      }}
    >
      <div className="cz-modal cz-modal-anim">
        <div className="cz-card-header">
          <h2 id="join-test-title" className="cz-card-title">
            Join Test Room
          </h2>
          <button type="button" className="cz-icon-btn" aria-label="Close dialog" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <p style={{ fontSize: "0.875rem", color: "var(--cz-text-secondary)", marginBottom: 16 }}>
          Enter the six-digit room code shared by your faculty host. Leading zeros are preserved.
        </p>

        {!user ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="cz-alert cz-alert-info">
              <div>Please sign in with a verified student account to join a test room.</div>
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="cz-btn cz-btn-secondary" onClick={onClose}>Cancel</button>
              <Link to="/login" className="cz-btn cz-btn-primary" onClick={onClose}>Sign In</Link>
            </div>
          </div>
        ) : (
          <form className="cz-form-grid" onSubmit={handleSubmit}>
            {error && <div className="cz-alert cz-alert-error" role="alert">{error}</div>}
            <div className="cz-field">
              <label htmlFor="join-code-input">6-Digit Test Code</label>
              <input
                id="join-code-input"
                type="text"
                inputMode="numeric"
                maxLength={6}
                placeholder="012345"
                className="cz-input"
                autoFocus
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/[^\d]/g, "").slice(0, 6))}
                required
                style={{ fontFamily: "var(--cz-font-mono)", fontSize: "1.25rem", letterSpacing: "0.24em", textAlign: "center" }}
              />
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <div className="cz-field">
                <label htmlFor="join-prn">PRN (if required)</label>
                <input
                  id="join-prn"
                  type="text"
                  className="cz-input"
                  value={prn}
                  onChange={(e) => setPrn(e.target.value)}
                />
              </div>
              <div className="cz-field">
                <label htmlFor="join-roll">Roll Number</label>
                <input
                  id="join-roll"
                  type="text"
                  className="cz-input"
                  value={rollNumber}
                  onChange={(e) => setRollNumber(e.target.value)}
                />
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 6 }}>
              <button type="button" className="cz-btn cz-btn-secondary" onClick={onClose}>
                Cancel
              </button>
              <button type="submit" className="cz-btn cz-btn-primary" disabled={submitting || code.length !== 6}>
                {submitting ? "Joining…" : "Join Room"}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
