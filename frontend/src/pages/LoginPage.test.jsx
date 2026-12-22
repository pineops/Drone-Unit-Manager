import { describe, it, expect, afterEach, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import LoginPage from './LoginPage'
import { IDLE_NOTICE_KEY } from '@/contexts/AuthContext'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('LoginPage', () => {
  it('explains an idle sign-out once, then drops the notice', () => {
    sessionStorage.setItem(IDLE_NOTICE_KEY, '1')
    const first = renderWithProviders(<LoginPage />, { route: '/login' })
    expect(screen.getByRole('status')).toHaveTextContent('signed out after 30 minutes of inactivity')
    first.unmount()

    renderWithProviders(<LoginPage />, { route: '/login' })
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('renders the sign-in form without crashing', () => {
    renderWithProviders(<LoginPage />, { route: '/login' })
    expect(screen.getByRole('heading', { name: 'Drone Unit Manager' })).toBeInTheDocument()
    expect(screen.getByLabelText('Username')).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sign In' })).toBeInTheDocument()
  })

  it('submits credentials and marks this browser signed in on success', async () => {
    let body = null
    server.use(http.post('/api/auth/login', async ({ request }) => {
      body = await request.json()
      // The session itself is the HttpOnly cookie the server sets.
      return HttpResponse.json({
        user: { id: 1, username: 'admin', role: 'admin' },
      })
    }))

    const { user } = renderWithProviders(<LoginPage />, { route: '/login' })
    await user.type(screen.getByLabelText('Username'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'hunter2pass')
    await user.click(screen.getByRole('button', { name: 'Sign In' }))

    await waitFor(() => expect(localStorage.getItem('signedIn')).toBeTruthy())
    expect(localStorage.getItem('token')).toBeNull()
    expect(body).toEqual({ username: 'admin', password: 'hunter2pass' })
  })

  it('says which address to use when opened from another one', async () => {
    server.use(http.post('/api/auth/login', () =>
      HttpResponse.json({ detail: 'This app is set up for https://dum.example.gov; open it there.' }, { status: 400 })))
    const { user } = renderWithProviders(<LoginPage />, { route: '/login' })
    await user.type(screen.getByLabelText('Username'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'hunter2pass')
    await user.click(screen.getByRole('button', { name: 'Sign In' }))
    expect(await screen.findByText('This app is set up for https://dum.example.gov; open it there.')).toBeInTheDocument()
    expect(localStorage.getItem('signedIn')).toBeNull()
  })

  it('shows an inline error on bad credentials and does not mark the browser signed in', async () => {
    server.use(http.post('/api/auth/login', () =>
      HttpResponse.json({ detail: 'Invalid username or password' }, { status: 401 })))

    // A login 401 is exempt from the global handleUnauthorized redirect; stub a
    // writable location so the assertion can confirm we did NOT navigate away.
    vi.stubGlobal('location', { href: 'http://localhost/login', origin: 'http://localhost' })

    const { user } = renderWithProviders(<LoginPage />, { route: '/login' })
    await user.type(screen.getByLabelText('Username'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'wrongpass')
    await user.click(screen.getByRole('button', { name: 'Sign In' }))

    // The real backend detail surfaces inline (not "Session expired"), and the
    // form is still shown (no redirect).
    expect(await screen.findByText('Invalid username or password')).toBeInTheDocument()
    expect(localStorage.getItem('signedIn')).toBeNull()
    expect(screen.getByRole('button', { name: 'Sign In' })).toBeInTheDocument()
  })
})
