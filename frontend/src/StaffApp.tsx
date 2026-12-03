import { Route, Routes, Navigate, Outlet } from 'react-router-dom'
import { RequireRole } from './components/chrome'
import { ReviewConsoleShell } from './staff/chrome'
import ErrorBoundary from './components/ErrorBoundary'
import NotFound from './pages/NotFound'
import ReviewQueue from './pages/review/Queue'
import ReviewItem from './pages/review/ItemDetail'
import AdminDashboard from './pages/admin/Dashboard'
import AdminChallenges from './pages/admin/Challenges'
import { AdminShell } from './admin/AdminShell'
import AdminOverview from './pages/admin/Overview'
import AdminParticipantsTeams from './pages/admin/ParticipantsTeams'
import AdminEvaluations from './pages/admin/Evaluations'
import AdminScoreboard from './pages/admin/Scoreboard'
import AdminMalpractice from './pages/admin/Malpractice'
import AdminInfrastructure from './pages/admin/Infrastructure'
import AdminEventConfig from './pages/admin/EventConfig'
import AdminAccounts from './pages/admin/AdminAccounts'
import AdminNotificationCentre from './pages/admin/NotificationCentre'
import AdminGroundTruthBugs from './pages/admin/GroundTruthBugs'
import AdminGroundTruthFlags from './pages/admin/GroundTruthFlags'
import AdminLogin from './pages/admin/AdminLogin'
import AdminPasswordReset from './pages/admin/AdminPasswordReset'

// REM-002 Wave 4 (spec §4.8): the STAFF artifact (admin.html entry,
// dist/staff). Admin + reviewer surfaces only; this module and everything
// it imports are excluded from the public participant build by construction
// (two entries, no lazy chunks); scripts/check_participant_bundle.sh proves
// it in CI. Unauthenticated staff land on /admin/login, never on the
// participant sign-in page.
export default function StaffApp() {
  return (
    <ErrorBoundary>
      <Routes>
      {/* Staff origin root: the admin console is the default surface. */}
      <Route path="/" element={<Navigate to="/admin" replace />} />

      {/* Reviewer console */}
      <Route
        path="/review"
        element={
          <RequireRole roles={['reviewer']} loginPath="/admin/login">
            <ReviewConsoleShell>
              <Routes>
                <Route index element={<ReviewQueue />} />
                <Route path="items/:itemId" element={<ReviewItem />} />
              </Routes>
            </ReviewConsoleShell>
          </RequireRole>
        }
      />

      {/* Admin authentication: single shared admin login entry point */}
      <Route path="/admin/login" element={<AdminLogin />} />

      {/* Password reset works without email and without an existing session */}
      <Route path="/admin/admins/reset" element={<AdminPasswordReset />} />

      {/* Organizer / admin console with persistent sidebar */}
      <Route
        path="/admin"
        element={
          <RequireRole roles={['organizer', 'admin']} loginPath="/admin/login">
            <AdminShell>
              <Outlet />
            </AdminShell>
          </RequireRole>
        }
      >
        <Route index element={<AdminOverview />} />
        <Route path="participants" element={<AdminParticipantsTeams />} />
        <Route path="evaluations" element={<AdminEvaluations />} />
        <Route path="scoreboard" element={<AdminScoreboard />} />
        <Route path="malpractice" element={<AdminMalpractice />} />
        <Route path="infrastructure" element={<AdminInfrastructure />} />
        <Route path="event-config" element={<AdminEventConfig />} />
        <Route path="admins" element={<AdminAccounts />} />
        <Route path="notifications" element={<AdminNotificationCentre />} />
        <Route path="operations" element={<AdminDashboard />} />
        <Route path="challenges" element={<AdminChallenges />} />
        {/* Ground-truth authoring (REM-002): staff-only surfaces; challenge
            answer-key bugs/flags behind step-up + sealed-version rules. They
            live ONLY in this artifact; the participant build cannot reach
            them. */}
        <Route path="ground-truth-bugs" element={<AdminGroundTruthBugs />} />
        <Route path="ground-truth-flags" element={<AdminGroundTruthFlags />} />
      </Route>

      <Route path="*" element={<NotFound />} />
    </Routes>
    </ErrorBoundary>
  )
}
