import { describe, it, expect, vi, afterEach } from 'vitest'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { withPermissions } from '@/test/permissions'
import { renderWithProviders } from '@/test/render'
import { Route, Routes, useSearchParams } from 'react-router-dom'
import { SIDEBAR_META } from '@/lib/sidebarNav'
import SettingsPage from './SettingsPage'

function RequirementsTabProbe() {
  const [params] = useSearchParams()
  return <p>Compliance tab {params.get('tab')}</p>
}

// Mount endpoints (useEffect):
//   GET /settings           (array of {key, value}; .catch(console.error))
//   admin-only:
//   GET /auth/users         (array)
//   GET /pilots             (array)
//   GET /backup/status      ({ enabled, retention, hour, count, last_backup_at, public_key })
// Save: PUT /settings/bulk with [{key, value}, ...] (handleSave gathers refs).
// Secret keys (skydio_api_token / smtp_password) come back redacted as
// "********"; the General-tab fields() never seed a password value into an
// input, and the Integrations tab seeds nothing either, so cleartext never
// renders. Admin-gated: viewer sees only the General tab and no Save button.

const REDACTED = '********'

const SETTINGS = [
  { key: 'org_name', value: 'Metro PD Drone Unit' },
  { key: 'org_default_lat', value: '38.9' },
  { key: 'org_default_lon', value: '-77.0' },
  { key: 'org_location_name', value: 'HQ Rooftop' },
  // Secrets returned redacted by the backend.
  { key: 'skydio_api_token', value: REDACTED },
  { key: 'smtp_password', value: REDACTED },
]

const USERS = [
  { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true },
  { id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true },
]

const PILOTS = [
  { id: 10, full_name: 'Jamie Pilot', badge_number: 'B-10', is_active: true },
]

// A made-up age public key (age1 and 58 bech32 characters).
const PUBLIC_KEY = 'age1' + 'q'.repeat(58)

// The export button, once the backup status has loaded and enabled it.
async function exportButton() {
  const button = await screen.findByRole('button', { name: /Export Backup/i })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

const PURPOSE_ROWS = [
  { id: 1, name: 'Patrol', flight_count: 12 },
  { id: 2, name: 'Search Warrant', flight_count: 3 },
]

function mockMount(overrides = {}) {
  const base = {
    settings: () => HttpResponse.json(SETTINGS),
    users: () => HttpResponse.json(USERS),
    pilots: () => HttpResponse.json(PILOTS),
    backup: () => HttpResponse.json({ enabled: true, retention: 7, hour: 3, count: 4, last_backup_at: null,
      public_key: PUBLIC_KEY }),
    purposes: () => HttpResponse.json(PURPOSE_ROWS),
    ...overrides,
  }
  server.use(
    http.get('/api/settings', base.settings),
    http.get('/api/auth/users', base.users),
    http.get('/api/pilots', base.pilots),
    http.get('/api/backup/status', base.backup),
    // The page loads the purposes table on mount too. Without this every test
    // in this file made an unhandled request, and with onUnhandledRequest set
    // to 'error' that threw asynchronously and re-rendered the page at a
    // moment nothing controlled.
    http.get('/api/flights/purposes/usage', base.purposes),
  )
}

// The General fields are disabled until GET /settings has loaded; wait for
// that before reading or changing one.
const settingsLoaded = () => waitFor(() => expect(screen.getByLabelText('Organization Name')).toBeEnabled())

describe('SettingsPage', () => {
  it('renders without crashing', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('Organization')).toBeInTheDocument()
  })

  it.each(['viewer', 'supervisor', 'admin'])('shows a %s no Currency Rules card', async (role) => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role })
    expect(await screen.findByText('Organization')).toBeInTheDocument()
    expect(screen.queryByText('Currency Rules')).toBeNull()
    expect(screen.queryByRole('button', { name: /New Rule/ })).toBeNull()
  })

  it('keeps a supervisor out of admin-only content', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'supervisor' })
    await screen.findByRole('heading', { name: 'Email Digest' })
    expect(screen.queryByRole('button', { name: 'Users' })).toBeNull()
    expect(screen.queryByText('Automated Backups')).toBeNull()
  })

  it('loads settings into the organization field', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    // An admin-only card proves isAdmin settled.
    expect(await screen.findByText('Automated Backups')).toBeInTheDocument()
    expect(await screen.findByDisplayValue('Metro PD Drone Unit')).toBeInTheDocument()
  })

  it('handles empty payloads without crashing', async () => {
    mockMount({
      settings: () => HttpResponse.json([]),
      users: () => HttpResponse.json([]),
    })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('Organization')).toBeInTheDocument()
  })

  it('renders the page when /settings 500s (error swallowed by .catch)', async () => {
    mockMount({ settings: () => HttpResponse.json({ detail: 'boom' }, { status: 500 }) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    // Page chrome still renders; org field is empty.
    expect(await screen.findByText('Organization')).toBeInTheDocument()
    expect(screen.getByLabelText('Organization Name')).toHaveValue('')
  })

  it('admin-gates the page: viewers see no Save button and no admin sections', async () => {
    mockMount()
    server.use(http.get('/api/auth/me', () => HttpResponse.json(withPermissions({ id: 9, username: 'v', role: 'viewer' }))))
    renderWithProviders(<SettingsPage />, { role: 'viewer' })
    expect(await screen.findByText('Organization')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save Settings/ })).toBeNull()
    // Admin-only sections are absent.
    expect(screen.queryByText('Users')).toBeNull()
  })

  it('does not leak the redacted secret marker as a field value (General tab)', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Organization')
    // The org field shows real cleartext; no input anywhere carries "********".
    const allInputs = screen.getAllByRole('textbox')
    for (const el of allInputs) {
      expect(el).not.toHaveValue(REDACTED)
    }
  })

  it('save flow fires PUT /settings/bulk with a {key,value} array carrying the edited value', async () => {
    let body = null
    mockMount()
    server.use(
      http.put('/api/settings/bulk', async ({ request }) => {
        body = await request.json()
        return HttpResponse.json({ ok: true })
      }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    // Wait for isAdmin to settle so the field is enabled and seeded.
    await screen.findByText('Automated Backups')
    const orgInput = await screen.findByDisplayValue('Metro PD Drone Unit')

    await user.clear(orgInput)
    await user.type(orgInput, 'New Org Name')
    await user.click(screen.getByRole('button', { name: /Save Settings/ }))

    await screen.findByText('Organization')
    expect(Array.isArray(body)).toBe(true)
    const org = body.find(i => i.key === 'org_name')
    expect(org).toEqual({ key: 'org_name', value: 'New Org Name' })
  })

  // Defense-in-depth: GET /settings returns secrets as the redaction marker
  // ("********"). handleSave() sends only the General fields that changed, so
  // the marker must never be echoed back to the server, while real edited
  // non-secret values still ride along.
  it('General-tab save drops redacted secret markers from the bulk payload (never echoes "********")', async () => {
    let body = null
    mockMount()
    server.use(
      http.put('/api/settings/bulk', async ({ request }) => {
        body = await request.json()
        return HttpResponse.json({ ok: true })
      }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    const orgInput = await screen.findByDisplayValue('Metro PD Drone Unit')

    await user.clear(orgInput)
    await user.type(orgInput, 'New Org Name')
    await user.click(screen.getByRole('button', { name: /Save Settings/ }))
    await screen.findByText('Organization')

    // No key carries the redaction marker.
    expect(body.every(i => i.value !== REDACTED)).toBe(true)
    // Redacted secrets are dropped entirely.
    expect(body.find(i => i.key === 'skydio_api_token')).toBeUndefined()
    expect(body.find(i => i.key === 'smtp_password')).toBeUndefined()
    // A real edited non-secret value is still present.
    const org = body.find(i => i.key === 'org_name')
    expect(org).toEqual({ key: 'org_name', value: 'New Org Name' })
  })

  it('keeps the General fields disabled until the settings have loaded', async () => {
    let release
    const loaded = new Promise(r => { release = r })
    mockMount({
      settings: async () => { await loaded; return HttpResponse.json([{ key: 'org_name', value: 'Metro PD Drone Unit' }]) },
    })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    const before = await screen.findByLabelText('Organization Name')
    expect(before).toBeDisabled()

    release()
    // Typing is only possible once the stored value is in place, so nothing
    // typed early is wiped when the loaded value arrives.
    await waitFor(() => expect(screen.getByLabelText('Organization Name')).toBeEnabled())
    expect(screen.getByLabelText('Organization Name')).toHaveValue('Metro PD Drone Unit')
  })

  it('does not send an untouched time zone or idle lock that is showing its default', async () => {
    let bulkBody = null
    mockMount({
      settings: () => HttpResponse.json([{ key: 'org_name', value: 'Metro PD Drone Unit' }]),
    })
    server.use(
      http.put('/api/settings/bulk', async ({ request }) => { bulkBody = await request.json(); return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    const orgInput = await screen.findByDisplayValue('Metro PD Drone Unit')
    await waitFor(() => expect(orgInput).toBeEnabled())
    await user.clear(orgInput)
    await user.type(orgInput, 'Renamed Unit')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))

    await waitFor(() => expect(bulkBody).not.toBeNull())
    expect(bulkBody).toEqual([{ key: 'org_name', value: 'Renamed Unit' }])
  })

  it('saves the selected display timezone in the bulk payload', async () => {
    let bulkBody = null
    mockMount({
      settings: () => HttpResponse.json([{ key: 'display_timezone', value: 'America/Chicago' }]),
    })
    server.use(
      http.put('/api/settings/bulk', async ({ request }) => { bulkBody = await request.json(); return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })

    // Wait for isAdmin to settle so the select is enabled.
    await screen.findByText('Automated Backups')
    await settingsLoaded()
    const select = await screen.findByLabelText('Time Zone')
    await user.selectOptions(select, 'America/Denver')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))

    await waitFor(() => expect(bulkBody).not.toBeNull())
    expect(bulkBody).toEqual(expect.arrayContaining([{ key: 'display_timezone', value: 'America/Denver' }]))
  })
  it('offers the idle lock choices and saves the minutes value', async () => {
    let bulkBody = null
    mockMount({
      settings: () => HttpResponse.json([{ key: 'idle_lock_minutes', value: '120' }]),
    })
    server.use(
      http.put('/api/settings/bulk', async ({ request }) => { bulkBody = await request.json(); return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })

    await screen.findByText('Automated Backups')
    await settingsLoaded()
    const select = await screen.findByLabelText('Idle lock')
    expect(within(select).getAllByRole('option').map(o => o.textContent)).toEqual([
      '30 minutes', '1 hour', '2 hours', '4 hours', '6 hours', '8 hours', '12 hours',
    ])
    await waitFor(() => expect(select).toHaveValue('120'))
    await user.selectOptions(select, '480')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))

    await waitFor(() => expect(bulkBody).not.toBeNull())
    expect(bulkBody).toEqual(expect.arrayContaining([{ key: 'idle_lock_minutes', value: '480' }]))
  })

  it('defaults the idle lock to 30 minutes when none is stored', async () => {
    mockMount({ settings: () => HttpResponse.json([]) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    expect(await screen.findByLabelText('Idle lock')).toHaveValue('30')
  })

  // --- Flight purposes ------------------------------------------------------
  //
  // Editing here wrote a mission_purposes setting while the flight pages read
  // the flight_purposes table, so removing an option changed nothing on the
  // flight pages. Settings now manages the table directly.

  const PURPOSE_ROWS = [
    { id: 1, name: 'Patrol', sort_order: 1, flight_count: 12, mission_count: 3 },
    { id: 2, name: 'Mapping', sort_order: 2, flight_count: 0, mission_count: 0 },
  ]

  const mockPurposes = (rows = PURPOSE_ROWS) =>
    server.use(http.get('/api/flights/purposes/usage', () => HttpResponse.json(rows)))

  it.each([
    ['pilot', 0],
    ['viewer', 0],
    ['supervisor', 1],
  ])('as %s requests purpose usage %i time(s), following flights.review', async (role, expected) => {
    mockMount()
    let requests = 0
    let settingsRequested = false
    server.use(
      http.get('/api/flights/purposes/usage', () => {
        requests += 1
        return HttpResponse.json(PURPOSE_ROWS)
      }),
      http.get('/api/settings', () => {
        settingsRequested = true
        return HttpResponse.json([])
      }),
    )
    renderWithProviders(<SettingsPage />, { role })

    // The page's mount effect has run once the settings request has been made.
    await waitFor(() => expect(settingsRequested).toBe(true))
    await waitFor(() => expect(requests).toBe(expected))
    await new Promise(resolve => setTimeout(resolve, 50))
    expect(requests).toBe(expected)
  })

  it('lists purposes from the table with their usage counts', async () => {
    mockMount()
    mockPurposes()
    renderWithProviders(<SettingsPage />, { role: 'admin' })

    expect(await screen.findByText('Patrol')).toBeInTheDocument()
    expect(screen.getByText('(15 in use)')).toBeInTheDocument()   // 12 flights + 3 missions
    expect(screen.getByText('Mapping')).toBeInTheDocument()
  })

  it('warns what deleting will do before doing it', async () => {
    mockMount()
    mockPurposes()
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Patrol')

    await user.click(screen.getByRole('button', { name: 'Delete purpose Patrol' }))

    expect(await screen.findByText(/Delete "Patrol"\?/)).toBeInTheDocument()
    expect(screen.getByText(/12 flights will have their purpose cleared/)).toBeInTheDocument()
    expect(screen.getByText(/3 mission logs will keep "Patrol"/)).toBeInTheDocument()
  })

  it('says nothing will change when a purpose is unused', async () => {
    mockMount()
    mockPurposes()
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Mapping')

    await user.click(screen.getByRole('button', { name: 'Delete purpose Mapping' }))

    expect(await screen.findByText(/no records will change/)).toBeInTheDocument()
  })

  it('deletes against the table only after confirmation', async () => {
    let deleted = null
    mockMount()
    mockPurposes()
    server.use(http.delete('/api/flights/purposes/:id', ({ params }) => {
      deleted = params.id
      return HttpResponse.json({ ok: true, flights_cleared: 12, missions_untouched: 3 })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Patrol')

    await user.click(screen.getByRole('button', { name: 'Delete purpose Patrol' }))
    expect(deleted).toBeNull()      // nothing happens on opening the dialog

    await user.click(await screen.findByRole('button', { name: /Delete purpose$/i }))
    expect(deleted).toBe('1')
  })

  it('adds a purpose against the table', async () => {
    let posted = null
    mockMount()
    mockPurposes()
    server.use(http.post('/api/flights/purposes', async ({ request }) => {
      posted = await request.json()
      return HttpResponse.json({ id: 9, name: 'Night Ops' })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Patrol')

    await user.type(screen.getByPlaceholderText('Add a purpose...'), 'Night Ops')
    await user.click(screen.getByRole('button', { name: 'Add' }))

    expect(posted).toEqual({ name: 'Night Ops' })
  })

  // The manual backup failed with a timeout while the 3am scheduled one worked,
  // because the scheduled job calls the archive builder in-process and never
  // crosses HTTP. build_backup_archive assembles every table and every uploaded
  // file before the first byte is sent, so the client's 30s default aborted it.
  //
  // Spied rather than driven through MSW: the default timeout is 30 seconds, so
  // no test can wait long enough to observe the abort. What matters is that the
  // call site opts out, and that is only visible in the arguments.
  it('takes a backup without the default request timeout', async () => {
    const { api } = await import('@/api/client')
    const spy = vi.spyOn(api, 'download').mockResolvedValue(undefined)
    try {
      mockMount()
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      await screen.findByText('Settings')

      await user.click(await exportButton())

      expect(spy).toHaveBeenCalledTimes(1)
      const [path, options] = spy.mock.calls[0]
      expect(path).toMatch(/^\/backup\/export/)
      expect(options).toMatchObject({ timeout: 0 })
    } finally {
      spy.mockRestore()
    }
  })

  // The archive streams while it is built, so a long backup shows how much has
  // arrived instead of a spinner with no sign of life.
  it('shows how much of the backup has downloaded', async () => {
    const { api } = await import('@/api/client')
    let report
    let finish
    const spy = vi.spyOn(api, 'download').mockImplementation((_path, options) => {
      report = options.onProgress
      return new Promise(resolve => { finish = resolve })
    })
    try {
      mockMount()
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      await screen.findByText('Settings')
      await user.click(await exportButton())

      act(() => report(5 * 1024 * 1024))
      expect(await screen.findByText(/5\.0 MB/)).toBeInTheDocument()
      await act(async () => finish())
    } finally {
      spy.mockRestore()
    }
  })

  // Every backup is encrypted to the backup public key, so there is nothing
  // to export until one is set, and the page says why rather than failing.
  it('keeps the export off until a backup public key is set', async () => {
    mockMount({ backup: () => HttpResponse.json({ enabled: true, retention: 7, hour: 3, count: 0,
      last_backup_at: null, public_key: '' }) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })

    expect(await screen.findByText('Set and save the backup public key first.')).toBeInTheDocument()
    const button = screen.getByRole('button', { name: /Export Backup/i })
    expect(button).toBeDisabled()
    expect(button).toHaveAccessibleDescription('Set and save the backup public key first.')
  })

  it('saves a pasted backup public key and shows a refusal in words', async () => {
    const puts = []
    mockMount({ backup: () => HttpResponse.json({ enabled: true, retention: 7, hour: 3, count: 0,
      last_backup_at: null, public_key: '' }) })
    server.use(http.put('/api/settings', async ({ request }) => {
      const body = await request.json()
      puts.push(body)
      return body.value === PUBLIC_KEY
        ? HttpResponse.json({ ok: true })
        : HttpResponse.json({ detail: 'The backup public key must be an age public key' }, { status: 422 })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    const input = await screen.findByLabelText('Backup public key')

    await user.click(input)
    await user.paste('age1notakey')
    await user.click(screen.getByRole('button', { name: 'Save Key' }))
    expect(await screen.findByText(/must be an age public key/)).toHaveAttribute('role', 'alert')
    expect(input).toHaveAttribute('aria-invalid', 'true')

    await user.clear(input)
    await user.paste(`${PUBLIC_KEY}\n`)
    await user.click(screen.getByRole('button', { name: 'Save Key' }))
    await waitFor(() => expect(puts).toHaveLength(2))
    expect(puts[1]).toEqual({ key: 'backup_public_key', value: PUBLIC_KEY })
  })

  // The rows are text inputs edited in place and removed from the middle. Keyed
  // by index, React reuses the input that held the deleted row's text for the
  // row that shifts up into its position, so the wrong name ends up in the
  // wrong box and gets saved that way.
  it('keeps each drone location with its own row when one is removed', async () => {
    mockMount({ settings: () => HttpResponse.json([
      ...SETTINGS,
      { key: 'drone_location_places', value: JSON.stringify(['Harbor', 'Airfield', 'Ridge']) },
    ]) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })

    await screen.findByText('Drone Locations')
    // The rows start from the defaults, so wait for the saved names: removing a
    // row before the settings arrive would be undone when they do.
    await waitFor(() => expect(screen.getByLabelText('Location 1')).toHaveValue('Harbor'))
    expect(screen.getByLabelText('Location 2')).toHaveValue('Airfield')
    expect(screen.getByLabelText('Location 3')).toHaveValue('Ridge')

    // Remove the first row; the two below it shift up and must bring their own
    // values with them. fireEvent rather than userEvent: userEvent's full
    // pointer sequence does not reach this button under jsdom, while the click
    // event React actually listens for does.
    const firstRow = screen.getByLabelText('Location 1').closest('div')
    fireEvent.click(within(firstRow).getByRole('button', { name: 'Remove' }))

    await waitFor(() => expect(screen.queryByLabelText('Location 3')).toBeNull())
    expect(screen.getByLabelText('Location 1')).toHaveValue('Airfield')
    expect(screen.getByLabelText('Location 2')).toHaveValue('Ridge')
  })

  // The observable cost of keying by index. The values follow either way,
  // because the inputs are controlled and React re-applies value on every
  // render; what does not follow is the DOM node. Keyed by index, the node the
  // user is typing in is the one React destroys, and they lose the field
  // mid-edit.
  it('leaves the caret in the field being edited when another row is removed', async () => {
    mockMount({ settings: () => HttpResponse.json([
      ...SETTINGS,
      { key: 'drone_location_places', value: JSON.stringify(['Harbor', 'Airfield', 'Ridge']) },
    ]) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })

    await screen.findByText('Drone Locations')
    // Wait for the value, not just the heading: the heading renders before the
    // settings fetch resolves, and focusing mid-load races the re-render.
    await waitFor(() => expect(screen.getByLabelText('Location 3')).toHaveValue('Ridge'))
    const editing = screen.getByLabelText('Location 3')
    editing.focus()
    expect(document.activeElement).toBe(editing)

    const firstRow = screen.getByLabelText('Location 1').closest('div')
    fireEvent.click(within(firstRow).getByRole('button', { name: 'Remove' }))

    await waitFor(() => expect(screen.queryByLabelText('Location 3')).toBeNull())
    expect(document.activeElement).toBe(editing)
    expect(editing).toHaveValue('Ridge')
  })

  it('saves drone locations as a plain array of names', async () => {
    let saved = null
    mockMount({ settings: () => HttpResponse.json([
      ...SETTINGS,
      { key: 'drone_location_places', value: JSON.stringify(['North']) },
    ]) })
    server.use(http.put('/api/settings/bulk', async ({ request }) => {
      saved = await request.json()
      return HttpResponse.json({ ok: true })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })

    await screen.findByText('Drone Locations')
    await user.click(screen.getByRole('button', { name: 'Add place' }))
    await user.type(screen.getByLabelText('Location 2'), '  Harbour  ')
    await user.click(screen.getByRole('button', { name: 'Save locations' }))

    // The row identity is internal; what reaches the API is still names only,
    // trimmed, with the blank rows dropped.
    await waitFor(() => expect(saved).not.toBeNull())
    expect(saved).toEqual([
      { key: 'drone_location_places', value: JSON.stringify(['North', 'Harbour']) },
    ])
  })
})

describe('SettingsPage role permissions', () => {
  const PERMISSIONS = {
    registry: [{ key: 'flights.view', feature: 'Flights', action: 'View', kind: 'bool', defaults: {}, viewer_locked: false, requires: null }],
    values: Object.fromEntries(['admin', 'supervisor', 'pilot', 'viewer'].map(r => [r, { 'flights.view': 'yes' }])),
  }

  it('places the permissions grid directly below User Management', async () => {
    mockMount()
    server.use(http.get('/api/permissions', () => HttpResponse.json(PERMISSIONS)))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: 'Users' }))

    const grid = await screen.findByRole('region', { name: 'Role Permissions' })
    const management = screen.getByRole('heading', { name: 'User Management' }).closest('div.bg-card')
    expect(management.nextElementSibling).toBe(grid)
  })

  it('says role permissions are configurable instead of listing fixed abilities', async () => {
    mockMount()
    server.use(http.get('/api/permissions', () => HttpResponse.json(PERMISSIONS)))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: 'Users' }))

    expect(await screen.findByText(/set in Role Permissions below/)).toBeInTheDocument()
    expect(screen.queryByText(/Read-only access to all data/)).not.toBeInTheDocument()
  })

  it('flags only pilot logins with no linked pilot', async () => {
    mockMount({
      users: () => HttpResponse.json([
        { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true },
        { id: 2, username: 'unlinked', display_name: 'Unlinked Pilot', role: 'pilot', is_active: true, pilot_id: null },
        { id: 3, username: 'linked', display_name: 'Linked Pilot', role: 'pilot', is_active: true, pilot_id: 10 },
        { id: 4, username: 'watcher', display_name: 'Unlinked Viewer', role: 'viewer', is_active: true },
      ]),
    })
    server.use(http.get('/api/permissions', () => HttpResponse.json(PERMISSIONS)))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: 'Users' }))

    const badges = await screen.findAllByText('No linked pilot')
    expect(badges).toHaveLength(1)
    expect(badges[0].closest('tr')).toHaveTextContent('Unlinked Pilot')
  })

  describe('own profile', () => {
    const ME = { id: 9, username: 'jpilot', role: 'pilot', display_name: 'Jamie Pilot', email: 'j@example.org' }

    afterEach(() => { vi.restoreAllMocks() })

    it('shows a non-admin their display name read-only and changes the email with the password', async () => {
      mockMount()
      let sent = null
      server.use(http.patch('/api/auth/me', async ({ request }) => {
        sent = await request.json()
        // The address changes when the new one opens its link.
        return HttpResponse.json(withPermissions({ ...ME, pending_email: sent.email }))
      }))
      const { user } = renderWithProviders(<SettingsPage />, { user: ME, role: 'pilot' })

      const name = await screen.findByLabelText('Display Name')
      expect(name).toHaveValue('Jamie Pilot')
      expect(name).toHaveAttribute('readonly')
      const email = screen.getByLabelText('Email')
      await user.clear(email)
      expect(screen.queryByLabelText('Current password')).toBeNull()
      await user.type(email, 'new@example.org')
      await user.type(screen.getByLabelText('Current password'), 'MyPassw0rd!!')
      await user.click(screen.getByRole('button', { name: 'Save Profile' }))

      await waitFor(() => expect(sent).toEqual({ email: 'new@example.org', current_password: 'MyPassw0rd!!' }))
      expect(await screen.findByText('Profile saved. Open the link sent to new@example.org to start using it.'))
        .toBeInTheDocument()
    })

    it('lets an admin edit their display name', async () => {
      mockMount()
      let sent = null
      server.use(http.patch('/api/auth/me', async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json(withPermissions({ ...ME, role: 'admin', ...sent }))
      }))
      const { user } = renderWithProviders(<SettingsPage />, { user: { ...ME, role: 'admin' }, role: 'admin' })

      const name = await screen.findByLabelText('Display Name')
      expect(name).not.toHaveAttribute('readonly')
      await user.clear(name)
      await user.type(name, 'Chief')
      await user.click(screen.getByRole('button', { name: 'Save Profile' }))

      await waitFor(() => expect(sent).toEqual({ display_name: 'Chief', email: 'j@example.org' }))
    })

    // The signed-in user is fetched again when the window regains focus, so an
    // email changed elsewhere arrives after the page mounted.
    it('shows the profile as the server now has it after a refresh', async () => {
      mockMount()
      server.use(http.get('/api/auth/me', () => HttpResponse.json(withPermissions(ME))))
      renderWithProviders(<SettingsPage />, { user: ME, role: 'pilot' })
      const email = await screen.findByLabelText('Email')

      server.use(http.get('/api/auth/me', () =>
        HttpResponse.json(withPermissions({ ...ME, email: 'changed@example.org' }))))
      const later = Date.now() + 61 * 1000
      vi.spyOn(Date, 'now').mockReturnValue(later)
      localStorage.setItem('lastActivity', String(later))
      globalThis.dispatchEvent(new Event('focus'))

      await waitFor(() => expect(email).toHaveValue('changed@example.org'))
    })
  })
})

describe('SettingsPage settings fixes', () => {
  // F-03: Save Settings sent every key loaded at page open, so a change saved
  // meanwhile by another card or admin (sidebar, SMTP, sync) was reverted.
  it('Save Settings sends only the General fields that changed', async () => {
    let body = null
    mockMount({
      settings: () => HttpResponse.json([
        { key: 'org_name', value: 'Sample Unit' },
        { key: 'display_timezone', value: 'America/Chicago' },
        { key: 'idle_lock_minutes', value: '60' },
        { key: 'sidebar_config', value: '[]' },
        { key: 'smtp_host', value: 'mail.example.test' },
        { key: 'sync_interval', value: '30' },
        { key: 'telemetry_sync_interval', value: '60' },
      ]),
    })
    server.use(http.put('/api/settings/bulk', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ ok: true })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    await settingsLoaded()
    const select = await screen.findByLabelText('Time Zone')
    await waitFor(() => expect(select).toHaveValue('America/Chicago'))
    await user.selectOptions(select, 'America/Denver')
    await user.click(screen.getByRole('button', { name: 'Save Settings' }))

    await waitFor(() => expect(body).not.toBeNull())
    expect(body).toEqual([{ key: 'display_timezone', value: 'America/Denver' }])
  })

  // F-04: the API Tokens tab rendered the whole General tab under the tokens.
  it('shows only token management on the API Tokens tab', async () => {
    mockMount()
    server.use(http.get('/api/api-tokens', () => HttpResponse.json([])))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    await user.click(screen.getByRole('button', { name: 'API Tokens' }))

    await waitFor(() => expect(screen.queryByText('Automated Backups')).toBeNull())
    expect(screen.queryByText('Organization')).toBeNull()
    expect(screen.queryByRole('button', { name: /Save Settings/ })).toBeNull()
  })

  // G-1: the manual promised digest preferences in Settings > General.
  it('shows every user the email digest card on the General tab', async () => {
    mockMount()
    server.use(http.get('/api/auth/me', () => HttpResponse.json(withPermissions({ id: 9, username: 'v', role: 'viewer' }))))
    renderWithProviders(<SettingsPage />, { role: 'viewer' })
    expect(await screen.findByRole('heading', { name: 'Email Digest' })).toBeInTheDocument()
    expect(await screen.findByLabelText('Send me email digests')).toBeChecked()
  })

  // F-07: a blank organization name was saved.
  it('refuses a blank organization name without saving', async () => {
    let saved = false
    mockMount()
    server.use(http.put('/api/settings/bulk', () => { saved = true; return HttpResponse.json({ ok: true }) }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    const orgInput = await screen.findByDisplayValue('Metro PD Drone Unit')
    await user.clear(orgInput)
    await user.type(orgInput, '   ')
    await user.click(screen.getByRole('button', { name: /Save Settings/ }))

    expect(await screen.findByText('Required: Organization Name')).toBeInTheDocument()
    expect(saved).toBe(false)
  })

  // F-08: the API Documentation card linked to /docs, which production does not serve.
  it('hides the API Documentation card when the server does not serve the docs', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Automated Backups')
    await new Promise(resolve => setTimeout(resolve, 50))
    expect(screen.queryByText('API Documentation')).toBeNull()
  })

  it('shows the API Documentation card when the server serves the docs', async () => {
    mockMount()
    server.use(http.get('/api/health/details', () => HttpResponse.json({ status: 'ok', version: '3.7.1', api_docs: true })))
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('API Documentation')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open API Documentation/ })).toHaveAttribute('href', '/docs')
  })

  // The public /api/health no longer reports the version, so an admin reads it here.
  it('shows an admin the version the server runs', async () => {
    mockMount()
    server.use(http.get('/api/health/details', () => HttpResponse.json({ status: 'ok', version: '9.8.7', api_docs: false })))
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('Drone Unit Manager 9.8.7')).toBeInTheDocument()
  })

  it('lists the server warnings for an admin', async () => {
    mockMount()
    const warning = 'Requests arrive with forwarding headers from 192.0.2.40, which TRUSTED_PROXIES does not name'
    server.use(http.get('/api/health/details', () => HttpResponse.json({ status: 'ok', version: '9.8.7', warnings: [warning] })))
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    const card = await screen.findByRole('region', { name: 'Server Warnings' })
    expect(within(card).getByText(warning)).toBeInTheDocument()
  })

  it('shows no server warnings card when there are none', async () => {
    mockMount()
    server.use(http.get('/api/health/details', () => HttpResponse.json({ status: 'ok', version: '9.8.7', warnings: [] })))
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Drone Unit Manager 9.8.7')
    expect(screen.queryByRole('region', { name: 'Server Warnings' })).toBeNull()
  })

  it('does not ask for the admin-only health details for a supervisor', async () => {
    let asked = false
    mockMount()
    server.use(http.get('/api/health/details', () => { asked = true; return HttpResponse.json({}, { status: 403 }) }))
    renderWithProviders(<SettingsPage />, { role: 'supervisor' })
    await screen.findByRole('heading', { name: 'Email Digest' })
    await new Promise(resolve => setTimeout(resolve, 50))
    expect(asked).toBe(false)
    expect(screen.queryByText(/^Drone Unit Manager \d/)).toBeNull()
  })

  describe('Edit User', () => {
    const openEdit = async (user, name) => {
      await user.click(await screen.findByRole('button', { name: 'Users' }))
      const row = (await screen.findByText(name)).closest('tr')
      await user.click(within(row).getByTitle('Edit user'))
      return screen.findByRole('dialog')
    }

    // F-11: an admin could change another user's email only through the API.
    it('edits the email and sends it only when it changed', async () => {
      const bodies = []
      mockMount({
        users: () => HttpResponse.json([
          { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true },
          { id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true, email: 'old@example.test' },
        ]),
      })
      server.use(
        http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
        http.patch('/api/auth/users/2', async ({ request }) => {
          const body = await request.json()
          bodies.push(body)
          return HttpResponse.json({ id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true, email: body.email ?? 'old@example.test' })
        }),
      )
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      let dialog = await openEdit(user, 'Jamie Pilot')
      const email = within(dialog).getByLabelText('Email')
      expect(email).toHaveValue('old@example.test')
      await user.click(within(dialog).getByRole('button', { name: 'Save' }))
      await waitFor(() => expect(bodies).toHaveLength(1))
      expect(bodies[0]).not.toHaveProperty('email')

      dialog = await openEdit(user, 'Jamie Pilot')
      await user.clear(within(dialog).getByLabelText('Email'))
      await user.type(within(dialog).getByLabelText('Email'), 'new@example.test')
      await user.click(within(dialog).getByRole('button', { name: 'Save' }))
      await waitFor(() => expect(bodies).toHaveLength(2))
      expect(bodies[1].email).toBe('new@example.test')
    })

    it('signs another user out of all devices after a confirmation', async () => {
      let ended = null
      mockMount()
      server.use(
        http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
        http.post('/api/auth/users/:id/end-sessions', ({ params }) => {
          ended = params.id
          return HttpResponse.json({ ok: true, sessions_ended: 2 })
        }),
      )
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      const dialog = await openEdit(user, 'Jamie Pilot')
      await user.click(within(dialog).getByRole('button', { name: 'Sign out of all devices' }))
      const confirm = await screen.findByRole('dialog', { name: 'Sign out of all devices' })
      expect(ended).toBeNull()
      await user.click(within(confirm).getByRole('button', { name: 'Sign out of all devices' }))

      await waitFor(() => expect(ended).toBe('2'))
      expect(await screen.findByText('Jamie Pilot was signed out of 2 devices')).toBeInTheDocument()
    })

    it('sends a confirmation link for an address that is not confirmed', async () => {
      let asked = null
      const jamie = { id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true,
        email: 'jamie@example.test', email_confirmed_at: null }
      mockMount({
        users: () => HttpResponse.json([
          { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true },
          jamie,
        ]),
      })
      server.use(
        http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
        http.post('/api/auth/users/:id/confirm-link', ({ params }) => {
          asked = params.id
          return HttpResponse.json({ ...jamie, pending_email: jamie.email })
        }),
      )
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      const dialog = await openEdit(user, 'Jamie Pilot')
      await user.click(within(dialog).getByRole('button', { name: 'Send a confirmation link' }))
      await waitFor(() => expect(asked).toBe('2'))
      expect(await screen.findByText('A confirmation link was sent to jamie@example.test')).toBeInTheDocument()
    })

    it('does not reopen a user dialog closed while its confirmation link was sending', async () => {
      let release
      const answered = new Promise(resolve => { release = resolve })
      const jamie = { id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true,
        email: 'jamie@example.test', email_confirmed_at: null }
      mockMount({
        users: () => HttpResponse.json([
          { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true },
          jamie,
        ]),
      })
      server.use(
        http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
        http.post('/api/auth/users/:id/confirm-link', async () => {
          await answered
          return HttpResponse.json({ ...jamie, pending_email: jamie.email })
        }),
      )
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      const dialog = await openEdit(user, 'Jamie Pilot')
      await user.click(within(dialog).getByRole('button', { name: 'Send a confirmation link' }))
      await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      release()

      expect(await screen.findByText('A confirmation link was sent to jamie@example.test')).toBeInTheDocument()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('does not offer an admin to sign themselves out from the user list', async () => {
      mockMount()
      server.use(http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })))
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      const dialog = await openEdit(user, 'Admin User')
      expect(within(dialog).queryByRole('button', { name: 'Sign out of all devices' })).toBeNull()
    })

    // F-12: a blank display name was saved and showed as nothing.
    it('refuses a blank display name without saving', async () => {
      let patched = false
      mockMount()
      server.use(
        http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
        http.patch('/api/auth/users/2', () => { patched = true; return HttpResponse.json({}) }),
      )
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      const dialog = await openEdit(user, 'Jamie Pilot')
      const name = within(dialog).getByLabelText('Display Name')
      await user.clear(name)
      await user.type(name, '   ')
      await user.click(within(dialog).getByRole('button', { name: 'Save' }))

      expect(await screen.findByText('Required: Display Name')).toBeInTheDocument()
      expect(patched).toBe(false)
    })
  })

  // F-13: the reset said 6 characters while the server needs 12 with an
  // uppercase letter and a number.
  it('checks a reset password against the server policy before sending it', async () => {
    let posted = false
    mockMount()
    server.use(
      http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })),
      http.post('/api/auth/users/2/reset-password', () => { posted = true; return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: 'Users' }))
    const row = (await screen.findByText('Jamie Pilot')).closest('tr')
    await user.click(within(row).getByTitle('Reset password'))
    const field = within(row).getByPlaceholderText('New password')

    await user.click(within(row).getByRole('button', { name: 'Set' }))
    expect(await screen.findByText('Password must be at least 12 characters')).toBeInTheDocument()
    await user.type(field, 'longenough123')
    await user.click(within(row).getByRole('button', { name: 'Set' }))
    expect(await screen.findByText('Password must contain at least one uppercase letter')).toBeInTheDocument()
    await user.clear(field)
    await user.type(field, 'LongEnoughPass')
    await user.click(within(row).getByRole('button', { name: 'Set' }))
    expect(await screen.findByText('Password must contain at least one number')).toBeInTheDocument()
    expect(posted).toBe(false)

    await user.clear(field)
    await user.type(field, 'LongEnough123')
    await user.click(within(row).getByRole('button', { name: 'Set' }))
    await waitFor(() => expect(posted).toBe(true))
  })

  describe('Change Password', () => {
    for (const role of ['pilot', 'viewer']) {
      it(`lets a ${role} change their own password from the General tab`, async () => {
        let body = null
        mockMount()
        server.use(
          http.get('/api/auth/me', () => HttpResponse.json(withPermissions({ id: 9, username: 'u', role }))),
          http.post('/api/auth/change-password', async ({ request }) => {
            body = await request.json()
            return HttpResponse.json({ ok: true, message: 'Password changed' })
          }),
        )
        const { user } = renderWithProviders(<SettingsPage />, { role })
        expect(await screen.findByRole('heading', { name: 'Change Password' })).toBeInTheDocument()
        await user.type(screen.getByLabelText('Current Password'), 'OldPassword123')
        await user.type(screen.getByLabelText('New Password'), 'NewPassword1234')
        await user.type(screen.getByLabelText('Confirm New Password'), 'NewPassword1234')
        await user.click(screen.getByRole('button', { name: 'Change Password' }))

        await waitFor(() => expect(body).toEqual({ current_password: 'OldPassword123', new_password: 'NewPassword1234' }))
        // The server sets a new session cookie; nothing is stored in the page.
        expect(await screen.findByText('Password changed. Other signed-in devices were signed out.')).toBeInTheDocument()
        expect(localStorage.getItem('token')).toBeNull()
      })
    }

    it('shows an admin the card once, on the General tab and not on Users', async () => {
      mockMount()
      server.use(http.get('/api/permissions', () => HttpResponse.json({ registry: [], values: {} })))
      const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
      expect(await screen.findAllByRole('heading', { name: 'Change Password' })).toHaveLength(1)
      await user.click(screen.getByRole('button', { name: 'Users' }))
      await screen.findByText('Jamie Pilot')
      expect(screen.queryByRole('heading', { name: 'Change Password' })).toBeNull()
    })
  })
})

describe('Email Readiness', () => {
  it('lists active users with no email address to an admin', async () => {
    mockMount({
      users: () => HttpResponse.json([
        { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true, email: 'admin@example.test' },
        { id: 2, username: 'jpilot', display_name: 'Jamie Pilot', role: 'pilot', is_active: true, email: null },
        { id: 3, username: 'gone', display_name: 'Former Pilot', role: 'pilot', is_active: false, email: null },
      ]),
    })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    const card = (await screen.findByRole('heading', { name: 'Email Readiness' })).closest('section')
    expect(await within(card).findByText('1 active user has no email address and cannot sign in.', { exact: false })).toBeInTheDocument()
    expect(within(card).getByText('Jamie Pilot (jpilot)')).toBeInTheDocument()
    expect(within(card).queryByText(/Former Pilot/)).toBeNull()
    expect(within(card).queryByText(/Admin User/)).toBeNull()
  })

  it('says when every active user has an email address', async () => {
    mockMount({ users: () => HttpResponse.json([
      { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true, email: 'admin@example.test' },
    ]) })
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('Every active user has an email address.')).toBeInTheDocument()
  })

  it('checks again after the admin saves their own profile email', async () => {
    const ME = { id: 1, username: 'admin', display_name: 'Admin User', role: 'admin', is_active: true, email: '' }
    let saved = false
    mockMount({ users: () => HttpResponse.json([{ ...ME, email: saved ? 'admin@example.test' : null }]) })
    server.use(http.patch('/api/auth/me', async ({ request }) => {
      const body = await request.json()
      saved = true
      return HttpResponse.json(withPermissions({ ...ME, email: body.email }))
    }))
    const { user } = renderWithProviders(<SettingsPage />, { user: ME, role: 'admin' })
    const card = (await screen.findByRole('heading', { name: 'Email Readiness' })).closest('section')
    expect(await within(card).findByText('Admin User (admin)')).toBeInTheDocument()

    await user.type(screen.getByLabelText('Email'), 'admin@example.test')
    await user.type(screen.getByLabelText('Current password'), 'MyPassw0rd!!')
    await user.click(screen.getByRole('button', { name: 'Save Profile' }))

    expect(await within(card).findByText('Every active user has an email address.')).toBeInTheDocument()
    expect(within(card).queryByText('Admin User (admin)')).toBeNull()
  })

  it('names the server command when no mail server is set up', async () => {
    mockMount()
    server.use(http.get('/api/auth/sign-in-status', () => HttpResponse.json({ smtp_configured: false })))
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    expect(await screen.findByText('No mail server is set up, so no sign-in code can be sent.')).toBeInTheDocument()
    expect(screen.getByText(/python -m app\.cli admin-signin/)).toBeInTheDocument()
  })

  it('is not shown to a supervisor', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'supervisor' })
    await screen.findByRole('heading', { name: 'Email Digest' })
    expect(screen.queryByRole('heading', { name: 'Email Readiness' })).toBeNull()
  })
})

describe('Sign-in Security', () => {
  it('saves the code switches and the day limits together', async () => {
    mockMount()
    let saved = null
    server.use(http.put('/api/settings/bulk', async ({ request }) => {
      saved = await request.json()
      return HttpResponse.json({ ok: true })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    const pilots = await screen.findByLabelText('Pilots enter a code')
    expect(pilots).toBeChecked()
    await user.click(pilots)
    const days = screen.getByLabelText('Lock accounts not used for (days)')
    await user.clear(days)
    await user.type(days, '180')
    await user.click(screen.getByRole('button', { name: 'Save Sign-in Settings' }))
    await waitFor(() => expect(saved).toEqual([
      { key: 'sign_in_code_pilot', value: 'false' },
      { key: 'sign_in_code_viewer', value: 'true' },
      { key: 'trusted_device_days', value: '30' },
      { key: 'dormant_lock_days', value: '180' },
    ]))
    expect(await screen.findByText('Sign-in settings saved.')).toBeInTheDocument()
  })

  it('lifts a blocked address', async () => {
    mockMount()
    let lifted = false
    server.use(
      http.get('/api/auth/ip-blocks', () => HttpResponse.json(lifted ? [] : [{
        id: 4, address: '203.0.113.5', level: 1, started_at: '2026-12-01T15:00:00Z', blocked_until: '2026-12-01T15:15:00Z',
      }])),
      http.post('/api/auth/ip-blocks/4/lift', () => { lifted = true; return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: 'Lift the block on 203.0.113.5' }))
    expect(await screen.findByText('Lifted the block on 203.0.113.5.')).toBeInTheDocument()
    expect(await screen.findByText('No address is blocked.')).toBeInTheDocument()
  })

  it('is not shown to a supervisor', async () => {
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'supervisor' })
    await screen.findByRole('heading', { name: 'Email Digest' })
    expect(screen.queryByRole('heading', { name: 'Sign-in Security' })).toBeNull()
  })
})

describe('SettingsPage and Flight Requirements', () => {
  it('has no Flight Requirements tab, also for a supervisor or an admin', async () => {
    mockMount()
    const { unmount } = renderWithProviders(<SettingsPage />, { role: 'supervisor' })
    await screen.findByText('Organization')
    expect(screen.queryByRole('button', { name: 'Flight Requirements' })).toBeNull()
    unmount()
    mockMount()
    renderWithProviders(<SettingsPage />, { role: 'admin' })
    await screen.findByText('Organization')
    expect(screen.queryByRole('button', { name: 'Flight Requirements' })).toBeNull()
  })

  it('sends /settings?tab=requirements to the Flight Requirements tab of Compliance', async () => {
    mockMount()
    renderWithProviders(
      <Routes>
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/compliance" element={<RequirementsTabProbe />} />
      </Routes>,
      { role: 'pilot', route: '/settings?tab=requirements' },
    )
    expect(await screen.findByText('Compliance tab requirements')).toBeInTheDocument()
  })

  it('drops the retired Flight Requirements entry from a saved sidebar config', async () => {
    let body = null
    const saved = [...SIDEBAR_META, { to: '/requirements', label: 'Flight Requirements' }]
      .map((item, order) => ({ to: item.to, label: item.label, visible: true, order }))
    mockMount({ settings: () => HttpResponse.json([...SETTINGS, { key: 'sidebar_config', value: JSON.stringify(saved) }]) })
    server.use(http.put('/api/settings/bulk', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ ok: true })
    }))
    const { user } = renderWithProviders(<SettingsPage />, { role: 'admin' })
    await user.click(await screen.findByRole('button', { name: /Save Sidebar Config/ }))
    await waitFor(() => expect(body).not.toBeNull())
    const config = JSON.parse(body.find(row => row.key === 'sidebar_config').value)
    expect(config.map(item => item.to)).toEqual(SIDEBAR_META.map(item => item.to))
  })
})

