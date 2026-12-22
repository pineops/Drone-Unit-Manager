import { useEffect, useState } from 'react'
import { Globe } from 'lucide-react'
import { api } from '@/api/client'
import { ADDRESS_LOOKUP, ADSB, AVIATION_WEATHER, FORECAST_WEATHER, MAP_TILES } from '@/lib/outsideServices'

const BUTTON_CLASS = 'px-3 py-1.5 rounded-lg text-sm font-medium bg-primary text-primary-foreground disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring'

// Each outside service that receives a location, with what it is sent.
const SERVICES = [
  { key: ADDRESS_LOOKUP, label: 'Address lookup (Nominatim, OpenStreetMap)',
    sends: 'Typed addresses, map points, and flight takeoff and landing points to fill in addresses.' },
  { key: MAP_TILES, label: 'Map backgrounds (OpenStreetMap tiles)',
    sends: 'The area and zoom of every map, requested by each browser.' },
  { key: AVIATION_WEATHER, label: 'Aviation weather (aviationweather.gov)',
    sends: 'The Weather page location, to find the nearest METAR station, its METAR and its TAF.' },
  { key: FORECAST_WEATHER, label: 'Forecast weather (Open-Meteo)',
    sends: 'The Weather page location, for current conditions and the hourly forecast.' },
  { key: ADSB, label: 'ADS-B traffic (adsb.lol)',
    sends: 'The Airspace search point and radius.' },
]

/**
 * Settings > General card, admins only: one switch per outside service that
 * receives a location. All start on. Turning one off stops the app sending to
 * it; the pages that use it say it is off.
 * @param {Object} props
 * @param {Function} [props.onSaved] - Called with the saved values, keyed by setting.
 */
export default function OutsideServicesCard({ onSaved }) {
  const [values, setValues] = useState(null)
  const [message, setMessage] = useState({ ok: true, text: '' })
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api.get('/settings').then(rows => {
      const map = Object.fromEntries(SERVICES.map(s => [s.key, 'true']))
      for (const row of rows) if (row.key in map && row.value === 'false') map[row.key] = 'false'
      setValues(map)
    }).catch(err => setMessage({ ok: false, text: `Could not load the outside services: ${err.message}` }))
  }, [])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setMessage({ ok: true, text: '' })
    try {
      await api.put('/settings/bulk', SERVICES.map(s => ({ key: s.key, value: values[s.key] })))
      setMessage({ ok: true, text: 'Outside services saved.' })
      onSaved?.(values)
    } catch (err) {
      setMessage({ ok: false, text: err.message })
    } finally { setSaving(false) }
  }

  return (
    <section aria-labelledby="outside-services-heading" className="bg-card border border-border rounded-xl p-6 space-y-4">
      <h3 id="outside-services-heading" className="text-lg font-semibold text-foreground flex items-center gap-2">
        <Globe className="w-5 h-5" aria-hidden="true" /> Outside Services
      </h3>
      <p className="text-sm text-muted-foreground">
        These services outside this server receive locations. Turn one off to stop sending to it; the pages that use it
        say so. The user manual lists what each one receives.
      </p>
      {!values && message.text && <p role="alert" className="text-sm text-destructive">{message.text}</p>}
      {values && (
        <form onSubmit={save} className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="sr-only">Outside services that receive locations</legend>
            {SERVICES.map(s => (
              <div key={s.key} className="flex items-start gap-3 py-1">
                <input id={s.key} type="checkbox" className="h-5 w-5 mt-0.5 shrink-0"
                  checked={values[s.key] !== 'false'} aria-describedby={`${s.key}-sends`}
                  onChange={e => setValues(v => ({ ...v, [s.key]: e.target.checked ? 'true' : 'false' }))} />
                <div>
                  <label htmlFor={s.key} className="text-sm text-foreground">{s.label}</label>
                  <p id={`${s.key}-sends`} className="text-xs text-muted-foreground">Receives: {s.sends}</p>
                </div>
              </div>
            ))}
          </fieldset>
          <button type="submit" disabled={saving} className={BUTTON_CLASS}>
            {saving ? 'Saving...' : 'Save Outside Services'}
          </button>
          {message.text && (
            <p role={message.ok ? 'status' : 'alert'} className={`text-sm ${message.ok ? 'text-emerald-400' : 'text-destructive'}`}>
              {message.text}
            </p>
          )}
        </form>
      )}
    </section>
  )
}
