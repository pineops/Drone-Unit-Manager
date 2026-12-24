/**
 * Application shell layout with responsive sidebar, top bar, and page content area.
 */
import { Outlet, matchPath, useLocation } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'
import { useState, useEffect } from 'react'
import { Menu } from 'lucide-react'
import { PageErrorBoundary } from '@/components/ui/PageErrorBoundary'
import { CommandPalette } from '@/components/CommandPalette'
import { useViewTransition } from '@/hooks/useViewTransition'

/** @type {Record<string, string>} Maps route paths to page header titles. */
const pageTitles = {
  '/': 'Dashboard',
  '/analytics': 'Analytics',
  '/flights': 'Flights',
  '/flights/review': 'Flight Review Queue',
  '/pilots': 'Pilots',
  '/fleet': 'Fleet Management',
  '/certifications': 'Certifications',
  '/maintenance': 'Maintenance',
  '/media': 'Media',
  '/reports': 'Reports',
  '/alerts': 'Alerts',
  '/settings': 'Settings',
  '/airspace': 'Nearby Aircraft',
  '/audit-log': 'Audit Log',
  '/manual': 'User Manual',
  '/weather': 'Weather',
  '/calendar': 'Calendar',
  '/flight-plans': 'Flight Plans',
  '/checklists': 'Checklists',
  '/missions': 'Mission Log',
  '/training': 'Training Log',
  '/fleet-health': 'Fleet Health',
  '/checkouts': 'Checkouts',
  '/compliance': 'Compliance',
  '/operating-authority': 'Operating Authority',
  '/incidents': 'Activity Reports',
  '/documents': 'Documents',
}

/** @type {Array<[string, string]>} Detail-page route patterns and their header titles. */
const detailTitles = [
  ['/flights/:id', 'Flight Details'],
  ['/pilots/:id', 'Pilot Details'],
  ['/fleet/vehicles/:id', 'Vehicle Details'],
  ['/fleet/batteries/:id', 'Battery Details'],
  ['/fleet/controllers/:id', 'Controller Details'],
  ['/fleet/sensors/:id', 'Sensor Details'],
  ['/fleet/attachments/:id', 'Attachment Details'],
  ['/fleet/docks/:id', 'Dock Details'],
  ['/fleet/other/:id', 'Equipment Details'],
]

/**
 * Header title for a path: exact matches first, then detail-page patterns.
 * @param {string} pathname
 * @returns {string}
 */
// eslint-disable-next-line react-refresh/only-export-components -- pure helper, tested directly
export function pageTitle(pathname) {
  if (pageTitles[pathname]) return pageTitles[pathname]
  const detail = detailTitles.find(([pattern]) => matchPath(pattern, pathname))
  return detail ? detail[1] : 'Drone Unit Manager'
}

/**
 * Main layout component that wraps all authenticated pages.
 * Includes a collapsible sidebar, mobile hamburger menu, top bar with page title,
 * and an error boundary around the routed page content.
 * @returns {JSX.Element}
 */
export function Layout() {
  const location = useLocation()
  const title = pageTitle(location.pathname)
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => localStorage.getItem('sidebar-collapsed') === 'true')
  const [mobileOpen, setMobileOpen] = useState(false)
  useViewTransition()

  useEffect(() => {
    const handler = (e) => setSidebarCollapsed(e.detail.collapsed)
    globalThis.addEventListener('sidebar-toggle', handler)
    return () => globalThis.removeEventListener('sidebar-toggle', handler)
  }, [])

  // Close mobile sidebar on route change
  useEffect(() => {
    setMobileOpen(false)
  }, [location.pathname])

  return (
    <div className="min-h-screen bg-background">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:px-4 focus:py-2 focus:rounded-lg focus:bg-card focus:text-foreground focus:border focus:border-border">
        Skip to main content
      </a>
      <CommandPalette />
      {/* Mobile top bar */}
      <div className="lg:hidden fixed top-0 left-0 right-0 h-14 bg-card border-b border-border flex items-center px-4 z-40">
        <button onClick={() => setMobileOpen(!mobileOpen)} aria-label="Open menu" aria-expanded={mobileOpen} className="p-1 min-h-6 min-w-6">
          <Menu className="w-5 h-5 text-foreground" aria-hidden="true" />
        </button>
        {/* The page's h1 at phone width; the top bar's takes over from lg up
            (only one is ever displayed, so only one is in the accessibility tree). */}
        <h1 className="ml-3 font-semibold text-foreground truncate">{title}</h1>
      </div>

      {/* Mobile overlay backdrop */}
      {mobileOpen && (
        <button className="lg:hidden fixed inset-0 bg-black/50 z-40 cursor-default" onClick={() => setMobileOpen(false)} aria-label="Close menu" />
      )}

      <Sidebar mobileOpen={mobileOpen} onMobileClose={() => setMobileOpen(false)} />
      <div className={`transition-all duration-300 ${sidebarCollapsed ? 'lg:pl-16' : 'lg:pl-60'}`}>
        <div className="hidden lg:block sticky top-0 z-40">
          <TopBar title={title} />
        </div>
        <main id="main-content" tabIndex={-1} className="p-4 md:p-6 pt-18 lg:pt-6 focus:outline-none">
          <PageErrorBoundary key={location.pathname}>
            <div className="page-enter">
              <Outlet />
            </div>
          </PageErrorBoundary>
        </main>
      </div>
    </div>
  )
}
