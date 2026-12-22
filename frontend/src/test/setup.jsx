import '@testing-library/jest-dom/vitest'
import { afterAll, afterEach, beforeAll, vi } from 'vitest'
import { cleanup } from '@testing-library/react'
import { server } from './server'

// --- jsdom gaps ---
globalThis.matchMedia ||= (query) => ({
  matches: false, media: query, onchange: null,
  addListener() {}, removeListener() {},
  addEventListener() {}, removeEventListener() {}, dispatchEvent() { return false },
})
// Deliberately inert: jsdom implements neither observer, and nothing under
// test asserts on observation, so the methods only need to exist.
class MockObserver {
  observe() { /* no-op */ }
  unobserve() { /* no-op */ }
  disconnect() { /* no-op */ }
  takeRecords() { return [] }
}
globalThis.ResizeObserver ||= MockObserver
globalThis.IntersectionObserver ||= MockObserver
globalThis.URL.createObjectURL ||= () => 'blob:mock'
globalThis.URL.revokeObjectURL ||= () => {}
Element.prototype.scrollTo ||= () => {}

// --- module stubs for jsdom-incompatible libs ---
// react-leaflet: FlightMap imports MapContainer, TileLayer, Polyline, Marker,
// Popup, Circle, Polygon, useMap; AirspacePage also uses useMapEvents.
vi.mock('react-leaflet', () => {
  const Stub = ({ children }) => <div data-testid="leaflet-stub">{children}</div>
  return {
    MapContainer: Stub, TileLayer: () => <div data-testid="leaflet-tiles" />, Marker: Stub, Popup: Stub,
    Circle: () => null, Polyline: () => null, Polygon: () => null,
    // A test can set globalThis.__leafletMap to a spy map to observe useMap() callers.
    useMap: () => globalThis.__leafletMap ?? ({ fitBounds() {}, setView() {}, getZoom: () => 12, setZoom() {}, on() {}, off() {}, remove() {}, invalidateSize() {}, getContainer: () => document.createElement('div') }),
    useMapEvents: () => ({}),
  }
})
// leaflet: FlightMap uses L.Icon.Default.{prototype,mergeOptions}; pages use L.divIcon.
vi.mock('leaflet', () => ({
  default: {
    icon: () => ({}),
    divIcon: () => ({}),
    Icon: { Default: { mergeOptions() {}, prototype: {} } },
  },
}))
vi.mock('@fullcalendar/react', () => ({ default: () => <div data-testid="fullcalendar-stub" /> }))
vi.mock('@fullcalendar/daygrid', () => ({ default: {} }))
vi.mock('@fullcalendar/timegrid', () => ({ default: {} }))
vi.mock('@fullcalendar/list', () => ({ default: {} }))
vi.mock('@fullcalendar/interaction', () => ({ default: {} }))
vi.mock('recharts', async (orig) => {
  // Keep real chart primitives (BarChart, Bar, XAxis, etc.); only replace
  // ResponsiveContainer so charts mount in jsdom with a non-zero size.
  const actual = await orig()
  return {
    ...actual,
    ResponsiveContainer: ({ children }) => (
      <div data-testid="recharts-stub" style={{ width: 800, height: 400 }}>{children}</div>
    ),
  }
})

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => { server.resetHandlers(); cleanup(); localStorage.clear(); sessionStorage.clear() })
afterAll(() => server.close())
