import { describe, it, expect, beforeEach } from 'vitest'
import { screen } from '@testing-library/react'
import { Routes, Route } from 'react-router-dom'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import { Layout, pageTitle } from './Layout'

// Layout renders Sidebar (which fetches on mount) + TopBar + the routed
// Outlet. Mock every endpoint the chrome touches on mount.
beforeEach(() => {
  server.use(
    http.get('/api/settings', () => HttpResponse.json([])),
    http.get('/api/flights/count', () => HttpResponse.json({ count: 0 })),
    http.get('/api/flight-plans/pending/count', () => HttpResponse.json({ count: 0 })),
  )
})

describe('Layout', () => {
  it('renders the sidebar nav chrome and the routed child content', async () => {
    renderWithProviders(
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<div>Child page content</div>} />
        </Route>
      </Routes>,
      { role: 'admin' },
    )

    // Nav chrome: the sidebar exposes navigation links.
    expect(await screen.findByRole('link', { name: /Dashboard/ })).toBeInTheDocument()
    // Routed child rendered through the Outlet.
    expect(screen.getByText('Child page content')).toBeInTheDocument()
  })

  it('shows the page title from the route in the top bar', async () => {
    renderWithProviders(
      <Routes>
        <Route element={<Layout />}>
          <Route path="/pilots" element={<div>Pilots child</div>} />
        </Route>
      </Routes>,
      { route: '/pilots', role: 'admin' },
    )

    // jsdom applies no CSS, so the phone-width and desktop h1 both count here.
    expect((await screen.findAllByRole('heading', { name: 'Pilots', level: 1 })).length).toBeGreaterThan(0)
    expect(screen.getByText('Pilots child')).toBeInTheDocument()
  })

  // E-18: at tablet width (768 px) a docked 240 px sidebar left the pages too
  // little room and they scrolled sideways. The sidebar docks from the lg
  // breakpoint (1024 px); below it the menu button opens it as an overlay.
  it('docks the sidebar only from the lg breakpoint', async () => {
    renderWithProviders(
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<div>Child page content</div>} />
        </Route>
      </Routes>,
      { role: 'admin' },
    )
    await screen.findByText('Child page content')

    const menuBar = screen.getByRole('button', { name: 'Open menu' }).parentElement
    expect(menuBar).toHaveClass('lg:hidden')
    expect(menuBar).not.toHaveClass('md:hidden')
    const aside = document.querySelector('aside')
    expect(aside).toHaveClass('max-lg:-translate-x-full', 'lg:w-60')
    expect(aside.className).not.toMatch(/(^|\s)(max-)?md:/)
    const content = screen.getByText('Child page content').closest('main').parentElement
    expect(content).toHaveClass('lg:pl-60')
    expect(content).not.toHaveClass('md:pl-60')
    expect(screen.getByRole('button', { name: 'Toggle sidebar' })).toHaveClass('lg:flex')
  })

  it('keeps the desktop header fixed above content and below modals, phone bar unchanged', async () => {
    renderWithProviders(
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<div>Child page content</div>} />
        </Route>
      </Routes>,
      { role: 'admin' },
    )
    await screen.findByText('Child page content')

    const wrapper = screen.getByRole('banner').parentElement
    expect(wrapper).toHaveClass('hidden', 'lg:block', 'sticky', 'top-0', 'z-40')
    expect(screen.getByRole('banner')).toHaveClass('bg-sidebar', 'border-b')
    const menuBar = screen.getByRole('button', { name: 'Open menu' }).parentElement
    expect(menuBar).toHaveClass('lg:hidden', 'fixed', 'top-0', 'z-40')
  })
})

describe('pageTitle', () => {
  it.each([
    ['/compliance', 'Compliance'],
    ['/flights', 'Flights'],
    ['/fleet', 'Fleet Management'],
    ['/flights/123', 'Flight Details'],
    ['/pilots/4', 'Pilot Details'],
    ['/fleet/vehicles/2', 'Vehicle Details'],
    ['/fleet/other/9', 'Equipment Details'],
    ['/nowhere', 'Drone Unit Manager'],
  ])('names %s as %s', (path, title) => {
    expect(pageTitle(path)).toBe(title)
  })
})
