import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./styles/app.css";
import "./styles/polish.css";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import AppShell from "./components/AppShell.jsx";
import JoinTestModal from "./components/JoinTestModal.jsx";
import { RoleGuard, ToastProvider } from "./components/UiHelpers.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import { ForcePasswordChangePage, ForgotPasswordPage, LoginPage, RegisterPage, VerifyOtpPage } from "./pages/AuthPages.jsx";
import ProblemsPage from "./pages/ProblemsPage.jsx";
import PracticeWorkspace from "./pages/PracticeWorkspace.jsx";
import ProblemBankPage from "./pages/ProblemBankPage.jsx";
import { CreateTestPage, FacultyBatchesPage, FacultyTestControlPage, FacultyTestsPage } from "./pages/FacultyPages.jsx";
import { StrictExamPage, StudentTestsPage, TestLobbyPage } from "./pages/ExamPages.jsx";
import {
  AdminApprovalsPage,
  AdminAuditPage,
  AdminUsersPage,
  AdminWorkerHealthPage,
  AnalyticsPage,
  ContestsPage,
  LeaderboardPage,
  SettingsPage,
  SubmissionsPage,
} from "./pages/CommunityAndAdminPages.jsx";

function ShellRoute({ children, onOpenJoinTest }) {
  return <AppShell onOpenJoinTest={onOpenJoinTest}>{children}</AppShell>;
}

function AppRoutes() {
  const [joinOpen, setJoinOpen] = useState(false);
  const { user } = useAuth();
  const scopeKey = user?.id || "anon";

  return (
    <BrowserRouter>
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

      <JoinTestModal open={joinOpen} onClose={() => setJoinOpen(false)} />
    </BrowserRouter>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </ToastProvider>
  );
}
