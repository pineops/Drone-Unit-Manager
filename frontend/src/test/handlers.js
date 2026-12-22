import { http, HttpResponse } from 'msw'
import { withPermissions } from './permissions'

// Minimal defaults so AuthProvider's mount validation resolves for an
// authenticated render: the user seeded by the render helper, or an admin.
// Tests override per-case with server.use(...).
export const handlers = [
  http.get('/api/auth/me', () => {
    const stored = localStorage.getItem('user')
    return HttpResponse.json(stored ? JSON.parse(stored) : withPermissions({ id: 1, username: 'admin', role: 'admin' }))
  }),
  // Sign-out ends the session; the server always answers 200.
  http.post('/api/auth/logout', () => HttpResponse.json({ ok: true })),
  // Settings > General lists where the user is signed in: this browser only.
  http.get('/api/auth/sessions', () => HttpResponse.json([{
    id: 1, label: 'Chrome on Windows', created_at: '2026-12-01T15:00:00Z',
    last_seen_at: '2026-12-01T15:30:00Z', current: true,
  }])),
  // The sign-in page states the dormant rule and how long a device may be trusted.
  http.get('/api/auth/sign-in-info', () => HttpResponse.json({
    dormant_days: 90, trusted_device_days: 30,
    dormant_notice: 'Accounts not signed in within the past 3 months require a password reset.',
  })),
  // Settings > General, for admins: email can go out, nobody is blocked or trusted.
  http.get('/api/auth/sign-in-status', () => HttpResponse.json({ smtp_configured: true })),
  http.get('/api/auth/ip-blocks', () => HttpResponse.json([])),
  http.get('/api/auth/trusted-addresses', () => HttpResponse.json([])),
  http.get('/api/settings/idle_lock_minutes', () =>
    HttpResponse.json({ key: 'idle_lock_minutes', value: '30' })),
  // No unit default layout for the Dashboard and Analytics.
  http.get('/api/settings/default_dashboard_layout', () =>
    HttpResponse.json({ key: 'default_dashboard_layout', value: '' })),
  http.get('/api/settings/default_analytics_layout', () =>
    HttpResponse.json({ key: 'default_analytics_layout', value: '' })),
  // Every outside service switch is on unless a test turns one off.
  ...['outside_address_lookup', 'outside_map_tiles', 'outside_aviation_weather', 'outside_forecast_weather', 'outside_adsb']
    .map(key => http.get(`/api/settings/${key}`, () => HttpResponse.json({ key, value: '' }))),
  // The Audit Log user filter's choices.
  http.get('/api/audit/users', () => HttpResponse.json([])),
  // Settings > General shows every user's digest preferences card.
  http.get('/api/notifications/preferences', () => HttpResponse.json({
    enabled: true, frequency: 'daily', send_time: '07:00', send_day: null,
    categories: ['expiring_certs'], email_override: null,
  })),
  http.get('/api/notifications/log', () => HttpResponse.json([])),
  // Settings > Flight Requirements: definitions, fleet models, templates and settings.
  http.get('/api/requirements', () => HttpResponse.json([])),
  http.get('/api/requirements/models', () => HttpResponse.json([])),
  http.get('/api/requirements/templates', () => HttpResponse.json([])),
  http.get('/api/requirements/settings', () => HttpResponse.json({ grace_days: 14, fiscal_year_start_month: 10, emails_enabled: false })),
  // Requirement progress on the dashboard, Compliance, Pilots and pilot pages.
  http.get('/api/requirements/status', () => HttpResponse.json({ score: null, requirements: [], inactive_count: 0 })),
  http.get('/api/requirements/flags', () => HttpResponse.json({})),
  http.get('/api/requirements/pilots/:id', ({ params }) =>
    HttpResponse.json({ pilot_id: Number(params.id), current: [], pending: [], history: [] })),
  // Settings reads the version and whether the server serves /docs (admins only).
  http.get('/api/health/details', () => HttpResponse.json({ status: 'ok', version: '3.7.1', api_docs: false })),
]
