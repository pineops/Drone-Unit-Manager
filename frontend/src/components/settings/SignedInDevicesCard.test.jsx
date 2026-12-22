import { describe, it, expect } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import SignedInDevicesCard from './SignedInDevicesCard'

// Endpoints: GET /api/auth/sessions, DELETE /api/auth/sessions/:id,
// POST /api/auth/sessions/end-others, POST /api/auth/logout.

const HERE = { id: 1, label: 'Chrome on Windows', created_at: '2026-12-01T15:00:00Z', last_seen_at: '2026-12-01T16:00:00Z', current: true }
const PHONE = { id: 2, label: 'Safari on iPhone', created_at: '2026-11-30T15:00:00Z', last_seen_at: '2026-11-30T16:00:00Z', current: false }
const TABLET = { id: 3, label: 'Firefox on Android', created_at: '2026-11-29T15:00:00Z', last_seen_at: '2026-11-29T16:00:00Z', current: false }

function mockSessions(initial) {
  let rows = initial
  const calls = { deleted: [], endOthers: 0, logout: 0 }
  server.use(
    http.get('/api/auth/sessions', () => HttpResponse.json(rows)),
    http.delete('/api/auth/sessions/:id', ({ params }) => {
      calls.deleted.push(Number(params.id))
      rows = rows.filter(r => r.id !== Number(params.id))
      return HttpResponse.json({ ok: true })
    }),
    http.post('/api/auth/sessions/end-others', () => {
      calls.endOthers += 1
      const ended = rows.filter(r => !r.current).length
      rows = rows.filter(r => r.current)
      return HttpResponse.json({ ok: true, sessions_ended: ended })
    }),
    http.post('/api/auth/logout', () => { calls.logout += 1; return HttpResponse.json({ ok: true }) }),
  )
  return calls
}

const card = async () => (await screen.findByRole('heading', { name: 'Signed-in Devices' })).closest('section')

describe('SignedInDevicesCard', () => {
  it('lists this device first, marked, with when each signed in', async () => {
    mockSessions([HERE, PHONE])
    renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    const items = await within(section).findAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(within(items[0]).getByText('Chrome on Windows')).toBeInTheDocument()
    expect(within(items[0]).getByText('This device')).toBeInTheDocument()
    expect(within(items[1]).getByText('Safari on iPhone')).toBeInTheDocument()
    expect(within(items[1]).queryByText('This device')).toBeNull()
    expect(within(items[1]).getByText(/^Signed in .+\. Last used .+\.$/)).toBeInTheDocument()
  })

  it('signs out of one other device, says so and moves focus to the heading', async () => {
    const calls = mockSessions([HERE, PHONE, TABLET])
    const { user } = renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    await user.click(await within(section).findByRole('button', { name: /^Sign out of Safari on iPhone/ }))

    await waitFor(() => expect(calls.deleted).toEqual([2]))
    expect(await within(section).findByText('Signed out of Safari on iPhone.')).toBeInTheDocument()
    await waitFor(() => expect(within(section).queryByText('Safari on iPhone')).toBeNull())
    expect(screen.getByRole('heading', { name: 'Signed-in Devices' })).toHaveFocus()
  })

  it('signs out of every other device after a confirmation', async () => {
    const calls = mockSessions([HERE, PHONE, TABLET])
    const { user } = renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    await user.click(await within(section).findByRole('button', { name: 'Sign out other devices' }))
    const confirm = await screen.findByRole('dialog', { name: 'Sign out other devices' })
    expect(within(confirm).getByText('This signs you out of 2 other devices. This device stays signed in.')).toBeInTheDocument()
    expect(calls.endOthers).toBe(0)
    await user.click(within(confirm).getByRole('button', { name: 'Sign out other devices' }))

    await waitFor(() => expect(calls.endOthers).toBe(1))
    expect(await within(section).findByText('Signed out 2 other devices.')).toBeInTheDocument()
    await waitFor(() => expect(within(section).getAllByRole('listitem')).toHaveLength(1))
  })

  it('cancelling the confirmation signs nothing out', async () => {
    const calls = mockSessions([HERE, PHONE])
    const { user } = renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    await user.click(await within(section).findByRole('button', { name: 'Sign out other devices' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(calls.endOthers).toBe(0)
  })

  it('disables sign out other devices when there are none, and says why', async () => {
    mockSessions([HERE])
    renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    const button = await within(section).findByRole('button', { name: 'Sign out other devices' })
    expect(button).toBeDisabled()
    expect(button).toHaveAccessibleDescription('No other devices are signed in.')
  })

  it('signing out of this device signs this browser out', async () => {
    const calls = mockSessions([HERE, PHONE])
    const { user } = renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    await user.click(await within(section).findByRole('button', { name: 'Sign out of this device' }))

    await waitFor(() => expect(localStorage.getItem('signedIn')).toBeNull())
    expect(calls.logout).toBe(1)
    expect(calls.deleted).toEqual([])
  })

  it('stays signed in and says so when the server cannot end this session', async () => {
    mockSessions([HERE, PHONE])
    server.use(http.post('/api/auth/logout', () => HttpResponse.json({ detail: 'Server error' }, { status: 500 })))
    const { user } = renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    const section = await card()
    await user.click(await within(section).findByRole('button', { name: 'Sign out of this device' }))

    expect(await within(section).findByRole('alert')).toHaveTextContent(
      'Could not sign out of this device: Server error. You are still signed in; try again.')
    expect(localStorage.getItem('signedIn')).toBe('test-session')
    // The button is back, to try again.
    expect(within(section).getByRole('button', { name: 'Sign out of this device' })).toBeEnabled()
  })

  it('says in words when the list cannot be loaded', async () => {
    server.use(http.get('/api/auth/sessions', () => HttpResponse.json({ detail: 'Server error' }, { status: 500 })))
    renderWithProviders(<SignedInDevicesCard />, { role: 'pilot' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load signed-in devices: Server error')
  })
})
