import { lazy, Suspense, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./styles/app.css";
import "./styles/polish.css";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import { ThemeProvider } from "./context/ThemeContext.jsx";
import AppShell from "./components/AppShell.jsx";
import JoinTestModal from "./components/JoinTestModal.jsx";
import { RoleGuard, SkeletonRows, ToastProvider } from "./components/UiHelpers.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import ProblemsPage from "./pages/ProblemsPage.jsx";

// Route-level code splitting keeps non-essential pages out of the initial JS bundle.
// DashboardPage and ProblemsPage (1.9 KB gzip) stay eager so primary CTA navigation is instant.
const LoginPage = lazy(() => import("./pages/AuthPages.jsx").then((m) => ({ default: m.LoginPage })));
const RegisterPage = lazy(() => import("./pages/AuthPages.jsx").then((m) => ({ default: m.RegisterPage })));
const VerifyOtpPage = lazy(() => import("./pages/AuthPages.jsx").then((m) => ({ default: m.VerifyOtpPage })));
const ForgotPasswordPage = lazy(() => import("./pages/AuthPages.jsx").then((m) => ({ default: m.ForgotPasswordPage })));
const ForcePasswordChangePage = lazy(() => import("./pages/AuthPages.jsx").then((m) => ({ default: m.ForcePasswordChangePage })));
const PracticeWorkspace = lazy(() => import("./pages/PracticeWorkspace.jsx"));
const ProblemBankPage = lazy(() => import("./pages/ProblemBankPage.jsx"));
const FacultyTestsPage = lazy(() => import("./pages/FacultyPages.jsx").then((m) => ({ default: m.FacultyTestsPage })));
const CreateTestPage = lazy(() => import("./pages/FacultyPages.jsx").then((m) => ({ default: m.CreateTestPage })));
const FacultyTestControlPage = lazy(() => import("./pages/FacultyPages.jsx").then((m) => ({ default: m.FacultyTestControlPage })));
const FacultyBatchesPage = lazy(() => import("./pages/FacultyPages.jsx").then((m) => ({ default: m.FacultyBatchesPage })));
const StudentTestsPage = lazy(() => import("./pages/ExamPages.jsx").then((m) => ({ default: m.StudentTestsPage })));
const TestLobbyPage = lazy(() => import("./pages/ExamPages.jsx").then((m) => ({ default: m.TestLobbyPage })));
const StrictExamPage = lazy(() => import("./pages/ExamPages.jsx").then((m) => ({ default: m.StrictExamPage })));
const ContestsPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.ContestsPage })));
const LeaderboardPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.LeaderboardPage })));
const SubmissionsPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.SubmissionsPage })));
const AnalyticsPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.AnalyticsPage })));
const SettingsPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.SettingsPage })));
const AdminApprovalsPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.AdminApprovalsPage })));
const AdminUsersPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.AdminUsersPage })));
const AdminAuditPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.AdminAuditPage })));
const AdminWorkerHealthPage = lazy(() => import("./pages/CommunityAndAdminPages.jsx").then((m) => ({ default: m.AdminWorkerHealthPage })));

function PageFallback() {
  return (
    <div className="cz-card" aria-busy="true" aria-label="Loading page">
      <SkeletonRows count={4} />
    </div>
  );
}

function ShellRoute({ children, onOpenJoinTest }) {
  return (
    <AppShell onOpenJoinTest={onOpenJoinTest}>
      <Suspense fallback={<PageFallback />}>{children}</Suspense>
    </AppShell>
  );
}

function AppRoutes() {
  const [joinOpen, setJoinOpen] = useState(false);
  const { user } = useAuth();
  const scopeKey = user?.id || "anon";

  return (
    <BrowserRouter>
      <Suspense fallback={<div style={{ padding: 24 }}><PageFallback /></div>}>
        <Routes>
          {/* Standalone Auth & Fullscreen Coding Workspaces */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/verify" element={<VerifyOtpPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/change-password" element={<ForcePasswordChangePage />} />
          <Route path="/practice/:id" element={user?.must_change_password ? <Navigate to="/change-password" replace /> : <PracticeWorkspace key={scopeKey} />} />
          <Route path="/exam/:testId" element={<RoleGuard><StrictExamPage key={scopeKey} /></RoleGuard>} />

          {/* Main Dashboard Shell Routes */}
          <Route path="/" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><DashboardPage key={scopeKey} onOpenJoinTest={() => setJoinOpen(true)} /></ShellRoute>} />
          <Route path="/problems" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><ProblemsPage key={scopeKey} /></ShellRoute>} />
          <Route path="/tests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><StudentTestsPage key={scopeKey} onOpenJoinTest={() => setJoinOpen(true)} /></ShellRoute>} />
          <Route path="/tests/:testId/lobby" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard><TestLobbyPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/contests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><ContestsPage key={scopeKey} /></ShellRoute>} />
          <Route path="/leaderboard" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><LeaderboardPage key={scopeKey} /></ShellRoute>} />
          <Route path="/submissions" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard><SubmissionsPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/analytics" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard><AnalyticsPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/settings" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard><SettingsPage key={scopeKey} /></RoleGuard></ShellRoute>} />

          {/* Faculty & Admin Management Routes (Role-Guarded) */}
          <Route path="/bank" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["faculty", "admin"]} requireApprovedFaculty><ProblemBankPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/faculty/tests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["faculty", "admin"]} requireApprovedFaculty><FacultyTestsPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/faculty/tests/new" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["faculty", "admin"]} requireApprovedFaculty><CreateTestPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/faculty/tests/:id" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["faculty", "admin"]} requireApprovedFaculty><FacultyTestControlPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/faculty/batches" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["faculty", "admin"]} requireApprovedFaculty><FacultyBatchesPage key={scopeKey} /></RoleGuard></ShellRoute>} />

          <Route path="/admin/approvals" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["admin"]}><AdminApprovalsPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/admin/users" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["admin"]}><AdminUsersPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/admin/audit" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["admin"]}><AdminAuditPage key={scopeKey} /></RoleGuard></ShellRoute>} />
          <Route path="/admin/health" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><RoleGuard roles={["admin"]}><AdminWorkerHealthPage key={scopeKey} /></RoleGuard></ShellRoute>} />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>

      <JoinTestModal open={joinOpen} onClose={() => setJoinOpen(false)} />
    </BrowserRouter>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}
