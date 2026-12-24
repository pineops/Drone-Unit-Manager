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
    // The status line stays in the page, empty, so later text is announced.
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('renders the sign-in form without crashing', () => {
    renderWithProviders(<LoginPage />, { route: '/login' })
    expect(screen.getByRole('heading', { name: 'Sign in to your account' })).toBeInTheDocument()
    expect(screen.getByText('Drone Unit Manager')).toBeInTheDocument()
    expect(screen.getByLabelText('Username or email')).toBeInTheDocument()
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
    await user.type(screen.getByLabelText('Username or email'), 'admin')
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
    await user.type(screen.getByLabelText('Username or email'), 'admin')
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
    await user.type(screen.getByLabelText('Username or email'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'wrongpass')
    await user.click(screen.getByRole('button', { name: 'Sign In' }))

    // The real backend detail surfaces inline (not "Session expired"), and the
    // form is still shown (no redirect).
    expect(await screen.findByText('Invalid username or password')).toBeInTheDocument()
    expect(localStorage.getItem('signedIn')).toBeNull()
    expect(screen.getByRole('button', { name: 'Sign In' })).toBeInTheDocument()
  })

  it('states the dormant rule and links to the password reset', async () => {
    renderWithProviders(<LoginPage />, { route: '/login' })
    expect(await screen.findByText('Accounts not signed in within the past 3 months require a password reset.'))
      .toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Forgot your password?' })).toHaveAttribute('href', '/forgot-password')
  })

  describe('emailed code', () => {
    let codeBody = null

    async function reachCodeStep() {
      server.use(
        http.post('/api/auth/login', () => HttpResponse.json({ status: 'code_sent', user: null })),
        http.post('/api/auth/login/code', async ({ request }) => {
          codeBody = await request.json()
          if (codeBody.code === '000000') {
            return HttpResponse.json({ detail: 'That code is not right. Check the newest email and try again.' },
              { status: 400 })
          }
          return HttpResponse.json({ status: 'signed_in', user: { id: 1, username: 'admin', role: 'admin' } })
        }),
      )
      const view = renderWithProviders(<LoginPage />, { route: '/login' })
      await view.user.type(screen.getByLabelText('Username or email'), 'admin')
      await view.user.type(screen.getByLabelText('Password'), 'hunter2pass')
      await view.user.click(screen.getByRole('button', { name: 'Sign In' }))
      await screen.findByLabelText('Sign-in code')
      return view
    }

    it('moves focus to the code field, announces where the code went, and is not signed in yet', async () => {
      await reachCodeStep()
      const field = screen.getByLabelText('Sign-in code')
      await waitFor(() => expect(field).toHaveFocus())
      expect(field).toHaveAttribute('autocomplete', 'one-time-code')
      expect(field).toHaveAttribute('inputmode', 'numeric')
      expect(screen.getByRole('status')).toHaveTextContent('We emailed a 6-digit code')
      expect(field.getAttribute('aria-describedby').split(' ')).toContain(screen.getByRole('status').id)
      expect(localStorage.getItem('signedIn')).toBeNull()
    })

    it('accepts a pasted code and signs in, trusting the device when ticked', async () => {
      const { user } = await reachCodeStep()
      await user.click(screen.getByLabelText('Sign-in code'))
      await user.paste('123 456')
      await user.click(screen.getByLabelText(/Trust this device for 30 days/))
      await user.click(screen.getByRole('button', { name: 'Verify Code' }))
      await waitFor(() => expect(localStorage.getItem('signedIn')).toBeTruthy())
      expect(codeBody).toEqual({ code: '123 456', trust_device: true })
    })

    it('says in words when the code is wrong and keeps the step', async () => {
      const { user } = await reachCodeStep()
      await user.type(screen.getByLabelText('Sign-in code'), '000000')
      await user.click(screen.getByRole('button', { name: 'Verify Code' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('That code is not right.')
      expect(screen.getByLabelText('Sign-in code')).toHaveAttribute('aria-invalid', 'true')
      expect(localStorage.getItem('signedIn')).toBeNull()
    })

    it('sends a new code on request', async () => {
      let resent = false
      server.use(http.post('/api/auth/login/resend', () => {
        resent = true
        return HttpResponse.json({ status: 'code_sent', user: null })
      }))
      const { user } = await reachCodeStep()
      await user.click(screen.getByRole('button', { name: 'Send a new code' }))
      await waitFor(() => expect(resent).toBe(true))
      await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Only the newest code works.'))
    })

    it('goes back to the password step and focuses the username', async () => {
      const { user } = await reachCodeStep()
      await user.click(screen.getByRole('button', { name: 'Start over' }))
      await waitFor(() => expect(screen.getByLabelText('Username or email')).toHaveFocus())
    })
  })
})
