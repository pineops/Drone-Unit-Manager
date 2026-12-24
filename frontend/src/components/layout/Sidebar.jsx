/**
 * Collapsible sidebar navigation with role-based filtering and configurable item order.
 */
import { useState, useEffect } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { api } from '@/api/client'
import { ChevronLeft, ChevronRight, LogOut, BookOpen } from 'lucide-react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'
import { NAV_ITEMS, GROUP_ORDER, canViewEntry } from '@/lib/sidebarNav'

/**
 * Lazy import functions per route. Calling these populates Vite's module
 * cache so when React.lazy resolves the component later, the chunk is already
 * downloaded. Triggered on hover/focus (high priority) and on idle (low
 * priority) below.
 */
const PRELOADERS = {
  '/': () => import('@/pages/DashboardPage'),
  '/analytics': () => import('@/pages/AnalyticsPage'),
  '/weather': () => import('@/pages/WeatherPage'),
  '/airspace': () => import('@/pages/AirspacePage'),
  '/flight-plans': () => import('@/pages/FlightPlansPage'),
  '/checklists': () => import('@/pages/ChecklistPage'),
  '/flights': () => import('@/pages/FlightsPage'),
  '/missions': () => import('@/pages/MissionLogPage'),
  '/training': () => import('@/pages/TrainingLogPage'),
  '/pilots': () => import('@/pages/PilotsPage'),
  '/fleet': () => import('@/pages/FleetPage'),
  '/fleet-health': () => import('@/pages/FleetHealthPage'),
  '/certifications': () => import('@/pages/CertificationsPage'),
  '/maintenance': () => import('@/pages/MaintenancePage'),
  '/compliance': () => import('@/pages/CompliancePage'),
  '/operating-authority': () => import('@/pages/OperatingAuthorityPage'),
  '/alerts': () => import('@/pages/AlertsPage'),
  '/incidents': () => import('@/pages/IncidentPage'),
  '/media': () => import('@/pages/MediaPage'),
  '/documents': () => import('@/pages/DocumentStoragePage'),
  '/reports': () => import('@/pages/ReportsPage'),
  '/settings': () => import('@/pages/SettingsPage'),
  '/audit-log': () => import('@/pages/AuditLogPage'),
}

/**
 * Sidebar navigation component with collapse toggle and mobile slide-in support.
 * Fetches badge counts for flights needing review and pending flight plans.
 * Supports server-side configuration for item visibility and ordering.
 * @param {Object} props
 * @param {boolean} props.mobileOpen - Whether the mobile sidebar drawer is open.
 * @param {Function} props.onMobileClose - Callback to close the mobile sidebar.
 */
export function Sidebar({ mobileOpen, onMobileClose }) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sidebar-collapsed') === 'true')
  const [reviewCount, setReviewCount] = useState(0)
  const [pendingPlansCount, setPendingPlansCount] = useState(0)
  const { user, logout, can } = useAuth()
  const toast = useToast()
  const [signingOut, setSigningOut] = useState(false)
  const canSeeFlights = can('flights.view')
  const canSeePlans = can('flight_plans.view')
  const location = useLocation()

  // The page shows the sign-out only once the server has ended the session; if
  // it could not, say so and leave the button to try again. The button stays
  // enabled (keeping focus) and ignores clicks while a sign-out is in flight.
  const handleLogout = async () => {
    if (signingOut) return
    setSigningOut(true)
    try {
      await logout()
    } catch (err) {
      toast.error(`Could not sign out: ${err.message}. You are still signed in; try again.`)
    } finally {
      setSigningOut(false)
    }
  }

  const toggleCollapsed = () => {
    setCollapsed(prev => {
      const next = !prev
      localStorage.setItem('sidebar-collapsed', String(next))
      globalThis.dispatchEvent(new CustomEvent('sidebar-toggle', { detail: { collapsed: next } }))
      return next
    })
  }

  const [sidebarConfig, setSidebarConfig] = useState(null)
  const [showGroups, setShowGroups] = useState(true)

  // Static sidebar config (visibility/order/grouping) is fetched once on mount;
  // it does not change between navigations.
  useEffect(() => {
    api.get('/settings')
      .then(data => {
        const cfg = data.find(s => s.key === 'sidebar_config')
        if (cfg?.value) {
          try { setSidebarConfig(JSON.parse(cfg.value)) } catch { /* invalid JSON, keep defaults */ }
        }
        const sg = data.find(s => s.key === 'sidebar_show_groups')
        if (sg?.value !== undefined) {
          setShowGroups(sg.value !== 'false')
        }
      })
      .catch(err => console.warn('Failed to fetch sidebar config:', err.message))
  }, [])

  // Badge counts can change as the user works, so refresh them on each
  // navigation.
  useEffect(() => {
    if (canSeeFlights) {
      api.get('/flights/count?review_status=needs_review')
        .then(data => setReviewCount(data.count))
        .catch(err => console.warn('Failed to fetch review count:', err.message))
    }
    if (canSeePlans) {
      api.get('/flight-plans/pending/count')
        .then(data => setPendingPlansCount(data.count))
        .catch(err => console.warn('Failed to fetch pending plans count:', err.message))
    }
  }, [location.pathname, canSeeFlights, canSeePlans])

  // Idle preload of the most-likely-next routes so the first nav click feels
  // instant even on a cold app load. Runs once per mount during browser idle.
  useEffect(() => {
    if (typeof globalThis === 'undefined' || !globalThis.requestIdleCallback) return
    const idleId = globalThis.requestIdleCallback(() => {
      ['/flights', '/pilots', '/fleet', '/compliance'].forEach(path => {
        PRELOADERS[path]?.()
      })
    }, { timeout: 4000 })
    return () => globalThis.cancelIdleCallback?.(idleId)
  }, [])

  const preload = (path) => PRELOADERS[path]?.()

  return (
    <aside
      className={cn(
        'fixed inset-y-0 left-0 bg-sidebar border-r border-border flex flex-col transition-all duration-300 z-50',
        // Below lg (phones and tablets): an overlay that slides in/out
        'max-lg:w-60',
        mobileOpen ? 'max-lg:translate-x-0' : 'max-lg:-translate-x-full',
        // lg and up: docked, with collapse behavior
        collapsed ? 'lg:w-16' : 'lg:w-60'
      )}
    >
      {/* Logo */}
      <div className="h-16 max-lg:h-14 flex items-center px-4 border-b border-border">
        <QuadcopterIcon className="w-7 h-7 text-primary shrink-0" />
        {(!collapsed || mobileOpen) && (
          <span className="ml-3 font-semibold text-lg text-foreground whitespace-nowrap">
            Drone Unit Manager
          </span>
        )}
      </div>

      {/* Navigation */}
      <nav className="flex-1 py-4 overflow-y-auto">
        {(() => {
          const showLabels = !collapsed || mobileOpen
          let items = NAV_ITEMS.filter(item => canViewEntry(item.view, can))
          if (sidebarConfig && Array.isArray(sidebarConfig)) {
            const configMap = {}
            sidebarConfig.forEach(c => { configMap[c.to] = c })
            items = items
              .filter(item => {
                return configMap[item.to]?.visible !== false
              })
              .sort((a, b) => (configMap[a.to]?.order ?? 999) - (configMap[b.to]?.order ?? 999))
          }

          const renderLink = (item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              onClick={() => onMobileClose?.()}
              onMouseEnter={() => preload(item.to)}
              onFocus={() => preload(item.to)}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 px-4 py-2.5 mx-2 rounded-lg text-sm transition-all duration-150 hover:translate-x-0.5',
                  isActive
                    // Dark text for 4.5:1 on the tint; the icon and edge carry the accent.
                    ? 'bg-primary/10 text-sidebar-foreground [&>svg]:text-primary border-l-2 border-primary font-medium'
                    : 'text-sidebar-foreground hover:bg-sidebar-accent hover:text-foreground'
                )
              }
            >
              <item.icon className="w-5 h-5 shrink-0" />
              {showLabels && <span className="flex-1 whitespace-nowrap">{item.label}</span>}
              {showLabels && item.badge === 'reviewCount' && reviewCount > 0 && (
                <span className="bg-destructive text-destructive-foreground text-xs px-1.5 py-0.5 rounded-full font-medium">
                  {reviewCount}
                </span>
              )}
              {showLabels && item.badge === 'pendingPlansCount' && pendingPlansCount > 0 && (
                <span className="bg-amber-700 text-white text-xs px-1.5 py-0.5 rounded-full font-medium">
                  {pendingPlansCount}
                </span>
              )}
            </NavLink>
          )

          // Grouped sections when expanded and showGroups is on. Custom sidebar
          // order (if set) sorts items within each group; cross-group reordering
          // is intentionally preserved only when groups are off.
          if (showLabels && showGroups) {
            return GROUP_ORDER.map(group => {
              const groupItems = items.filter(it => it.group === group)
              if (groupItems.length === 0) return null
              return (
                <div key={group} className="mb-1">
                  <div className="px-4 pt-3 pb-1 text-xs uppercase tracking-wider text-muted-foreground font-semibold">{group}</div>
                  {groupItems.map(renderLink)}
                </div>
              )
            })
          }
          return items.map(renderLink)
        })()}
      </nav>

      {/* User Manual link */}
      <div className="px-2 pb-2">
        <NavLink
          to="/manual"
          onClick={() => onMobileClose?.()}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-3 px-4 py-2.5 mx-0 rounded-lg text-sm transition-all duration-150 hover:translate-x-0.5',
              isActive
                ? 'bg-primary/10 text-primary border-l-2 border-primary font-medium'
                : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground'
            )
          }
        >
          <BookOpen className="w-5 h-5 shrink-0" />
          {(!collapsed || mobileOpen) && (
            <span className="whitespace-nowrap">User Manual</span>
          )}
        </NavLink>
      </div>

      {/* User section */}
      <div className="border-t border-border p-3">
        {(!collapsed || mobileOpen) && user && (
          <div className="flex items-center gap-2 px-2 mb-2">
            <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center text-primary-foreground text-sm font-medium">
              {user.display_name?.charAt(0) || 'U'}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium text-foreground truncate">{user.display_name}</p>
              <p className="text-xs text-muted-foreground">{user.role}</p>
            </div>
            <button onClick={handleLogout} aria-label="Log out" aria-busy={signingOut}
              className="text-muted-foreground hover:text-foreground p-1">
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        )}
        <button
          onClick={toggleCollapsed}
          aria-label="Toggle sidebar"
          className="hidden lg:flex w-full items-center justify-center p-2 text-muted-foreground hover:text-foreground hover:bg-sidebar-accent rounded-lg transition-colors"
        >
          {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
        </button>
      </div>
    </aside>
  )
}
