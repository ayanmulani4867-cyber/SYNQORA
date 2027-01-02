import { useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Award,
  BarChart3,
  Bell,
  BookOpen,
  ClipboardCheck,
  Code2,
  FilePlus2,
  FolderKanban,
  History,
  LayoutDashboard,
  LogIn,
  LogOut,
  Menu,
  Search,
  Server,
  Settings,
  ShieldCheck,
  Trophy,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { apiRequest } from "../api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ThemeToggle } from "../context/ThemeContext.jsx";
import { makeSwrScope, prefetchSwr } from "../swrCache.js";

const _ROUTE_PREFETCH = {
  "/problems": {
    chunk: null,
    api: () => "/api/problems?scope=public&page=1&limit=12",
  },
  "/": {
    chunk: null,
    api: (user) => {
      if (!user) return "/api/problems?limit=5";
      if (user.role === "admin") return "/api/admin/overview";
      if (user.role === "faculty") return "/api/dashboard/faculty";
      return "/api/dashboard/student";
    },
  },
  "/tests": {
    chunk: () => import("../pages/ExamPages.jsx"),
    api: (user) => (user ? "/api/tests?scope=mine" : null),
  },
  "/contests": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: () => "/api/contests",
  },
  "/leaderboard": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: () => "/api/leaderboard",
  },
  "/submissions": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: (user) => (user ? "/api/submissions" : null),
  },
  "/analytics": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: (user) => (user ? "/api/dashboard/student" : null),
  },
  "/bank": {
    chunk: () => import("../pages/ProblemBankPage.jsx"),
    api: null,
  },
  "/faculty/tests": {
    chunk: () => import("../pages/FacultyPages.jsx"),
    api: null,
  },
  "/faculty/tests/new": {
    chunk: () => import("../pages/FacultyPages.jsx"),
    api: null,
  },
  "/faculty/batches": {
    chunk: () => import("../pages/FacultyPages.jsx"),
    api: null,
  },
  "/admin/approvals": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: null,
  },
  "/admin/users": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: null,
  },
  "/admin/audit": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: null,
  },
  "/admin/health": {
    chunk: () => import("../pages/CommunityAndAdminPages.jsx"),
    api: null,
  },
};

function prefetchRoute(to, user, sessionMode) {
  const entry = _ROUTE_PREFETCH[to];
  if (!entry) return;
  if (entry.chunk) {
    entry.chunk().catch(() => null);
  }
  const apiPath = entry.api ? entry.api(user) : null;
  if (apiPath) {
    const scope = makeSwrScope(user, sessionMode);
    prefetchSwr(scope, apiPath, () => apiRequest(apiPath), { minAgeMs: 8000 });
  }
}

function getNavItems(user) {
  if (user?.role === "admin") {
    return [
      { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
      { to: "/admin/approvals", label: "Approvals", icon: UserCheck },
      { to: "/admin/users", label: "Accounts", icon: Users },
      { to: "/bank", label: "Question Bank", icon: Code2 },
      { to: "/faculty/tests", label: "Tests", icon: ClipboardCheck },
      { to: "/contests", label: "Contests", icon: Trophy },
      { to: "/admin/audit", label: "Audit Logs", icon: ShieldCheck },
      { to: "/admin/health", label: "Worker Health", icon: Server },
    ];
  }
  if (user?.role === "faculty") {
    return [
      { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
      { to: "/faculty/tests", label: "My Tests", icon: ClipboardCheck },
      { to: "/faculty/tests/new", label: "Create Test", icon: FilePlus2 },
      { to: "/bank", label: "Question Bank", icon: Code2 },
      { to: "/faculty/batches", label: "My Batches", icon: FolderKanban },
      { to: "/problems", label: "Library", icon: BookOpen },
      { to: "/leaderboard", label: "Leaderboard", icon: Award },
    ];
  }
  return [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/problems", label: "Problems", icon: Code2 },
    { to: "/tests", label: "Tests", icon: ClipboardCheck },
    { to: "/contests", label: "Contests", icon: Trophy },
    { to: "/leaderboard", label: "Leaderboard", icon: Award },
    { to: "/submissions", label: "Submissions", icon: History },
    { to: "/analytics", label: "Analytics", icon: BarChart3 },
  ];
}

export default function AppShell({ children, onOpenJoinTest }) {
  const { user, logout, runnerConfigured, readyChecked, sessionMode } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [scrolled, setScrolled] = useState(false);
  const searchRef = useRef(null);
  const rightRef = useRef(null);

  const navItems = getNavItems(user);
  const initials = (user?.display_name || user?.username || "G")
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || "")
    .join("");

  // Track topbar scroll elevation without unnecessary re-renders
  useEffect(() => {
    function onScroll() {
      const next = window.scrollY > 8;
      setScrolled((prev) => (prev === next ? prev : next));
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Sync search bar on back/forward navigation to /problems?q=...
  useEffect(() => {
    if (location.pathname === "/problems") {
      const q = new URLSearchParams(location.search).get("q") || "";
      setSearchQuery(q);
    }
  }, [location.pathname, location.search]);

  // Lock body scroll when mobile drawer is open
  useEffect(() => {
    if (drawerOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => {
      document.body.style.overflow = "";
    };
  }, [drawerOpen]);

  // Keyboard shortcuts + outside-click popover dismissal
  useEffect(() => {
    function onKeyDown(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchRef.current?.focus();
      } else if (e.key === "Escape") {
        setDrawerOpen(false);
        setProfileOpen(false);
        setNotifOpen(false);
      }
    }
    function onMouseDown(e) {
      if (rightRef.current && !rightRef.current.contains(e.target)) {
        setProfileOpen(false);
        setNotifOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onMouseDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onMouseDown);
    };
  }, []);

  function handleSearchSubmit(e) {
    e.preventDefault();
    const q = searchQuery.trim();
    navigate(q ? `/problems?q=${encodeURIComponent(q)}` : "/problems");
    setDrawerOpen(false);
  }

  async function handleLogout() {
    setProfileOpen(false);
    await logout();
    navigate("/login", { replace: true });
  }

  if (user?.must_change_password && location.pathname !== "/change-password") {
    return <Navigate to="/change-password" replace />;
  }

  const notifications = [];
  if (user?.role === "faculty" && user?.faculty_status === "pending") {
    notifications.push({
      id: "fac-pending",
      text: "Your faculty account is pending admin approval before teaching features unlock.",
    });
  }
  if (readyChecked && !runnerConfigured) {
    notifications.push({
      id: "runner-off",
      text: "Code execution runner is not configured yet (ONLINECOMPILER_API_KEY or RUNNER_URL unset). Draft saving works normally.",
    });
  }

  return (
    <div className="cz-shell">
      <a href="#main-content" className="cz-skip-link">
        Skip to main content
      </a>

      <div
        className={`cz-backdrop ${drawerOpen ? "open" : ""}`}
        aria-hidden="true"
        onClick={() => setDrawerOpen(false)}
      />

      <aside className={`cz-sidebar ${drawerOpen ? "open" : ""}`} aria-label="Main navigation">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <Link to="/" className="cz-brand" onClick={() => setDrawerOpen(false)}>
            <span className="cz-brand-badge" aria-hidden="true">
              &lt;/&gt;
            </span>
            <span>SYNQORA</span>
          </Link>
          {drawerOpen && (
            <button
              type="button"
              className="cz-icon-btn"
              aria-label="Close navigation menu"
              onClick={() => setDrawerOpen(false)}
              style={{ marginRight: 8 }}
            >
              <X size={18} />
            </button>
          )}
        </div>

        <nav className="cz-nav">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => `cz-nav-link ${isActive ? "active" : ""}`}
                onMouseEnter={() => prefetchRoute(item.to, user, sessionMode)}
                onFocus={() => prefetchRoute(item.to, user, sessionMode)}
                onClick={() => setDrawerOpen(false)}
              >
                <Icon size={18} aria-hidden="true" />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="cz-sidebar-promo" aria-hidden="true">
          <div className="cz-sidebar-promo-badge">&lt;/&gt;</div>
          <strong>Practice • Learn • Improve</strong>
          <p>Build full programs from a blank editor</p>
        </div>

        <div className="cz-sidebar-footer">
          <NavLink
            to="/settings"
            className={({ isActive }) => `cz-nav-link ${isActive ? "active" : ""}`}
            onClick={() => setDrawerOpen(false)}
          >
            <Settings size={18} aria-hidden="true" />
            <span>Settings</span>
          </NavLink>
        </div>
      </aside>

      <div className="cz-main-col">
        <header className={`cz-topbar ${scrolled ? "scrolled" : ""}`}>
          <div className="cz-topbar-left">
            <button
              type="button"
              className="cz-menu-btn"
              aria-label="Open navigation menu"
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen((v) => !v)}
            >
              <Menu size={18} />
            </button>

            <form className="cz-search-box" onSubmit={handleSearchSubmit} role="search">
              <Search size={16} aria-hidden="true" />
              <label htmlFor="cz-global-search" className="sr-only">
                Search problems, tests, or contests
              </label>
              <input
                ref={searchRef}
                id="cz-global-search"
                type="search"
                className="cz-search-input"
                placeholder="Search problems, tests, contests…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
              <span className="cz-kbd" aria-hidden="true">
                ⌘K
              </span>
            </form>
          </div>

          <div className="cz-topbar-right" ref={rightRef}>
            {user?.role === "student" && onOpenJoinTest && (
              <button
                type="button"
                className="cz-btn cz-btn-soft cz-btn-sm"
                onClick={onOpenJoinTest}
              >
                Join Test
              </button>
            )}

            <ThemeToggle />

            <div style={{ position: "relative" }}>
              <button
                type="button"
                className="cz-icon-btn"
                aria-label="Notifications"
                aria-expanded={notifOpen}
                onClick={() => {
                  setNotifOpen((v) => !v);
                  setProfileOpen(false);
                }}
              >
                <Bell size={18} />
                {notifications.length > 0 && <span className="cz-notif-dot" />}
              </button>
              {notifOpen && (
                <div className="cz-popover cz-modal-anim" role="region" aria-label="Notifications">
                  <div className="cz-popover-header">
                    <strong style={{ fontSize: "0.875rem" }}>Notifications</strong>
                  </div>
                  {notifications.length === 0 ? (
                    <p style={{ padding: "8px 10px", fontSize: "0.82rem", color: "var(--cz-text-muted)" }}>
                      All clear — no new notifications.
                    </p>
                  ) : (
                    notifications.map((note, idx) => (
                      <p
                        key={note.id}
                        style={{
                          padding: "8px 10px",
                          fontSize: "0.82rem",
                          color: "var(--cz-text-secondary)",
                          borderBottom: idx < notifications.length - 1 ? "1px solid var(--cz-border)" : "none",
                        }}
                      >
                        {note.text}
                      </p>
                    ))
                  )}
                </div>
              )}
            </div>

            {user ? (
              <div style={{ position: "relative" }}>
                <button
                  type="button"
                  className="cz-profile-btn"
                  aria-label="Account menu"
                  aria-expanded={profileOpen}
                  onClick={() => {
                    setProfileOpen((v) => !v);
                    setNotifOpen(false);
                  }}
                >
                  <span className="cz-avatar" aria-hidden="true">
                    {initials}
                  </span>
                  <span className="cz-profile-name">
                    {user.display_name || user.username}
                  </span>
                </button>
                {profileOpen && (
                  <div className="cz-popover cz-modal-anim" role="menu">
                    <div className="cz-popover-header">
                      <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>{user.full_name}</div>
                      <div style={{ fontSize: "0.78rem", color: "var(--cz-text-muted)" }}>
                        {user.email}
                      </div>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                        <span className="cz-badge cz-badge-info" style={{ textTransform: "capitalize" }}>
                          {user.role}
                          {user.role === "faculty" && user.faculty_status ? ` · ${user.faculty_status}` : ""}
                        </span>
                        {sessionMode === "tab_header" && (
                          <span className="cz-badge cz-badge-warning">Tab-isolated</span>
                        )}
                      </div>
                    </div>
                    <Link to="/settings" className="cz-popover-item" onClick={() => setProfileOpen(false)}>
                      <Settings size={15} /> Profile & Settings
                    </Link>
                    <button type="button" className="cz-popover-item danger" onClick={handleLogout}>
                      <LogOut size={15} /> Sign Out
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div style={{ display: "flex", gap: 8 }}>
                <Link to="/login" className="cz-btn cz-btn-secondary cz-btn-sm">
                  <LogIn size={15} /> Sign In
                </Link>
                <Link to="/register" className="cz-btn cz-btn-primary cz-btn-sm">
                  Register
                </Link>
              </div>
            )}
          </div>
        </header>

        <main className="cz-content" id="main-content" tabIndex={-1}>
          <div key={location.pathname} className="cz-page-enter" style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
