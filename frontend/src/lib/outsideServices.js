import { useEffect, useState } from 'react'
import { api } from '@/api/client'

// The Settings switches for outside services that receive a location. The
// server checks the same keys before it sends anything; map tiles are fetched
// by the browser, so only the page can honor that switch.
export const ADDRESS_LOOKUP = 'outside_address_lookup'
export const MAP_TILES = 'outside_map_tiles'
export const AVIATION_WEATHER = 'outside_aviation_weather'
export const FORECAST_WEATHER = 'outside_forecast_weather'
export const ADSB = 'outside_adsb'

export const OFF_MESSAGES = {
  [ADDRESS_LOOKUP]: 'Address lookup is turned off in Settings.',
  [MAP_TILES]: 'Map backgrounds are turned off in Settings.',
  [AVIATION_WEATHER]: 'Aviation weather is turned off in Settings.',
  [FORECAST_WEATHER]: 'Forecast weather is turned off in Settings.',
  [ADSB]: 'ADS-B traffic is turned off in Settings.',
}

/**
 * Whether one outside service is on. A switch is on unless an admin turned it
 * off (an unset switch reads as on). When the setting cannot be read, the
 * switches the server enforces stay on; map tiles, which the browser fetches
 * itself, read as 'unreadable' so no tile is requested.
 * @param {string} key - One of the switch keys above.
 * @param {number} [recheckMs] - Read the switch again this often, so a page
 *   left open follows an admin who turns it off elsewhere. 0 reads it once.
 * @returns {boolean|'unreadable'|null} null until the setting has loaded.
 */
export function useOutsideService(key, recheckMs = 0) {
  const [on, setOn] = useState(null)
  useEffect(() => {
    let live = true
    const read = () => api.get(`/settings/${key}`)
      .then(row => { if (live) setOn(row?.value !== 'false') })
      .catch(() => { if (live) setOn(key === MAP_TILES ? 'unreadable' : true) })
    read()
    const timer = recheckMs > 0 ? setInterval(read, recheckMs) : null
    return () => {
      live = false
      if (timer) clearInterval(timer)
    }
  }, [key, recheckMs])
  return on
}
