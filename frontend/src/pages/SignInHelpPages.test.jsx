import { describe, it, expect, afterEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import ForgotPasswordPage from './ForgotPasswordPage'
import ResetPasswordPage from './ResetPasswordPage'
import ConfirmEmailPage from './ConfirmEmailPage'
import SignInLinkPage from './SignInLinkPage'

const SAME_ANSWER = "If an account matches, a reset link is on its way to that account's email address."

function openLink(path, token = 'tok-123') {
  window.history.replaceState(null, '', `${path}#token=${token}`)
}

afterEach(() => {
  window.history.replaceState(null, '', '/')
})

describe('ForgotPasswordPage', () => {
  it('sends the identifier and shows the same answer whatever it was', async () => {
    let body = null
    server.use(http.post('/api/auth/forgot-password', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ ok: true, message: SAME_ANSWER })
    }))
    const { user } = renderWithProviders(<ForgotPasswordPage />, { route: '/forgot-password' })
    await user.type(screen.getByLabelText('Username or email address'), 'pat@example.test')
    await user.click(screen.getByRole('button', { name: 'Send Reset Link' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(SAME_ANSWER))
    await waitFor(() => expect(screen.getByRole('status')).toHaveFocus())
    expect(body).toEqual({ identifier: 'pat@example.test' })
  })
})

describe('ResetPasswordPage', () => {
  it('drops the token from the address bar and sets the password with it', async () => {
    openLink('/reset-password')
    let body = null
    server.use(http.post('/api/auth/reset-password', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ ok: true, message: 'Your password is changed. Sign in with it now.' })
    }))
    const { user } = renderWithProviders(<ResetPasswordPage />, { route: '/reset-password' })
    expect(window.location.hash).toBe('')
    await user.type(screen.getByLabelText('New password'), 'FreshPassw0rd!!')
    await user.type(screen.getByLabelText('New password again'), 'FreshPassw0rd!!')
    await user.click(screen.getByRole('button', { name: 'Set Password' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Your password is changed.'))
    expect(body).toEqual({ token: 'tok-123', new_password: 'FreshPassw0rd!!' })
  })

  it('says in words when the two passwords differ, without sending', async () => {
    openLink('/reset-password')
    const { user } = renderWithProviders(<ResetPasswordPage />, { route: '/reset-password' })
    await user.type(screen.getByLabelText('New password'), 'FreshPassw0rd!!')
    await user.type(screen.getByLabelText('New password again'), 'FreshPassw0rd!?')
    await user.click(screen.getByRole('button', { name: 'Set Password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The two passwords do not match.')
  })

  it('shows the server refusal for a used link', async () => {
    openLink('/reset-password')
    server.use(http.post('/api/auth/reset-password', () => HttpResponse.json(
      { detail: 'This link has expired or was already used. Ask for a new one.' }, { status: 400 })))
    const { user } = renderWithProviders(<ResetPasswordPage />, { route: '/reset-password' })
    await user.type(screen.getByLabelText('New password'), 'FreshPassw0rd!!')
    await user.type(screen.getByLabelText('New password again'), 'FreshPassw0rd!!')
    await user.click(screen.getByRole('button', { name: 'Set Password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('expired or was already used')
  })

  it('explains a link with no token', () => {
    renderWithProviders(<ResetPasswordPage />, { route: '/reset-password' })
    expect(screen.getByRole('alert')).toHaveTextContent('This link is not complete.')
  })
})

describe('ConfirmEmailPage', () => {
  it('confirms only when the button is pressed', async () => {
    openLink('/confirm-email')
    let calls = 0
    server.use(http.post('/api/auth/email-change/confirm', () => {
      calls += 1
      return HttpResponse.json({ ok: true, message: 'Your email address is confirmed.' })
    }))
    const { user } = renderWithProviders(<ConfirmEmailPage />, { route: '/confirm-email' })
    expect(calls).toBe(0)
    await user.click(screen.getByRole('button', { name: 'Confirm This Address' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Your email address is confirmed.'))
    expect(calls).toBe(1)
    expect(screen.getByRole('status')).not.toHaveTextContent('signed out')
  })

  it('says when opening the link signed other devices out', async () => {
    openLink('/confirm-email')
    server.use(http.post('/api/auth/email-change/confirm', () =>
      HttpResponse.json({ ok: true, message: 'Your email address is confirmed.', sessions_ended: 2 })))
    const { user } = renderWithProviders(<ConfirmEmailPage />, { route: '/confirm-email' })
    await user.click(screen.getByRole('button', { name: 'Confirm This Address' }))
    await waitFor(() => expect(screen.getByRole('status'))
      .toHaveTextContent('Your email address is confirmed. 2 other devices were signed out.'))
    await waitFor(() => expect(screen.getByRole('status')).toHaveFocus())
  })
})

describe('SignInLinkPage', () => {
  it('signs in with the link token and marks the browser signed in', async () => {
    openLink('/sign-in-link')
    let body = null
    server.use(http.post('/api/auth/sign-in-link', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ status: 'signed_in', user: { id: 1, username: 'admin', role: 'admin' } })
    }))
    const { user } = renderWithProviders(<SignInLinkPage />, { route: '/sign-in-link' })
    await user.click(screen.getByRole('button', { name: 'Sign In' }))
    await waitFor(() => expect(localStorage.getItem('signedIn')).toBeTruthy())
    expect(body).toEqual({ token: 'tok-123' })
  })
})
