import { describe, it, expect } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import OutsideServicesCard from './OutsideServicesCard'

describe('OutsideServicesCard', () => {
  it('starts every switch on, says what each receives, and saves a change', async () => {
    let saved = null
    server.use(
      http.get('/api/settings', () => HttpResponse.json([{ key: 'outside_adsb', value: 'false' }])),
      http.put('/api/settings/bulk', async ({ request }) => { saved = await request.json(); return HttpResponse.json({ ok: true }) }),
    )
    const { user } = renderWithProviders(<OutsideServicesCard />, { role: 'admin' })

    const lookup = await screen.findByRole('checkbox', { name: /Address lookup/ })
    expect(lookup).toBeChecked()
    expect(lookup).toHaveAccessibleDescription(/Receives: Typed addresses/)
    expect(screen.getByRole('checkbox', { name: /ADS-B traffic/ })).not.toBeChecked()

    await user.click(screen.getByRole('checkbox', { name: /Map backgrounds/ }))
    await user.click(screen.getByRole('button', { name: 'Save Outside Services' }))
    await waitFor(() => expect(saved).not.toBeNull())
    expect(saved).toContainEqual({ key: 'outside_map_tiles', value: 'false' })
    expect(saved).toContainEqual({ key: 'outside_address_lookup', value: 'true' })
    expect(await screen.findByRole('status')).toHaveTextContent('Outside services saved.')
  })
})
