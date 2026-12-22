import { describe, it, expect } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import EmailReadinessCard from './EmailReadinessCard'

const READY = { id: 2, username: 'jpilot', is_active: true, email: 'jamie@example.test', email_confirmed_at: '2026-03-01T00:00:00Z' }
const NO_EMAIL = { id: 3, username: 'tviewer', is_active: true, email: '' }

function mockStatus() {
  server.use(http.get('/api/auth/sign-in-status', () => HttpResponse.json({ smtp_configured: true })))
}

describe('EmailReadinessCard', () => {
  it('clears the error once a later check succeeds', async () => {
    let calls = 0
    mockStatus()
    server.use(http.get('/api/auth/users', () => {
      calls += 1
      return calls === 1 ? HttpResponse.json({ detail: 'Down' }, { status: 500 }) : HttpResponse.json([READY])
    }))
    const { rerender } = renderWithProviders(<EmailReadinessCard refreshKey={0} />, { role: 'admin' })
    expect(await screen.findByText(/Could not check user email addresses/)).toBeInTheDocument()

    rerender(<MemoryRouter><EmailReadinessCard refreshKey={1} /></MemoryRouter>)

    expect(await screen.findByText('Every active user has an email address.')).toBeInTheDocument()
    expect(screen.queryByText(/Could not check user email addresses/)).not.toBeInTheDocument()
  })

  it('ignores a late answer from a check a newer one replaced', async () => {
    let release
    const firstAnswered = new Promise(resolve => { release = resolve })
    let calls = 0
    mockStatus()
    server.use(http.get('/api/auth/users', async () => {
      calls += 1
      if (calls === 1) {
        await firstAnswered
        return HttpResponse.json([READY, NO_EMAIL])
      }
      return HttpResponse.json([READY])
    }))
    const { rerender } = renderWithProviders(<EmailReadinessCard refreshKey={0} />, { role: 'admin' })
    await waitFor(() => expect(calls).toBe(1))
    rerender(<MemoryRouter><EmailReadinessCard refreshKey={1} /></MemoryRouter>)
    expect(await screen.findByText('Every active user has an email address.')).toBeInTheDocument()

    release()
    await new Promise(resolve => setTimeout(resolve, 50))

    expect(screen.getByText('Every active user has an email address.')).toBeInTheDocument()
    expect(screen.queryByText(/no email address/)).not.toBeInTheDocument()
  })
})
