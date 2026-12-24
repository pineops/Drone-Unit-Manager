import { describe, it, expect } from 'vitest'
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import ApiTokensSection from './ApiTokensSection'

// Mount endpoints: GET /api/api-tokens and GET /api/api-tokens/options. Create: POST /api/api-tokens.
const TOKENS = [
  { id: 1, name: 'Home Assistant', token_prefix: 'dum_abc12345', permissions: { 'fleet.view': 'yes' }, sensitive: {}, created_at: '2026-07-16T00:00:00', last_used_at: null, revoked_at: null },
  { id: 2, name: 'Old integration', token_prefix: 'dum_zzz99999', permissions: { 'flights.view': 'yes' }, sensitive: { backup: 'view' }, created_at: '2026-06-01T00:00:00', last_used_at: '2026-06-30T12:00:00', revoked_at: '2026-07-01T00:00:00' },
]

const key = (k, action, options, extra = {}) => ({ key: k, action, options, max: options.at(-1), requires: null, read: false, ...extra })
const BOOL = ['no', 'yes']
const LEVEL = ['none', 'own', 'all']
const OPTIONS = {
  features: [
    { feature: 'Fleet equipment', keys: [
      key('fleet.view', 'View', BOOL, { read: true }),
      key('fleet.manage', 'Manage, including components', BOOL, { requires: 'fleet.view' }),
    ] },
    { feature: 'Flights', keys: [
      key('flights.view', 'View', BOOL, { read: true }),
      key('flights.edit', 'Edit', LEVEL, { requires: 'flights.view' }),
    ] },
    { feature: 'Audit log', keys: [key('audit.view', 'View', BOOL, { read: true })] },
  ],
  sensitive: [
    { area: 'users', description: 'Users and role permissions.', levels: ['none', 'view', 'manage'] },
    { area: 'backup', description: 'Backups.', levels: ['none', 'view', 'manage'] },
  ],
}

function mockMount(rows = TOKENS) {
  server.use(
    http.get('/api/api-tokens', () => HttpResponse.json(rows)),
    http.get('/api/api-tokens/options', () => HttpResponse.json(OPTIONS)),
  )
}

function captureCreate() {
  const sent = {}
  server.use(http.post('/api/api-tokens', async ({ request }) => {
    Object.assign(sent, await request.json())
    return HttpResponse.json({ token: 'dum_brand-new-secret', id: 9, name: sent.name, token_prefix: 'dum_brand-ne',
      permissions: sent.permissions, sensitive: sent.sensitive })
  }))
  return sent
}

async function openCreate(user) {
  await screen.findByText('No API tokens yet')
  await user.click(screen.getByRole('button', { name: /Create Token/ }))
  return screen.findByRole('dialog')
}

describe('ApiTokensSection', () => {
  it('lists tokens with prefix, permissions, sensitive areas and status', async () => {
    mockMount()
    renderWithProviders(<ApiTokensSection />, { role: 'admin' })

    expect(await screen.findByText('Home Assistant')).toBeInTheDocument()
    expect(screen.getByText('dum_abc12345...')).toBeInTheDocument()
    expect(await screen.findByText('Fleet equipment')).toBeInTheDocument()
    expect(screen.getByText('Backups (View)')).toBeInTheDocument()
    expect(screen.getByText('revoked')).toBeInTheDocument()
    // Revoked tokens have no revoke action
    expect(screen.getAllByRole('button', { name: 'Revoke' })).toHaveLength(1)
  })

  it('creates a token with the chosen permissions and shows it once', async () => {
    mockMount([])
    const sent = captureCreate()
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    await user.type(within(dialog).getByLabelText('Name'), 'Home Assistant')
    await user.selectOptions(within(dialog).getByLabelText('Manage, including components'), 'yes')
    await user.click(within(dialog).getByRole('button', { name: 'Create Token' }))

    expect(await screen.findByDisplayValue('dum_brand-new-secret')).toBeInTheDocument()
    // Choosing a change permission turns its view key on as well.
    expect(sent).toMatchObject({ name: 'Home Assistant', permissions: { 'fleet.view': 'yes', 'fleet.manage': 'yes' },
      sensitive: {}, expires_in_days: null })
  })

  it('turns off what needs a view key when the view key goes off', async () => {
    mockMount([])
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    await user.selectOptions(within(dialog).getByLabelText('Edit'), 'all')
    const flights = within(dialog).getByRole('group', { name: 'Flights' })
    await user.selectOptions(within(flights).getByLabelText('View'), 'no')

    expect(within(dialog).getByLabelText('Edit')).toHaveValue('none')
  })

  it('reads everything except the audit log, which is asked for on its own', async () => {
    mockMount([])
    const sent = captureCreate()
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    await user.type(within(dialog).getByLabelText('Name'), 'Reader')
    await user.click(within(dialog).getByRole('button', { name: 'Read everything' }))
    await user.click(within(dialog).getByRole('button', { name: 'Create Token' }))

    await screen.findByDisplayValue('dum_brand-new-secret')
    expect(sent.permissions).toEqual({ 'fleet.view': 'yes', 'flights.view': 'yes' })
  })

  it('keeps sensitive areas off until chosen', async () => {
    mockMount([])
    const sent = captureCreate()
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    expect(within(dialog).getByLabelText('Users')).toHaveValue('none')
    await user.type(within(dialog).getByLabelText('Name'), 'Roster')
    await user.selectOptions(within(dialog).getByLabelText('Users'), 'view')
    await user.click(within(dialog).getByRole('button', { name: 'Create Token' }))

    await screen.findByDisplayValue('dum_brand-new-secret')
    expect(sent.sensitive).toEqual({ users: 'view' })
    expect(sent.permissions).toEqual({})
  })

  it('offers no value above the admin\'s own', async () => {
    server.use(
      http.get('/api/api-tokens', () => HttpResponse.json([])),
      http.get('/api/api-tokens/options', () => HttpResponse.json({
        ...OPTIONS,
        features: [{ feature: 'Flights', keys: [key('flights.view', 'View', BOOL, { read: true }),
          key('flights.edit', 'Edit', LEVEL, { requires: 'flights.view', max: 'own' })] }],
      })),
    )
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    const choices = within(within(dialog).getByLabelText('Edit')).getAllByRole('option').map(o => o.value)
    expect(choices).toEqual(['none', 'own'])
  })

  it('refuses to create a key with no permissions', async () => {
    mockMount([])
    let posted = false
    server.use(http.post('/api/api-tokens', () => { posted = true; return HttpResponse.json({}) }))
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    await user.type(within(dialog).getByLabelText('Name'), 'Empty')
    await user.click(within(dialog).getByRole('button', { name: 'Create Token' }))

    expect(await screen.findByText('Give the key at least one permission')).toBeInTheDocument()
    expect(posted).toBe(false)
  })

  it('sends the chosen expiry when creating a token', async () => {
    mockMount([])
    const sent = captureCreate()
    const { user } = renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    const dialog = await openCreate(user)

    await user.type(within(dialog).getByLabelText('Name'), 'Temp')
    await user.click(within(dialog).getByRole('button', { name: 'Read everything' }))
    await user.selectOptions(within(dialog).getByLabelText('Expires'), '90')
    await user.click(within(dialog).getByRole('button', { name: 'Create Token' }))
    await screen.findByDisplayValue('dum_brand-new-secret')
    expect(sent.expires_in_days).toBe(90)
  })

  it('shows a lapsed token as expired and offers no status of active', async () => {
    mockMount([{ ...TOKENS[0], expires_at: '2020-01-01T00:00:00' }])
    renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    expect(await screen.findByText('expired')).toBeInTheDocument()
    expect(screen.queryByText('active')).toBeNull()
  })

  // F-14: the help text said tokens never expire while the form offers an expiry.
  it('describes the optional expiry in the help text', async () => {
    mockMount([])
    renderWithProviders(<ApiTokensSection />, { role: 'admin' })
    expect(await screen.findByText(/last until revoked unless you set an expiry/)).toBeInTheDocument()
    expect(screen.queryByText(/never expire until revoked/)).toBeNull()
  })
})
