import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import { api, getSection } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { ownsFlight } from '@/lib/ownership'
import { useToast } from '@/contexts/ToastContext'
import { formatDuration, normalizeDateValue, metersToFeet, mpsToMph, formatTime, utcIsoToZonedInput, fieldToUtcIso, changedFields, flightSavedMessage, showPickerSafely, roundCoord } from '@/lib/utils'
import { sortByName, sortVehicles, sortPilotsActiveFirst, vehicleDisplayName, telemetryLabel } from '@/lib/formatters'
import { ArrowLeft, MapPin, Save, RefreshCw, Loader2, Download } from 'lucide-react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'
import { FlightPathMap } from '@/components/FlightMap'
import LinkedPhotos from '@/components/LinkedPhotos'
import { OperatingCost } from '@/components/OperatingCost'
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from 'recharts'

const tooltipStyle = {
  contentStyle: { background: 'var(--card)', border: '1px solid var(--border-color)', borderRadius: '8px', color: 'var(--fg)' },
}

// Shared control styling so an editable cell occupies the same box as the
// read-only value it replaces.
const CONTROL = 'w-full mt-0.5 px-2 py-1 bg-secondary border border-border rounded-lg text-foreground text-sm'

/** One cell of the flight info grid: a caption above a value or a control.
 *  Pass htmlFor when the cell holds a control, so the caption is a real label. */
function Field({ label, htmlFor, children, className = '' }) {
  const caption = 'block text-xs text-muted-foreground'
  return (
    <div className={className}>
      {htmlFor
        ? <label htmlFor={htmlFor} className={caption}>{label}</label>
        : <p className={caption}>{label}</p>}
      {children}
    </div>
  )
}

/** A Field that swaps a read-only value for a control in place when editing.
 *  The caption becomes a real label only in edit mode (when it fronts a
 *  control); some cells relabel in edit mode via editLabel. */
function EditableField({ editing, label, editLabel, htmlFor, input, display, className }) {
  return (
    <Field label={editing && editLabel ? editLabel : label} htmlFor={editing ? htmlFor : undefined} className={className}>
      {editing ? input : display}
    </Field>
  )
}

/** A datalist-backed text input, used for the serial/attachment cells. */
function PickerInput({ id, list, value, onChange }) {
  return (
    <input
      id={id} list={list} value={value} onChange={onChange}
      onFocus={e => showPickerSafely(e.target)}
      placeholder="Select or type..." className={CONTROL}
    />
  )
}

function TelemetryCharts({ telemetry, flight }) {
  const chartData = telemetry.map(t => ({
    ...t,
    altitude_ft: t.altitude_m == null ? null : Math.round(t.altitude_m * 3.28084),
    speed_mph: t.speed_mps == null ? null : Math.round(t.speed_mps * 2.23694 * 10) / 10,
  }))
  return (
    <div className="space-y-4">
      {(flight.takeoff_lat || chartData.some(p => p.lat)) && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h3 className="text-sm font-semibold text-foreground mb-3">Flight Path</h3>
          <FlightPathMap
            telemetry={chartData}
            takeoffLat={flight.takeoff_lat}
            takeoffLon={flight.takeoff_lon}
            landingLat={flight.landing_lat}
            landingLon={flight.landing_lon}
          />
        </div>
      )}
      <div className="bg-card border border-border rounded-xl p-5">
        <h3 className="text-sm font-semibold text-foreground mb-4">Altitude (ft)</h3>
        <ResponsiveContainer width="100%" height={250}>
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
            <XAxis dataKey="elapsed_s" stroke="var(--muted-fg)" fontSize={11} label={{ value: 'seconds', position: 'bottom', fill: 'var(--muted-fg)', fontSize: 11 }} />
            <YAxis stroke="var(--muted-fg)" fontSize={11} />
            <Tooltip {...tooltipStyle} />
            <Line type="monotone" dataKey="altitude_ft" stroke="#6366f1" strokeWidth={2} dot={false} connectNulls={true} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-card border border-border rounded-xl p-5">
          <h3 className="text-sm font-semibold text-foreground mb-4">Speed (mph)</h3>
          <ResponsiveContainer width="100%" height={250}>
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
              <XAxis dataKey="elapsed_s" stroke="var(--muted-fg)" fontSize={11} />
              <YAxis stroke="var(--muted-fg)" fontSize={11} />
              <Tooltip {...tooltipStyle} />
              <Line type="monotone" dataKey="speed_mph" stroke="#3b82f6" strokeWidth={2} dot={false} connectNulls={true} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className="bg-card border border-border rounded-xl p-5">
          <h3 className="text-sm font-semibold text-foreground mb-4">Battery (%)</h3>
          <ResponsiveContainer width="100%" height={250}>
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
              <XAxis dataKey="elapsed_s" stroke="var(--muted-fg)" fontSize={11} />
              <YAxis stroke="var(--muted-fg)" fontSize={11} domain={[0, 100]} />
              <Tooltip {...tooltipStyle} />
              <Line type="monotone" dataKey="battery_pct" stroke="#10b981" strokeWidth={2} dot={false} connectNulls={true} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  )
}

/** The edit form seeded from a flight; also the shape sent on save. */
function initialEditForm(f) {
  return {
    pilot_id: f.pilot_id || '',
    vehicle_id: f.vehicle_id || '',
    purpose: f.purpose || '',
    date: f.date || '',
    takeoff_time: f.takeoff_time ? utcIsoToZonedInput(f.takeoff_time) : '',
    landing_time: f.landing_time ? utcIsoToZonedInput(f.landing_time) : '',
    duration_seconds: f.duration_seconds || '',
    takeoff_address: f.takeoff_address || '',
    landing_address: f.landing_address || '',
    takeoff_lat: roundCoord(f.takeoff_lat) ?? '',
    takeoff_lon: roundCoord(f.takeoff_lon) ?? '',
    landing_lat: roundCoord(f.landing_lat) ?? '',
    landing_lon: roundCoord(f.landing_lon) ?? '',
    distance_m: f.distance_m ?? '',
    operating_cost: f.operating_cost ?? '',
    case_number: f.case_number || '',
    battery_serial: f.battery_serial || '',
    sensor_package: f.sensor_package || '',
    attachment_top: f.attachment_top || '',
    attachment_bottom: f.attachment_bottom || '',
    attachment_left: f.attachment_left || '',
    attachment_right: f.attachment_right || '',
    carrier: f.carrier || '',
    notes: f.notes || '',
    review_status: f.review_status || 'needs_review',
    counts_toward_totals: f.counts_toward_totals !== false,
  }
}

const NUMBER_FIELDS = ['takeoff_lat', 'takeoff_lon', 'landing_lat', 'landing_lon', 'distance_m', 'operating_cost']

/** "lat, lon", or a dash when either is missing. */
function coordinates(lat, lon) {
  return lat == null || lon == null ? '—' : `${roundCoord(lat)}, ${roundCoord(lon)}`
}

/** Two number inputs in one cell, for a latitude and longitude pair. */
function CoordinateInputs({ prefix, label, lat, lon, onLat, onLon }) {
  return (
    <span className="flex gap-1">
      <input id={`${prefix}-lat`} aria-label={`${label} Latitude`} type="number" step="any" min="-90" max="90"
        placeholder="Lat" value={lat} onChange={e => onLat(e.target.value)} className={CONTROL} />
      <input id={`${prefix}-lon`} aria-label={`${label} Longitude`} type="number" step="any" min="-180" max="180"
        placeholder="Lon" value={lon} onChange={e => onLon(e.target.value)} className={CONTROL} />
    </span>
  )
}

/** Turn the changed fields of the edit form into the PATCH payload: coerce numeric
 *  ids, drop empty strings to null, and convert the zoned time inputs back to UTC.
 *  Only changed fields go, because the form rounds times to the minute, and an edit
 *  that changes a reviewed flight sends it back to the review queue. */
function buildFlightPayload(changes) {
  const data = { ...changes }
  if (data.pilot_id) data.pilot_id = Number.parseInt(data.pilot_id, 10)
  if (data.vehicle_id) data.vehicle_id = Number.parseInt(data.vehicle_id, 10)
  if (data.duration_seconds) data.duration_seconds = Number.parseInt(data.duration_seconds, 10)
  else delete data.duration_seconds
  Object.keys(data).forEach(k => { if (data[k] === '') data[k] = null })
  for (const k of NUMBER_FIELDS) if (data[k] != null) data[k] = Number.parseFloat(data[k])
  if (data.takeoff_time) data.takeoff_time = fieldToUtcIso(data.takeoff_time, 'Takeoff Time')
  if (data.landing_time) data.landing_time = fieldToUtcIso(data.landing_time, 'Landing Time')
  return data
}

/** Load the flight and every list the detail page needs, in one effect.
 *  Aborts the in-flight load on unmount or id change, and guards with an ignore
 *  flag so a slow earlier request cannot resolve after navigation and overwrite
 *  newer data or setState after unmount. */
function useFlightDetail(id) {
  const [flight, setFlight] = useState(null)
  const [telemetry, setTelemetry] = useState([])
  const [pilots, setPilots] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [purposes, setPurposes] = useState([])
  const [batteries, setBatteries] = useState([])
  const [sensors, setSensors] = useState([])
  const [attachments, setAttachments] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let ignore = false
    setLoading(true)
    Promise.all([
      api.get(`/flights/${id}`, { signal }),
      api.get(`/telemetry/flight/${id}`, { signal }).catch(() => []),
      getSection(true, '/pilots/options', [], { signal }),
      getSection(true, '/fleet/options', {}, { signal }),
      getSection(true, '/flights/purposes/list', [], { signal }),
    ]).then(([f, t, p, fleet, pu]) => {
      if (ignore) return
      setFlight(f)
      setTelemetry(Array.isArray(t) ? t : [])
      setPilots(p)
      setVehicles(fleet.vehicles ?? [])
      setPurposes(pu)
      setBatteries(fleet.batteries ?? [])
      setSensors(fleet.sensors ?? [])
      setAttachments(fleet.attachments ?? [])
    }).catch(err => {
      // A superseded load rejects with AbortError; ignore it (a newer load owns the UI).
      if (ignore || err.name === 'AbortError') return
    }).finally(() => {
      if (!ignore) setLoading(false)
    })
    return () => { ignore = true; controller.abort() }
  }, [id])

  return { flight, setFlight, telemetry, setTelemetry, pilots, vehicles, purposes, batteries, sensors, attachments, loading }
}

function FlightActionBar({ flight, editing, isAdmin, canExport, canReview, canEdit, refreshing, onApprove, onRefresh, onEdit, onSave, onCancel }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <Link to="/flights" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="w-4 h-4" /> Back to Flights
      </Link>
      <div className="flex flex-wrap gap-2">
        {flight.has_telemetry && canExport && (
          <>
            <button
              onClick={() => api.download(`/export/flights/${flight.id}/gpx`)}
              className="flex items-center gap-1.5 px-3 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90"
              title="Download flight path as GPX"
            >
              <Download className="w-4 h-4" /> GPX
            </button>
            <button
              onClick={() => api.download(`/export/flights/${flight.id}/kml`)}
              className="flex items-center gap-1.5 px-3 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90"
              title="Download flight path as KML for Google Earth"
            >
              <Download className="w-4 h-4" /> KML
            </button>
          </>
        )}
        {flight.review_status === 'needs_review' && canReview && canEdit && (
          <button onClick={onApprove} className="px-4 py-2 bg-emerald-700 text-white rounded-lg text-sm font-medium hover:opacity-90">
            Approve Flight
          </button>
        )}
        {isAdmin && !editing && (
          <button
            onClick={onRefresh}
            disabled={refreshing || !flight.can_refresh}
            className="flex items-center gap-2 px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed"
            title={flight.can_refresh
              ? "Fetch latest data from the drone's provider API for this flight"
              : "This drone has no connected API to refresh from"}
          >
            {refreshing ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
            Refresh from API
          </button>
        )}
        {canEdit && (editing ? (
          <>
            <button onClick={onSave} className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <Save className="w-4 h-4" /> Save
            </button>
            <button onClick={onCancel} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
              Cancel
            </button>
          </>
        ) : (
          <button onClick={onEdit} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
            Edit
          </button>
        ))}
      </div>
    </div>
  )
}

/** The badges beside the flight heading: id, review status, telemetry-sync
 *  toggle (with flights.review), data source. */
function FlightInfoHeader({ flight, canReview, onToggleTelemetry }) {
  return (
    <div className="flex items-center gap-3 mb-4">
      <div className="w-12 h-12 shrink-0 rounded-xl bg-primary/15 flex items-center justify-center text-primary">
        <QuadcopterIcon className="w-6 h-6" />
      </div>
      <div className="min-w-0">
        <h2 className="text-xl font-bold text-foreground">Flight on {flight.date || 'Unknown Date'}</h2>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm text-muted-foreground">
          {flight.external_id && <span className="font-mono text-xs bg-secondary px-2 py-0.5 rounded" title={flight.external_id}>ID: {flight.external_id.slice(0, 12)}{flight.external_id.length > 12 ? '...' : ''}</span>}
          <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${
            flight.review_status === 'needs_review' ? 'bg-warning-bg text-warning' : 'bg-success-bg text-success'
          }`}>{flight.review_status === 'needs_review' ? 'Needs Review' : 'Reviewed'}</span>
          {canReview && telemetryLabel(flight) && (
            <button
              onClick={onToggleTelemetry}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium cursor-pointer transition-colors ${
                flight.has_telemetry
                  ? 'bg-success-bg text-success hover:bg-emerald-500/25'
                  : 'bg-zinc-500/15 text-muted-foreground hover:bg-zinc-500/25'
              }`}
              title={flight.telemetry_synced ? 'Click to let sync look for telemetry again' : 'Click to stop sync looking for telemetry'}
            >
              <span className={`w-2 h-2 rounded-full ${flight.has_telemetry ? 'bg-emerald-400' : 'bg-zinc-500'}`} />
              {telemetryLabel(flight)}
            </button>
          )}
          {flight.data_source && (
            <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-medium bg-info-bg text-info">
              {flight.data_source.replaceAll('_', ' ').replaceAll(/\b\w/g, c => c.toUpperCase())}
            </span>
          )}
          {flight.api_provider && <span>Source: {flight.api_provider}</span>}
        </div>
      </div>
    </div>
  )
}

/** The battery-serial read-only value: a link to the battery when the serial
 *  matches one in the fleet, otherwise the bare serial (or a dash when unset). */
function batterySerialDisplay(flight, batteries) {
  if (!flight.battery_serial) return '—'
  const bat = batteries.find(b => b.serial_number === flight.battery_serial)
  return bat
    ? <Link to={`/fleet/batteries/${bat.id}`} className="text-primary hover:underline">{flight.battery_serial}</Link>
    : flight.battery_serial
}

/** A sensor or attachment value as a link: to the item's detail page when the
 *  stored value is its serial (or ends in "(serial)", as synced names do),
 *  otherwise to that Fleet tab. A dash when unset. */
function equipmentLink(value, items, detailPath, tab) {
  if (!value) return '—'
  const item = items.find(i => i.serial_number && (value === i.serial_number || value.endsWith(`(${i.serial_number})`)))
  return <Link to={item ? `${detailPath}/${item.id}` : `/fleet?tab=${tab}`} className="text-primary hover:underline">{value}</Link>
}

/** The always-present cells of the info grid (pilot through carrier). Returns a
 *  fragment so each cell stays a direct child of the grid. */
function FlightCoreFields({ editing, canReassign, flight, editForm, setEditForm, pilots, vehicles, purposes, batteries, sensors }) {
  const set = (patch) => setEditForm({ ...editForm, ...patch })
  return (
    <>
      <EditableField editing={editing && canReassign} label="Pilot" htmlFor="pilot"
        input={
          <select id="pilot" value={editForm.pilot_id} onChange={e => set({ pilot_id: e.target.value })} className={CONTROL}>
            <option value="">Unassigned</option>
            {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
        }
        display={<p className="text-sm text-foreground">{flight.pilot_id ? <Link to={`/pilots/${flight.pilot_id}`} className="text-primary hover:underline">{flight.pilot_name || 'Unassigned'}</Link> : (flight.pilot_name || 'Unassigned')}</p>}
      />

      <EditableField editing={editing} label="Vehicle" htmlFor="vehicle"
        input={
          <select id="vehicle" value={editForm.vehicle_id} onChange={e => set({ vehicle_id: e.target.value })} className={CONTROL}>
            <option value="">Unassigned</option>
            {sortVehicles(vehicles).map(v => <option key={v.id} value={v.id}>{vehicleDisplayName(v)}</option>)}
          </select>
        }
        display={<p className="text-sm text-foreground">{flight.vehicle_id ? <Link to={`/fleet/vehicles/${flight.vehicle_id}`} className="text-primary hover:underline">{flight.vehicle_name || '—'}</Link> : (flight.vehicle_name || '—')}</p>}
      />

      <EditableField editing={editing} label="Purpose" htmlFor="purpose"
        input={
          <select id="purpose" value={editForm.purpose} onChange={e => set({ purpose: e.target.value })} className={CONTROL}>
            <option value="">None</option>
            {sortByName(purposes, 'name').map(p => <option key={p.id} value={p.name}>{p.name}</option>)}
          </select>
        }
        display={<p className="text-sm text-foreground">{flight.purpose ? <Link to={`/flights?purpose=${encodeURIComponent(flight.purpose)}`} className="text-primary hover:underline">{flight.purpose}</Link> : '—'}</p>}
      />

      <EditableField editing={editing} label="Duration" editLabel="Duration (seconds)" htmlFor="duration-seconds"
        input={<input id="duration-seconds" type="number" value={editForm.duration_seconds} onChange={e => set({ duration_seconds: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{formatDuration(flight.duration_seconds)}</p>}
      />

      <EditableField editing={editing} label="Takeoff Time" htmlFor="takeoff-time"
        input={<input id="takeoff-time" type="datetime-local" value={editForm.takeoff_time} onChange={e => set({ takeoff_time: e.target.value })} className={CONTROL} />}
        display={<p className="text-foreground">{formatTime(flight.takeoff_time)}</p>}
      />

      <EditableField editing={editing} label="Landing Time" htmlFor="landing-time"
        input={<input id="landing-time" type="datetime-local" value={editForm.landing_time} onChange={e => set({ landing_time: e.target.value })} className={CONTROL} />}
        display={<p className="text-foreground">{formatTime(flight.landing_time)}</p>}
      />

      <EditableField editing={editing} label="Takeoff" htmlFor="takeoff-address-location"
        input={<input id="takeoff-address-location" type="text" value={editForm.takeoff_address} onChange={e => set({ takeoff_address: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{flight.takeoff_address || '—'}</p>}
      />

      <EditableField editing={editing} label="Landing" htmlFor="landing-address-location"
        input={<input id="landing-address-location" type="text" maxLength={500} value={editForm.landing_address} onChange={e => set({ landing_address: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{flight.landing_address || '—'}</p>}
      />

      {/* Telemetry-derived, so read-only in both modes. */}
      <Field label="Max Altitude">
        <p className="text-sm text-foreground">{flight.max_altitude_m ? `${metersToFeet(flight.max_altitude_m)} ft` : '—'}</p>
      </Field>

      <Field label="Max Speed">
        <p className="text-sm text-foreground">{flight.max_speed_mps ? `${mpsToMph(flight.max_speed_mps)} mph` : '—'}</p>
      </Field>

      <EditableField editing={editing} label="Case #" htmlFor="case-number"
        input={<input id="case-number" type="text" value={editForm.case_number} onChange={e => set({ case_number: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{flight.case_number || '—'}</p>}
      />

      <EditableField editing={editing} label="Battery Serial" htmlFor="battery-serial"
        input={
          <>
            <PickerInput id="battery-serial" list="detail-battery-list" value={editForm.battery_serial} onChange={e => set({ battery_serial: e.target.value })} />
            <datalist id="detail-battery-list">
              {batteries.map(b => <option key={b.id} value={b.serial_number}>{b.name}</option>)}
            </datalist>
          </>
        }
        display={<p className="text-sm text-foreground">{batterySerialDisplay(flight, batteries)}</p>}
      />

      <EditableField editing={editing} label="Sensor Package" htmlFor="sensor-package"
        input={
          <>
            <PickerInput id="sensor-package" list="detail-sensor-list" value={editForm.sensor_package} onChange={e => set({ sensor_package: e.target.value })} />
            <datalist id="detail-sensor-list">
              {sensors.map(s => <option key={s.id} value={s.serial_number}>{s.name}</option>)}
            </datalist>
          </>
        }
        display={<p className="text-sm text-foreground">{equipmentLink(flight.sensor_package, sensors, '/fleet/sensors', 'sensors')}</p>}
      />

      <EditableField editing={editing} label="Carrier(s)" htmlFor="carriers"
        input={<input id="carriers" type="text" value={editForm.carrier} onChange={e => set({ carrier: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{flight.carrier || '—'}</p>}
      />

      <EditableField editing={editing} label="Takeoff Coordinates"
        input={<CoordinateInputs prefix="takeoff-coord" label="Takeoff" lat={editForm.takeoff_lat} lon={editForm.takeoff_lon}
          onLat={v => set({ takeoff_lat: v })} onLon={v => set({ takeoff_lon: v })} />}
        display={<p className="text-sm text-foreground">{coordinates(flight.takeoff_lat, flight.takeoff_lon)}</p>}
      />

      <EditableField editing={editing} label="Landing Coordinates"
        input={<CoordinateInputs prefix="landing-coord" label="Landing" lat={editForm.landing_lat} lon={editForm.landing_lon}
          onLat={v => set({ landing_lat: v })} onLon={v => set({ landing_lon: v })} />}
        display={<p className="text-sm text-foreground">{coordinates(flight.landing_lat, flight.landing_lon)}</p>}
      />

      <EditableField editing={editing} label="Distance" editLabel="Distance (m)" htmlFor="distance-m"
        input={<input id="distance-m" type="number" step="any" min="0" value={editForm.distance_m} onChange={e => set({ distance_m: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground">{flight.distance_m == null ? '—' : `${flight.distance_m} m`}</p>}
      />

      <EditableField editing={editing} label="Operating Cost" editLabel="Operating Cost ($)" htmlFor="operating-cost"
        input={<input id="operating-cost" type="number" step="0.01" min="0" value={editForm.operating_cost} onChange={e => set({ operating_cost: e.target.value })} className={CONTROL} />}
        display={<p className="text-sm text-foreground"><OperatingCost flight={flight} /></p>}
      />
    </>
  )
}

/** The conditional trailing cells: date, attachments, review status, unit
 *  totals, notes. Returns a fragment so each stays a direct grid child. */
function FlightExtraFields({ editing, canReview, flight, editForm, setEditForm, attachments }) {
  const set = (patch) => setEditForm({ ...editForm, ...patch })
  return (
    <>
      {/* Date is shown in the heading when viewing, so this cell is the
          spacer the view already had; editing puts the date control in it
          rather than displacing anything below. */}
      {editing ? (
        <Field label="Date" htmlFor="date">
          <input id="date" type="date" value={editForm.date}
            onChange={e => set({ date: e.target.value })}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setEditForm(prev => ({ ...prev, date: n })) }}
            className={CONTROL} />
        </Field>
      ) : (
        <div><p className="text-xs text-muted-foreground">&nbsp;</p></div>
      )}

      {(editing || flight.attachment_top || flight.attachment_bottom || flight.attachment_left || flight.attachment_right) && (
        <>
          <EditableField editing={editing} label="Attachment (TOP)" htmlFor="attachment-top"
            input={
              <>
                <PickerInput id="attachment-top" list="detail-attach-list" value={editForm.attachment_top} onChange={e => set({ attachment_top: e.target.value })} />
                <datalist id="detail-attach-list">
                  {attachments.map(a => <option key={a.id} value={a.serial_number}>{a.name}</option>)}
                </datalist>
              </>
            }
            display={<p className="text-sm text-foreground">{equipmentLink(flight.attachment_top, attachments, '/fleet/attachments', 'attachments')}</p>}
          />
          <EditableField editing={editing} label="Attachment (BOTTOM)" htmlFor="attachment-bottom"
            input={<PickerInput id="attachment-bottom" list="detail-attach-list" value={editForm.attachment_bottom} onChange={e => set({ attachment_bottom: e.target.value })} />}
            display={<p className="text-sm text-foreground">{equipmentLink(flight.attachment_bottom, attachments, '/fleet/attachments', 'attachments')}</p>}
          />
          <EditableField editing={editing} label="Attachment (LEFT)" htmlFor="attachment-left"
            input={<PickerInput id="attachment-left" list="detail-attach-list" value={editForm.attachment_left} onChange={e => set({ attachment_left: e.target.value })} />}
            display={<p className="text-sm text-foreground">{equipmentLink(flight.attachment_left, attachments, '/fleet/attachments', 'attachments')}</p>}
          />
          <EditableField editing={editing} label="Attachment (RIGHT)" htmlFor="attachment-right"
            input={<PickerInput id="attachment-right" list="detail-attach-list" value={editForm.attachment_right} onChange={e => set({ attachment_right: e.target.value })} />}
            display={<p className="text-sm text-foreground">{equipmentLink(flight.attachment_right, attachments, '/fleet/attachments', 'attachments')}</p>}
          />
        </>
      )}

      {/* Review status is a badge beside the heading when viewing. Editing puts
          it in the trailing gap of the attachment row, which is empty in both
          modes, so it costs no extra row and still displaces nothing. */}
      {editing && canReview && (
        <Field label="Status" htmlFor="status">
          <select id="status" value={editForm.review_status} onChange={e => set({ review_status: e.target.value })} className={CONTROL}>
            <option value="needs_review">Needs Review</option>
            <option value="reviewed">Reviewed</option>
          </select>
        </Field>
      )}

      {/* Per-flight override of the pilot-level rule, for a one-off that is
          not the unit's own activity: a vendor demo flown by one of ours, a
          test flight. Shown when editing, and when viewing only if it is
          off, so a flight missing from the totals says why. */}
      {((editing && canReview) || flight.counts_toward_totals === false) && (
        <EditableField editing={editing && canReview} label="Unit totals" htmlFor="counts-toward-totals"
          input={
            <span className="flex items-center gap-2 mt-1.5 text-sm text-foreground">
              <input
                id="counts-toward-totals"
                type="checkbox"
                checked={editForm.counts_toward_totals !== false}
                onChange={e => set({ counts_toward_totals: e.target.checked })}
                className="rounded border-border"
              />
              <span>Counts</span>
            </span>
          }
          display={<span className="px-2 py-0.5 text-xs rounded-full bg-warning-bg text-warning">Not counted</span>}
        />
      )}

      {(editing || flight.notes) && (
        <EditableField editing={editing} label="Notes" htmlFor="notes" className="col-span-2 md:col-span-4"
          input={<textarea id="notes" value={editForm.notes} onChange={e => set({ notes: e.target.value })} className={`${CONTROL} h-20 resize-none`} />}
          display={<p className="text-sm text-foreground">{flight.notes}</p>}
        />
      )}
    </>
  )
}

/** The flight info card: heading badges plus the two-mode field grid. */
function FlightInfoCard({ flight, editing, editForm, setEditForm, canReview, canReassign, onToggleTelemetry, pilots, vehicles, purposes, batteries, sensors, attachments }) {
  return (
    <div className="bg-card border border-border rounded-xl p-6">
      <FlightInfoHeader flight={flight} canReview={canReview} onToggleTelemetry={onToggleTelemetry} />

      {/* One grid for both modes: every cell keeps its position when editing,
          and swaps its read-only value for a control in place. */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 border-t border-border pt-4">
        <FlightCoreFields editing={editing} canReassign={canReassign} flight={flight} editForm={editForm} setEditForm={setEditForm}
          pilots={pilots} vehicles={vehicles} purposes={purposes} batteries={batteries} sensors={sensors} />
        <FlightExtraFields editing={editing} canReview={canReview} flight={flight} editForm={editForm} setEditForm={setEditForm} attachments={attachments} />
      </div>
    </div>
  )
}

export default function FlightDetailPage() {
  const { id } = useParams()
  const toast = useToast()
  const { flight, setFlight, telemetry, setTelemetry, pilots, vehicles, purposes, batteries, sensors, attachments, loading } = useFlightDetail(id)
  const [editing, setEditing] = useState(false)
  const [editForm, setEditForm] = useState({})
  const [refreshing, setRefreshing] = useState(false)
  const [refreshResult, setRefreshResult] = useState(null)
  const { user, isAdmin, can, level, canRecord } = useAuth()
  const canReview = can('flights.review')

  const handleSave = async () => {
    let payload
    try { payload = buildFlightPayload(changedFields(initialEditForm(flight), editForm)) } catch (err) {
      toast.error(err.message) // a takeoff or landing time the clocks skip
      return
    }
    if (Object.keys(payload).length === 0) {
      setEditing(false)
      return
    }
    try {
      const updated = await api.patch(`/flights/${id}`, payload)
      toast.success(flightSavedMessage(flight, updated))
      setFlight(updated)
      setEditing(false)
    } catch (err) { toast.error(err.message) }
  }

  const handleApprove = async () => {
    try {
      const updated = await api.patch(`/flights/${id}`, { review_status: 'reviewed', pilot_confirmed: true })
      toast.success('Flight approved')
      setFlight(updated)
    } catch (err) { toast.error(err.message) }
  }

  const handleRefresh = async () => {
    setRefreshing(true)
    setRefreshResult(null)
    try {
      const result = await api.post(`/flights/${flight.id}/refresh`, {})
      setRefreshResult(result)
      toast.success(`Refreshed: ${result.updated_fields.length} fields updated, ${result.telemetry_points} telemetry points`)
      const [fData, tData] = await Promise.all([
        api.get(`/flights/${id}`),
        api.get(`/telemetry/flight/${id}`).catch(() => []),
      ])
      setFlight(fData)
      setTelemetry(tData)
    } catch (err) {
      toast.error(err.message)
    } finally {
      setRefreshing(false)
    }
  }

  const handleToggleTelemetry = async () => {
    const nextValue = !flight.telemetry_synced
    try {
      await api.patch(`/flights/${flight.id}/telemetry-status`, { telemetry_synced: nextValue })
      const updated = await api.get(`/flights/${id}`)
      setFlight(updated)
      toast.success(`Telemetry ${nextValue ? 'marked as synced' : 'marked as pending'}`)
    } catch (err) { toast.error(err.message) }
  }

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  if (!flight) return <div className="text-center text-muted-foreground py-12">Flight not found</div>

  return (
    <div className="space-y-6">
      <FlightActionBar
        flight={flight} editing={editing} isAdmin={isAdmin} refreshing={refreshing}
        canExport={can('reports.export')} canReview={canReview}
        canEdit={canRecord('flights.edit', ownsFlight(user, flight))}
        onApprove={handleApprove} onRefresh={handleRefresh}
        onEdit={() => { setEditForm(initialEditForm(flight)); setEditing(true) }}
        onSave={handleSave}
        onCancel={() => { setEditing(false); setEditForm(initialEditForm(flight)) }}
      />

      {refreshResult && (
        <div className="bg-blue-500/10 border border-blue-500/30 text-info rounded-lg p-4">
          <p className="font-medium mb-1">API Refresh Result</p>
          <p className="text-sm">Updated: {refreshResult.updated_fields.join(', ') || 'none'}</p>
          <p className="text-sm">Telemetry points: {refreshResult.telemetry_points}</p>
          <p className="text-sm mt-1 text-xs text-muted-foreground">API keys returned: {refreshResult.api_keys_returned?.join(', ')}</p>
        </div>
      )}

      <FlightInfoCard
        flight={flight} editing={editing} editForm={editForm} setEditForm={setEditForm}
        canReview={canReview} canReassign={level('flights.edit') === 'all'} onToggleTelemetry={handleToggleTelemetry}
        pilots={pilots} vehicles={vehicles} purposes={purposes}
        batteries={batteries} sensors={sensors} attachments={attachments}
      />

      {telemetry.length > 0 && (
        <TelemetryCharts telemetry={telemetry} flight={flight} />
      )}

      {telemetry.length === 0 && (
        <>
          {flight.takeoff_lat && (
            <div className="bg-card border border-border rounded-xl p-4">
              <h3 className="text-sm font-semibold text-foreground mb-3">Flight Location</h3>
              <FlightPathMap takeoffLat={flight.takeoff_lat} takeoffLon={flight.takeoff_lon} height="300px" />
            </div>
          )}
          <div className="bg-card border border-border rounded-xl p-8 text-center text-muted-foreground">
            <MapPin className="w-8 h-8 mx-auto mb-2 opacity-50" />
            <p>No telemetry data available for this flight.</p>
            <p className="text-xs mt-1">{flight.can_refresh
              ? 'Click "Refresh from API" to fetch telemetry data.'
              : 'This flight was entered by hand or imported without a flight path.'}</p>
          </div>
        </>
      )}

      <LinkedPhotos entityType="flight" entityId={id} />
    </div>
  )
}
