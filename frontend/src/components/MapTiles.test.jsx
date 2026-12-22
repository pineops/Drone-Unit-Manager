import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { MapTiles } from './MapTiles'

// react-leaflet is stubbed, so the tile layer renders as a stub element.
describe('MapTiles', () => {
  it('shows the map background while the switch is on', async () => {
    render(<MapTiles />)
    expect(await screen.findByTestId('leaflet-tiles')).toBeInTheDocument()
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
  })

  it('fetches no tiles and says why when map backgrounds are off', async () => {
    server.use(http.get('/api/settings/outside_map_tiles', () =>
      HttpResponse.json({ key: 'outside_map_tiles', value: 'false' })))
    render(<MapTiles />)
    expect(await screen.findByRole('note')).toHaveTextContent('Map backgrounds are turned off in Settings.')
    expect(screen.queryByTestId('leaflet-tiles')).not.toBeInTheDocument()
  })

  it('fetches no tiles when the switch cannot be read', async () => {
    server.use(http.get('/api/settings/outside_map_tiles', () => HttpResponse.json({ detail: 'boom' }, { status: 500 })))
    render(<MapTiles />)
    expect(await screen.findByRole('note')).toHaveTextContent('the setting could not be read')
    expect(screen.queryByTestId('leaflet-tiles')).not.toBeInTheDocument()
  })

  it('takes the background away from an open map once the switch is turned off', async () => {
    let value = 'true'
    server.use(http.get('/api/settings/outside_map_tiles', () =>
      HttpResponse.json({ key: 'outside_map_tiles', value })))
    render(<MapTiles recheckMs={30} />)
    expect(await screen.findByTestId('leaflet-tiles')).toBeInTheDocument()

    value = 'false'

    expect(await screen.findByRole('note')).toHaveTextContent('Map backgrounds are turned off in Settings.')
    expect(screen.queryByTestId('leaflet-tiles')).not.toBeInTheDocument()
  })
})
