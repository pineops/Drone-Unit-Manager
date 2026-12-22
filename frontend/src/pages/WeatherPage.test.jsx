import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import WeatherPage from './WeatherPage'

// The map is replaced by a button that "clicks" one fixed point.
vi.mock('@/components/FlightMap', () => ({
  LocationPickerMap: ({ onSelect }) => (
    <button type="button" onClick={() => onSelect(38.4734, -99.1866)}>Pick map point</button>
  ),
}))

// Mount: GET /settings -> resolveOrgLocation -> GET /weather/briefing?lat&lon.
// LocationPickerMap renders under the react-leaflet stub. recharts charts use
// the stubbed ResponsiveContainer. Both mount fetches .catch -> swallowed.
// Location-driven fetch: submitting "lat, lon" calls /weather/briefing again.

const SETTINGS = [
  { key: 'org_default_lat', value: '38.8977' },
  { key: 'org_default_lon', value: '-77.0365' },
  { key: 'org_location_name', value: 'HQ' },
]

const BRIEFING = {
  advisory: { status: 'go', reasons: ['Winds calm'] },
  local_weather: { wind_speed_mph: 5, temperature_f: 70, humidity_pct: 40, weather_code: 0 },
  metar: { visibility_miles: 10, ceiling_ft: 5000, flight_category: 'VFR' },
  forecast: [{ time: '2026-06-15T12:00:00Z', wind_mph: 5, gusts_mph: 8, temp_f: 70, precip_prob: 10, cloud_cover: 20 }],
}

function mockMount(overrides = {}) {
  const base = {
    settings: () => HttpResponse.json(SETTINGS),
    briefing: () => HttpResponse.json(BRIEFING),
    ...overrides,
  }
  server.use(
    http.get('/api/settings', base.settings),
    http.get('/api/weather/briefing', base.briefing),
  )
}

// Mount with the org settings and a briefing handler that records the lat,lon
// it was queried for. Extra handlers (e.g. /api/geocode) are appended. Returns
// the array the briefing handler pushes "lat,lon" strings into.
function mockBriefingRecorder(extra = []) {
  const requested = []
  server.use(
    http.get('/api/settings', () => HttpResponse.json(SETTINGS)),
    http.get('/api/weather/briefing', ({ request }) => {
      const u = new URL(request.url)
      requested.push(`${u.searchParams.get('lat')},${u.searchParams.get('lon')}`)
      return HttpResponse.json(BRIEFING)
    }),
    ...extra,
  )
  return requested
}

describe('WeatherPage', () => {
  it('renders without crashing', async () => {
    mockMount()
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText('Pre-Flight Weather Briefing')).toBeInTheDocument()
  })

  it('loads the org-default briefing and renders the advisory + conditions', async () => {
    mockMount()
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText('GO')).toBeInTheDocument()
    expect(screen.getByText('Winds calm')).toBeInTheDocument()
    expect(screen.getByText('Current Conditions')).toBeInTheDocument()
  })

  it('shows the empty prompt when the org briefing is null', async () => {
    mockMount({ briefing: () => HttpResponse.json(null) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText(/Enter coordinates or use your GPS/)).toBeInTheDocument()
  })

  it('shows the empty prompt when the briefing endpoint 500s (error swallowed)', async () => {
    mockMount({ briefing: () => HttpResponse.json({ detail: 'boom' }, { status: 500 }) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText(/Enter coordinates or use your GPS/)).toBeInTheDocument()
  })

  it('fetches a new briefing for typed coordinates on submit', async () => {
    const requested = mockBriefingRecorder()
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByText('GO')

    const input = screen.getByLabelText('Coordinates or Address')
    await user.clear(input)
    await user.type(input, '40.7128, -74.0060')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await screen.findByText('GO')
    expect(requested.some(r => r.startsWith('40.7128,-74.006'))).toBe(true)
  })

  it('geocodes a typed address, then fetches the briefing for the result', async () => {
    let geocodedFor = null
    const requested = mockBriefingRecorder([
      http.get('/api/geocode', ({ request }) => {
        geocodedFor = new URL(request.url).searchParams.get('q')
        return HttpResponse.json({ lat: 39.833, lon: -98.585, display_name: 'Anytown, USA 00000' })
      }),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByText('GO')

    const input = screen.getByLabelText('Coordinates or Address')
    await user.clear(input)
    await user.type(input, 'Anytown USA 00000')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await screen.findByText('GO')
    expect(geocodedFor).toBe('Anytown USA 00000')
    expect(requested.some(r => r.startsWith('39.833,-98.585'))).toBe(true)
    // the resolved address replaces what was typed
    expect(screen.getByLabelText('Coordinates or Address')).toHaveValue('Anytown, USA 00000')
  })

  it('names the nearest station', async () => {
    mockMount({ briefing: () => HttpResponse.json({ ...BRIEFING, station: { id: 'KXYZ', name: 'Example Regional', distance_miles: 8, lat: 38.47, lon: -99.19 } }) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText('Nearest METAR Station: KXYZ - Example Regional')).toBeInTheDocument()
  })

  it('shows a station with no name without a trailing dash', async () => {
    mockMount({ briefing: () => HttpResponse.json({ ...BRIEFING, station: { id: 'KXYZ', name: '', distance_miles: 8, lat: 38.47, lon: -99.19 } }) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText('Nearest METAR Station: KXYZ')).toBeInTheDocument()
  })

  it('shows forecast hours as the location wall clock the API returns', async () => {
    mockMount({ briefing: () => HttpResponse.json({ ...BRIEFING, forecast: [{ time: '2026-11-08T22:00', wind_mph: 5, temp_f: 58 }] }) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByText('10:00 PM')).toBeInTheDocument()
  })

  it('uses edited latitude and longitude fields instead of geocoding the address text', async () => {
    let geocoded = false
    const requested = mockBriefingRecorder([
      http.get('/api/geocode', () => { geocoded = true; return HttpResponse.json({ lat: 1, lon: 2 }) }),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByText('GO')

    await user.clear(screen.getByLabelText('Latitude'))
    await user.type(screen.getByLabelText('Latitude'), '38.4734')
    await user.clear(screen.getByLabelText('Longitude'))
    await user.type(screen.getByLabelText('Longitude'), '-99.1866')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await screen.findByText('GO')
    expect(geocoded).toBe(false)
    expect(requested.at(-1)).toBe('38.4734,-99.1866')
  })

  it('uses a map point instead of geocoding the address text', async () => {
    let geocoded = false
    const requested = mockBriefingRecorder([
      http.get('/api/geocode', () => { geocoded = true; return HttpResponse.json({ lat: 1, lon: 2 }) }),
      http.get('/api/geocode/reverse', () => HttpResponse.json({ display_name: 'Somewhere, FL' })),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByText('GO')

    await user.click(screen.getByRole('button', { name: 'Pick map point' }))
    await screen.findByDisplayValue('Somewhere, FL')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await screen.findByText('GO')
    expect(geocoded).toBe(false)
    expect(requested.at(-1)).toBe('38.473400,-99.186600')
  })

  it('says which weather sources are off instead of showing an error', async () => {
    mockMount({ briefing: () => HttpResponse.json({
      ...BRIEFING, metar: null, off: { aviation: true, forecast: false },
      advisory: { status: 'go', reasons: ['Aviation weather is off in Settings: ceiling and visibility not checked'] },
    }) })
    renderWithProviders(<WeatherPage />, { role: 'admin' })
    expect(await screen.findByRole('note')).toHaveTextContent('Aviation weather is turned off in Settings.')
    expect(screen.getByRole('note')).not.toHaveTextContent('Forecast weather')
  })

  it('takes coordinates only, and sends no address, while address lookup is off', async () => {
    let geocoded = false
    mockBriefingRecorder([
      http.get('/api/settings/outside_address_lookup', () =>
        HttpResponse.json({ key: 'outside_address_lookup', value: 'false' })),
      http.get('/api/geocode', () => { geocoded = true; return HttpResponse.json({}) }),
      http.get('/api/geocode/reverse', () => { geocoded = true; return HttpResponse.json({}) }),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    const input = await screen.findByLabelText('Coordinates')
    expect(input).toHaveAccessibleDescription(/Address lookup is turned off in Settings/)

    await user.type(input, 'Anytown USA 00000')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))
    await user.click(screen.getByRole('button', { name: 'Pick map point' }))
    expect(geocoded).toBe(false)
  })

  it('checks the default location again with address lookup off', async () => {
    const requested = mockBriefingRecorder([
      http.get('/api/settings/outside_address_lookup', () =>
        HttpResponse.json({ key: 'outside_address_lookup', value: 'false' })),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByText('GO')
    expect(await screen.findByDisplayValue('HQ')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await waitFor(() => expect(requested).toHaveLength(2))
    expect(requested.at(-1)).toBe('38.8977,-77.0365')
  })

  it('drops the old name when a map point is picked with address lookup off', async () => {
    localStorage.removeItem('weather-recent-locations')
    const requested = mockBriefingRecorder([
      http.get('/api/settings/outside_address_lookup', () =>
        HttpResponse.json({ key: 'outside_address_lookup', value: 'false' })),
    ])
    const { user } = renderWithProviders(<WeatherPage />, { role: 'admin' })
    await screen.findByDisplayValue('HQ')

    await user.click(screen.getByRole('button', { name: 'Pick map point' }))
    expect(screen.getByLabelText('Coordinates')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: /Check Weather/ }))

    await waitFor(() => expect(requested.at(-1)).toBe('38.473400,-99.186600'))
    await waitFor(() => {
      const saved = JSON.parse(localStorage.getItem('weather-recent-locations'))
      expect(saved[0].label).toBe('38.4734, -99.1866')
    })
  })
})
