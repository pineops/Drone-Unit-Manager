import { TileLayer } from 'react-leaflet'
import { MAP_TILES, OFF_MESSAGES, useOutsideService } from '@/lib/outsideServices'

/**
 * The OpenStreetMap background for a map, inside a MapContainer. With map
 * backgrounds off in Settings the browser fetches no tiles, and a note says why
 * the map is blank; markers and paths still show. Nothing is fetched until the
 * switch has loaded.
 * @param {Object} props
 * @param {string} [props.attribution] - The tile credit line.
 */
export function MapTiles({ attribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }) {
  const on = useOutsideService(MAP_TILES)
  if (on === null) return null
  if (on) return <TileLayer attribution={attribution} url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
  return (
    <p role="note" className="absolute left-2 top-2 z-[1000] rounded-md bg-card px-2 py-1 text-xs text-foreground shadow">
      {OFF_MESSAGES[MAP_TILES]} Markers and paths still show.
    </p>
  )
}
