import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./styles/app.css";
import { AuthProvider } from "./context/AuthContext.jsx";
import AppShell from "./components/AppShell.jsx";
import JoinTestModal from "./components/JoinTestModal.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import { ForgotPasswordPage, LoginPage, RegisterPage, VerifyOtpPage } from "./pages/AuthPages.jsx";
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

export default function App() {
  const [joinOpen, setJoinOpen] = useState(false);

  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          {/* Standalone Auth & Fullscreen Coding Workspaces */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/verify" element={<VerifyOtpPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/practice/:id" element={<PracticeWorkspace />} />
          <Route path="/exam/:testId" element={<StrictExamPage />} />

          {/* Main Dashboard Shell Routes */}
          <Route path="/" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><DashboardPage onOpenJoinTest={() => setJoinOpen(true)} /></ShellRoute>} />
          <Route path="/problems" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><ProblemsPage /></ShellRoute>} />
          <Route path="/tests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><StudentTestsPage onOpenJoinTest={() => setJoinOpen(true)} /></ShellRoute>} />
          <Route path="/tests/:testId/lobby" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><TestLobbyPage /></ShellRoute>} />
          <Route path="/contests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><ContestsPage /></ShellRoute>} />
          <Route path="/leaderboard" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><LeaderboardPage /></ShellRoute>} />
          <Route path="/submissions" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><SubmissionsPage /></ShellRoute>} />
          <Route path="/analytics" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><AnalyticsPage /></ShellRoute>} />
          <Route path="/settings" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><SettingsPage /></ShellRoute>} />

          {/* Faculty & Admin Management Routes */}
          <Route path="/bank" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><ProblemBankPage /></ShellRoute>} />
          <Route path="/faculty/tests" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><FacultyTestsPage /></ShellRoute>} />
          <Route path="/faculty/tests/new" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><CreateTestPage /></ShellRoute>} />
          <Route path="/faculty/tests/:id" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><FacultyTestControlPage /></ShellRoute>} />
          <Route path="/faculty/batches" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><FacultyBatchesPage /></ShellRoute>} />

          <Route path="/admin/approvals" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><AdminApprovalsPage /></ShellRoute>} />
          <Route path="/admin/users" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><AdminUsersPage /></ShellRoute>} />
          <Route path="/admin/audit" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><AdminAuditPage /></ShellRoute>} />
          <Route path="/admin/health" element={<ShellRoute onOpenJoinTest={() => setJoinOpen(true)}><AdminWorkerHealthPage /></ShellRoute>} />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>

        <JoinTestModal open={joinOpen} onClose={() => setJoinOpen(false)} />
      </BrowserRouter>
    </AuthProvider>
  );
}
