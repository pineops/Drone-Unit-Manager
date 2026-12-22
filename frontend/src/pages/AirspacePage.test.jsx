import { describe, it, expect } from 'vitest'
import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import AirspacePage from './AirspacePage'
import { aircraftIconHtml } from '@/lib/aircraft'

// react-leaflet is globally stubbed (MapContainer -> data-testid="leaflet-stub",
// useMapEvents -> {}). Mount endpoint:
//   GET /settings  (resolveOrgLocation; .catch swallowed)
// /adsb/nearby only fires after a map click or manual Refresh once a point is
// selected. With no selected point the initial overlay prompt shows. Radius and
// refresh-interval selects are local-state interactions.

function mockSettings(impl) {
  server.use(http.get('/api/settings', impl || (() => HttpResponse.json([]))))
}

describe('AirspacePage', () => {
  it('renders without crashing under the leaflet stub', async () => {
    mockSettings()
    renderWithProviders(<AirspacePage />, { role: 'admin' })
    expect(await screen.findByTestId('leaflet-stub')).toBeInTheDocument()
  })

  it('isolates the map area so overlays stay under the fixed page header', async () => {
    mockSettings()
    renderWithProviders(<AirspacePage />, { role: 'admin' })
    const map = await screen.findByTestId('leaflet-stub')
    expect(map.parentElement.parentElement).toHaveClass('relative', 'isolate')
  })

  it('shows the initial "click the map" prompt and control bar', async () => {
    mockSettings(() => HttpResponse.json([
      { key: 'org_default_lat', value: '38.9' },
      { key: 'org_default_lon', value: '-77.0' },
    ]))
    renderWithProviders(<AirspacePage />, { role: 'admin' })
    expect(await screen.findByText('Click anywhere on the map')).toBeInTheDocument()
    // Control bar with the altitude legend and the radius selector.
    expect(screen.getByText('Altitude')).toBeInTheDocument()
    expect(screen.getByLabelText('Radius')).toBeInTheDocument()
  })

  it('renders when /settings 500s (error swallowed, defaults to US center)', async () => {
    mockSettings(() => HttpResponse.json({ detail: 'boom' }, { status: 500 }))
    renderWithProviders(<AirspacePage />, { role: 'admin' })
    expect(await screen.findByTestId('leaflet-stub')).toBeInTheDocument()
    expect(screen.getByText('Click anywhere on the map')).toBeInTheDocument()
  })

  it('changes the search radius via the radius select (local state)', async () => {
    mockSettings()
    const { user } = renderWithProviders(<AirspacePage />, { role: 'admin' })
    await screen.findByTestId('leaflet-stub')

    const radius = screen.getByLabelText('Radius')
    await user.selectOptions(radius, '200')
    expect(radius).toHaveValue('200')
  })

  it('a string track never reaches the icon HTML', () => {
    const html = aircraftIconHtml('45deg);background:url(x', '#fff')
    expect(html).toContain('rotate(0deg)')
    expect(html).not.toContain('url(x')
  })

  it('a numeric track rotates the icon', () => {
    expect(aircraftIconHtml(90, '#fff')).toContain('rotate(90deg)')
  })

  it('sends no location and says why while ADS-B is off', async () => {
    let asked = false
    mockSettings()
    server.use(
      http.get('/api/settings/outside_adsb', () => HttpResponse.json({ key: 'outside_adsb', value: 'false' })),
      http.get('/api/adsb/nearby', () => { asked = true; return HttpResponse.json({ aircraft: [] }) }),
    )
    renderWithProviders(<AirspacePage />, { role: 'admin' })
    expect(await screen.findByText(/ADS-B traffic is turned off in Settings/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Refresh/ })).toBeDisabled()
    expect(screen.queryByText('Click anywhere on the map')).not.toBeInTheDocument()
    expect(asked).toBe(false)
  })
})
