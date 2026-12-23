/**
 * Root application component with routing, providers, lazy-loaded pages, and error boundaries.
 */
import React, { useState, useEffect, lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from '@/contexts/AuthContext'
import { ThemeProvider, useTheme } from '@/contexts/ThemeContext'
import { ToastProvider } from '@/contexts/ToastContext'
import { Layout } from '@/components/layout/Layout'
import { api } from '@/api/client'
import { setDisplayTimezone } from '@/lib/utils'

/**
 * Top-level error boundary that catches unhandled rendering errors.
 * Displays a full-screen fallback with a reload button.
 */
class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, error: null }
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error }
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-bg flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-xl p-8 max-w-md text-center">
            <h2 className="text-xl font-semibold text-foreground mb-2">Something went wrong</h2>
            <p className="text-muted-foreground mb-4">{this.state.error?.message || 'An unexpected error occurred.'}</p>
            <button onClick={() => globalThis.location.reload()} className="px-4 py-2 bg-primary text-primary-foreground rounded-lg">
              Reload Page
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

const SetupPage = lazy(() => import('@/pages/SetupPage'))
const LoginPage = lazy(() => import('@/pages/LoginPage'))
const ForgotPasswordPage = lazy(() => import('@/pages/ForgotPasswordPage'))
const ResetPasswordPage = lazy(() => import('@/pages/ResetPasswordPage'))
const ConfirmEmailPage = lazy(() => import('@/pages/ConfirmEmailPage'))
const SignInLinkPage = lazy(() => import('@/pages/SignInLinkPage'))
const DashboardPage = lazy(() => import('@/pages/DashboardPage'))
const AnalyticsPage = lazy(() => import('@/pages/AnalyticsPage'))
const FlightsPage = lazy(() => import('@/pages/FlightsPage'))
const FlightDetailPage = lazy(() => import('@/pages/FlightDetailPage'))
const PilotsPage = lazy(() => import('@/pages/PilotsPage'))
const PilotDetailPage = lazy(() => import('@/pages/PilotDetailPage'))
const FleetPage = lazy(() => import('@/pages/FleetPage'))
const VehicleDetailPage = lazy(() => import('@/pages/VehicleDetailPage'))
const BatteryDetailPage = lazy(() => import('@/pages/BatteryDetailPage'))
const ControllerDetailPage = lazy(() => import('@/pages/ControllerDetailPage'))
const SensorDetailPage = lazy(() => import('@/pages/SensorDetailPage'))
const AttachmentDetailPage = lazy(() => import('@/pages/AttachmentDetailPage'))
const DockDetailPage = lazy(() => import('@/pages/DockDetailPage'))
const OtherEquipmentDetailPage = lazy(() => import('@/pages/OtherEquipmentDetailPage'))
const CertificationsPage = lazy(() => import('@/pages/CertificationsPage'))
const MaintenancePage = lazy(() => import('@/pages/MaintenancePage'))
const MediaPage = lazy(() => import('@/pages/MediaPage'))
const ReportsPage = lazy(() => import('@/pages/ReportsPage'))
const CheckoutsPage = lazy(() => import('@/pages/CheckoutsPage'))
const NotFoundPage = lazy(() => import('@/pages/NotFoundPage'))
const AlertsPage = lazy(() => import('@/pages/AlertsPage'))
const MissionLogPage = lazy(() => import('@/pages/MissionLogPage'))
const TrainingLogPage = lazy(() => import('@/pages/TrainingLogPage'))
const DocumentStoragePage = lazy(() => import('@/pages/DocumentStoragePage'))
const SettingsPage = lazy(() => import('@/pages/SettingsPage'))
const AuditLogPage = lazy(() => import('@/pages/AuditLogPage'))
const IncidentPage = lazy(() => import('@/pages/IncidentPage'))
const FlightPlansPage = lazy(() => import('@/pages/FlightPlansPage'))
const WeatherPage = lazy(() => import('@/pages/WeatherPage'))
const FleetHealthPage = lazy(() => import('@/pages/FleetHealthPage'))
const ChecklistPage = lazy(() => import('@/pages/ChecklistPage'))
const CompliancePage = lazy(() => import('@/pages/CompliancePage'))
// Flight Requirements is a tab of Compliance; its old address still works.
const LegacyRequirementsRedirect = lazy(() => import('@/pages/CompliancePage')
  .then(module => ({ default: module.LegacyRequirementsRedirect })))
const OperatingAuthorityPage = lazy(() => import('@/pages/OperatingAuthorityPage'))
const UserManualPage = lazy(() => import('@/pages/UserManualPage'))
const AirspacePage = lazy(() => import('@/pages/AirspacePage'))
const CalendarPage = lazy(() => import('@/pages/CalendarPage'))

/** Loading spinner displayed during lazy-loaded page transitions. */
function Spinner() {
  return (
    <div className="flex items-center justify-center h-64">
      <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" />
    </div>
  )
}

/**
 * Route guard that redirects unauthenticated users to /login.
 * Shows a spinner while the auth state is being resolved.
 * @param {Object} props
 * @param {React.ReactNode} props.children - Protected page content.
 */
function ProtectedRoute({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <div className="min-h-screen bg-background flex items-center justify-center"><Spinner /></div>
  if (!user) return <Navigate to="/login" replace />
  return children
}

/**
 * Route guard for admin-only pages. Mirrors ProtectedRoute but also requires
 * the authenticated user to be an admin; non-admins are redirected home.
 * UI polish only — the backend already enforces admin on these endpoints.
 * @param {Object} props
 * @param {React.ReactNode} props.children - Admin-only page content.
 * @param {string} [props.view] - A permission that also opens the page.
 */
function AdminRoute({ children, view }) {
  const { user, loading, isAdmin, can } = useAuth()
  if (loading) return <div className="min-h-screen bg-background flex items-center justify-center"><Spinner /></div>
  if (!user) return <Navigate to="/login" replace />
  if (!isAdmin && !(view && can(view))) return <Navigate to="/" replace />
  return children
}

/**
 * Defines all application routes with lazy-loaded page components.
 * Checks for first-time setup requirement before rendering the main app.
 */
function AppRoutes() {
  const { user, loading } = useAuth()
  const [setupRequired, setSetupRequired] = useState(null)
  const [recovery, setRecovery] = useState(false)
  const [tzLoaded, setTzLoaded] = useState(false)

  useEffect(() => {
    api.get('/auth/setup-required')
      .then(d => { setSetupRequired(d.setup_required); setRecovery(!!d.recovery) })
      .catch(() => setSetupRequired(false))
  }, [])

  // Load the signed-in user's display timezone. Only the async completion sets
  // state; a signed-out (or still-loading) session needs no fetch, so readiness
  // for that case is derived below rather than set synchronously in the effect.
  useEffect(() => {
    if (loading || !user) return
    api.get('/settings/display_timezone')
      .then(d => setDisplayTimezone(d.value || 'America/Chicago'))
      .catch(() => setDisplayTimezone('America/Chicago'))
      .finally(() => setTzLoaded(true))
  }, [user, loading])

  const tzReady = !loading && (!user || tzLoaded)

  if (loading || setupRequired === null || !tzReady) return <div className="min-h-screen bg-background flex items-center justify-center"><Spinner /></div>
  if (setupRequired) return <Suspense fallback={<Spinner />}><SetupPage recovery={recovery} /></Suspense>

  return (
    <Suspense fallback={<Spinner />}>
      <Routes>
        <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
        {/* Reached from emailed links and the server's command line, signed in or not. */}
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route path="/confirm-email" element={<ConfirmEmailPage />} />
        <Route path="/sign-in-link" element={<SignInLinkPage />} />
        <Route
          element={
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          }
        >
          <Route path="/" element={<DashboardPage />} />
          <Route path="/weather" element={<WeatherPage />} />
          <Route path="/airspace" element={<AirspacePage />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/flights" element={<FlightsPage />} />
          <Route path="/flights/:id" element={<FlightDetailPage />} />
          <Route path="/missions" element={<MissionLogPage />} />
          <Route path="/training" element={<TrainingLogPage />} />
          <Route path="/pilots" element={<PilotsPage />} />
          <Route path="/pilots/:id" element={<PilotDetailPage />} />
          <Route path="/fleet" element={<FleetPage />} />
          <Route path="/fleet-health" element={<FleetHealthPage />} />
          <Route path="/fleet/vehicles/:id" element={<VehicleDetailPage />} />
          <Route path="/fleet/batteries/:id" element={<BatteryDetailPage />} />
          <Route path="/fleet/controllers/:id" element={<ControllerDetailPage />} />
          <Route path="/fleet/sensors/:id" element={<SensorDetailPage />} />
          <Route path="/fleet/attachments/:id" element={<AttachmentDetailPage />} />
          <Route path="/fleet/docks/:id" element={<DockDetailPage />} />
          <Route path="/fleet/other/:id" element={<OtherEquipmentDetailPage />} />
          <Route path="/certifications" element={<CertificationsPage />} />
          <Route path="/maintenance" element={<MaintenancePage />} />
          <Route path="/media" element={<MediaPage />} />
          <Route path="/documents" element={<DocumentStoragePage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/alerts" element={<AlertsPage />} />
          <Route path="/incidents" element={<IncidentPage />} />
          <Route path="/flight-plans" element={<FlightPlansPage />} />
          <Route path="/checklists" element={<ChecklistPage />} />
          <Route path="/compliance" element={<CompliancePage />} />
          <Route path="/operating-authority" element={<OperatingAuthorityPage />} />
          <Route path="/requirements" element={<LegacyRequirementsRedirect />} />
          <Route path="/currency/*" element={<LegacyRequirementsRedirect />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/audit-log" element={<AdminRoute view="audit.view"><AuditLogPage /></AdminRoute>} />
          <Route path="/manual" element={<UserManualPage />} />
          <Route path="/checkouts" element={<CheckoutsPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  )
}

/** Shows the signed-in user's saved theme, so it follows them to any browser. */
function SavedTheme() {
  const { user } = useAuth()
  const { applySavedTheme } = useTheme()
  const saved = user?.theme
  const accountId = user?.id ?? null
  useEffect(() => { applySavedTheme(saved, accountId) }, [saved, accountId, applySavedTheme])
  return null
}

/**
 * Root App component that composes all providers (Router, Theme, Auth, Toast)
 * and wraps the application in a top-level error boundary.
 */
export default function App() {
  return (
    <BrowserRouter>
      <ThemeProvider>
        <AuthProvider>
          <SavedTheme />
          <ToastProvider>
            <ErrorBoundary>
              <AppRoutes />
            </ErrorBoundary>
          </ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </BrowserRouter>
  )
}
