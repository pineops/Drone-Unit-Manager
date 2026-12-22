import { TileLayer } from 'react-leaflet'
import { MAP_TILES, OFF_MESSAGES, useOutsideService } from '@/lib/outsideServices'

/**
 * The OpenStreetMap background for a map, inside a MapContainer. With map
 * backgrounds off in Settings, or the switch unreadable, the browser fetches no
 * tiles, and a note in the corner says why the map is blank; markers and paths
 * still show. Nothing is fetched until the switch has loaded.
 * The switch is read again every minute: the browser fetches tiles itself, so
 * a map left open stops (its tile layer goes) once an admin turns them off.
 * @param {Object} props
 * @param {string} [props.attribution] - The tile credit line.
 * @param {number} [props.recheckMs] - How often the switch is read again.
 */
export function MapTiles({ attribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', recheckMs = 60000 }) {
  const on = useOutsideService(MAP_TILES, recheckMs)
  if (on === null) return null
  if (on === true) return <TileLayer attribution={attribution} url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
  const why = on === 'unreadable'
    ? 'Map backgrounds are off because the setting could not be read.'
    : OFF_MESSAGES[MAP_TILES]
  // Bottom left, and letting clicks through, so it never covers the zoom buttons.
  return (
    <p role="note" className="pointer-events-none absolute bottom-2 left-2 z-[1000] rounded-md bg-card px-2 py-1 text-xs text-foreground shadow">
      {why} Markers and paths still show.
    </p>
  )
}
