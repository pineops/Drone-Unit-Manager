import { useState, useEffect, useRef } from 'react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { changedFields, flightSavedMessage, formatDistance, formatDuration, normalizeDateValue, showPickerSafely, fieldToUtcIso } from '@/lib/utils'
import { ownsFlight } from '@/lib/ownership'
import { sortByName, sortVehicles, sortPilotsActiveFirst, vehicleDisplayName, telemetryLabel } from '@/lib/formatters'
import { Plus, Search, CheckCircle, ChevronUp, ChevronDown, Pencil, X, Check, Download, Loader2, Copy, Trash2, History } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Modal } from '@/components/ui/Modal'
import { OperatingCost } from '@/components/OperatingCost'
import { RecentlyDeletedModal } from '@/components/RecentlyDeletedModal'

// The most flights one bulk delete takes (the server refuses more): one page.
const BULK_DELETE_MAX = 100

const FLIGHT_NUMBER_FIELDS = ['takeoff_lat', 'takeoff_lon', 'landing_lat', 'landing_lon', 'distance_m', 'operating_cost']

/** A labelled input in the Add Flight grid. */
function ModalInput({ id, label, value, onChange, ...props }) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-foreground mb-1">{label}</label>
      <input id={id} value={value} onChange={e => onChange(e.target.value)} {...props}
        className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
    </div>
  )
}

function FlightModal({ pilots, vehicles, purposes, batteries, sensors, attachments, onSave, onClose, initial, ownPilotId, canAssignAny }) {
  // Below edit at All a user may only log flights for their own pilot record.
  const choosable = canAssignAny ? pilots : pilots.filter(p => p.id === ownPilotId)
  const toast = useToast()
  const keepsInitialPilot = initial?.pilot_id && (canAssignAny || initial.pilot_id === ownPilotId)
  const defaultPilot = canAssignAny ? null : ownPilotId
  const startPilot = keepsInitialPilot ? initial.pilot_id : defaultPilot
  // When `initial` is provided (Duplicate), pre-fill the reusable fields and
  // leave the flight-specific ones (date, times, duration) blank.
  const [form, setForm] = useState(() => ({
    pilot_id: startPilot ? String(startPilot) : '',
    vehicle_id: initial?.vehicle_id ? String(initial.vehicle_id) : '',
    date: '', takeoff_time: '', landing_time: '',
    duration_seconds: '',
    purpose: initial?.purpose || '',
    takeoff_address: initial?.takeoff_address || '',
    landing_address: '',
    takeoff_lat: '', takeoff_lon: '', landing_lat: '', landing_lon: '',
    distance_m: '', operating_cost: '',
    case_number: '',
    notes: '',
    battery_serial: initial?.battery_serial || '',
    sensor_package: initial?.sensor_package || '',
    attachment_top: initial?.attachment_top || '',
    attachment_bottom: initial?.attachment_bottom || '',
    attachment_left: initial?.attachment_left || '',
    attachment_right: initial?.attachment_right || '',
    carrier: initial?.carrier || '',
  }))
  const [saving, setSaving] = useState(false)
  const [preflightWarnings, setPreflightWarnings] = useState([])

  // Fetch non-blocking pre-flight warnings (overdue maintenance, expired
  // registration, non-active status) whenever the selected vehicle changes.
  useEffect(() => {
    if (!form.vehicle_id) { setPreflightWarnings([]); return }
    let active = true
    api.get(`/flights/preflight-check?vehicle_id=${form.vehicle_id}`)
      .then(r => { if (active) setPreflightWarnings(r.warnings || []) })
      .catch(() => { if (active) setPreflightWarnings([]) })
    return () => { active = false }
  }, [form.vehicle_id])

  const handleSubmit = async (e) => {
    e.preventDefault()
    const data = { ...form }
    if (data.pilot_id) data.pilot_id = Number.parseInt(data.pilot_id, 10)
    else delete data.pilot_id
    if (data.vehicle_id) data.vehicle_id = Number.parseInt(data.vehicle_id, 10)
    else delete data.vehicle_id
    if (data.duration_seconds) data.duration_seconds = Number.parseInt(data.duration_seconds, 10)
    else delete data.duration_seconds
    Object.keys(data).forEach(k => { if (data[k] === '') delete data[k] })
    for (const k of FLIGHT_NUMBER_FIELDS) if (k in data) data[k] = Number.parseFloat(data[k])
    // The time inputs are wall clock in the display zone; the API stores UTC.
    // A missing date or duration is filled from the times by the API.
    try {
      if (data.takeoff_time) data.takeoff_time = fieldToUtcIso(data.takeoff_time, 'Takeoff Time')
      if (data.landing_time) data.landing_time = fieldToUtcIso(data.landing_time, 'Landing Time')
    } catch (err) {
      toast.error(err.message) // a time the clocks skip
      return
    }
    setSaving(true)
    try { await onSave(data) } finally { setSaving(false) }
  }

  return (
    <Modal open onClose={onClose} title="Add Flight" className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="pilot" className="block text-sm font-medium text-foreground mb-1">Pilot</label>
              <select id="pilot" value={form.pilot_id} onChange={e => setForm({...form, pilot_id: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                <option value="">Select pilot...</option>
                {sortPilotsActiveFirst(choosable).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="vehicle" className="block text-sm font-medium text-foreground mb-1">Vehicle</label>
              <select id="vehicle" value={form.vehicle_id} onChange={e => setForm({...form, vehicle_id: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                <option value="">Select vehicle...</option>
                {sortVehicles(vehicles).map(v => <option key={v.id} value={v.id}>{vehicleDisplayName(v)}</option>)}
              </select>
            </div>
          </div>
          {preflightWarnings.length > 0 && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2">
              <p className="text-xs font-semibold text-warning mb-1">Pre-flight warnings for this vehicle</p>
              <ul className="list-disc list-inside space-y-0.5">
                {preflightWarnings.map(w => <li key={w} className="text-xs text-warning">{w}</li>)}
              </ul>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="date" className="block text-sm font-medium text-foreground mb-1">Date</label>
              <input id="date" type="date" value={form.date} onChange={e => setForm({...form, date: e.target.value})}
                onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({...prev, date: n})) }}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="duration-seconds" className="block text-sm font-medium text-foreground mb-1">Duration (seconds)</label>
              <input id="duration-seconds" type="number" min="0" value={form.duration_seconds} onChange={e => setForm({...form, duration_seconds: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
          </div>
          <div>
            <label htmlFor="purpose" className="block text-sm font-medium text-foreground mb-1">Purpose</label>
            <select id="purpose" value={form.purpose} onChange={e => setForm({...form, purpose: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
              <option value="">Select purpose...</option>
              {sortByName(purposes, 'name').map(p => <option key={p.id} value={p.name}>{p.name}</option>)}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <ModalInput id="takeoff-time" label="Takeoff Time" type="datetime-local" value={form.takeoff_time} onChange={v => setForm({...form, takeoff_time: v})} />
            <ModalInput id="landing-time" label="Landing Time" type="datetime-local" value={form.landing_time} onChange={v => setForm({...form, landing_time: v})} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <ModalInput id="takeoff-address" label="Takeoff Address" type="text" maxLength={500} value={form.takeoff_address} onChange={v => setForm({...form, takeoff_address: v})} />
            <ModalInput id="landing-address" label="Landing Address" type="text" maxLength={500} value={form.landing_address} onChange={v => setForm({...form, landing_address: v})} />
            <ModalInput id="takeoff-lat" label="Takeoff Latitude" type="number" step="any" min="-90" max="90" value={form.takeoff_lat} onChange={v => setForm({...form, takeoff_lat: v})} />
            <ModalInput id="takeoff-lon" label="Takeoff Longitude" type="number" step="any" min="-180" max="180" value={form.takeoff_lon} onChange={v => setForm({...form, takeoff_lon: v})} />
            <ModalInput id="landing-lat" label="Landing Latitude" type="number" step="any" min="-90" max="90" value={form.landing_lat} onChange={v => setForm({...form, landing_lat: v})} />
            <ModalInput id="landing-lon" label="Landing Longitude" type="number" step="any" min="-180" max="180" value={form.landing_lon} onChange={v => setForm({...form, landing_lon: v})} />
            <ModalInput id="distance-m" label="Distance (m)" type="number" step="any" min="0" value={form.distance_m} onChange={v => setForm({...form, distance_m: v})} />
            <ModalInput id="operating-cost" label="Operating Cost ($)" type="number" step="0.01" min="0" value={form.operating_cost} onChange={v => setForm({...form, operating_cost: v})} />
          </div>
          <div>
            <label htmlFor="case-number" className="block text-sm font-medium text-foreground mb-1">Case Number</label>
            <input id="case-number" type="text" value={form.case_number} onChange={e => setForm({...form, case_number: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="battery" className="block text-sm font-medium text-foreground mb-1">Battery</label>
              <input id="battery" list="battery-list" value={form.battery_serial} onChange={e => setForm({...form, battery_serial: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              <datalist id="battery-list">
                {(batteries || []).map(b => <option key={b.id} value={b.serial_number}>{b.name}</option>)}
              </datalist>
            </div>
            <div>
              <label htmlFor="sensor-package" className="block text-sm font-medium text-foreground mb-1">Sensor Package</label>
              <input id="sensor-package" list="sensor-list" value={form.sensor_package} onChange={e => setForm({...form, sensor_package: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              <datalist id="sensor-list">
                {(sensors || []).map(s => <option key={s.id} value={s.serial_number}>{s.name}</option>)}
              </datalist>
            </div>
            <div>
              <label htmlFor="attachment-top" className="block text-sm font-medium text-foreground mb-1">Attachment (Top)</label>
              <input id="attachment-top" list="attach-list" value={form.attachment_top} onChange={e => setForm({...form, attachment_top: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              <datalist id="attach-list">
                {(attachments || []).map(a => <option key={a.id} value={a.serial_number}>{a.name}</option>)}
              </datalist>
            </div>
            <div>
              <label htmlFor="attachment-bottom" className="block text-sm font-medium text-foreground mb-1">Attachment (Bottom)</label>
              <input id="attachment-bottom" list="attach-list" value={form.attachment_bottom} onChange={e => setForm({...form, attachment_bottom: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="attachment-left" className="block text-sm font-medium text-foreground mb-1">Attachment (Left)</label>
              <input id="attachment-left" list="attach-list" value={form.attachment_left} onChange={e => setForm({...form, attachment_left: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="attachment-right" className="block text-sm font-medium text-foreground mb-1">Attachment (Right)</label>
              <input id="attachment-right" list="attach-list" value={form.attachment_right} onChange={e => setForm({...form, attachment_right: e.target.value})}
                onFocus={e => showPickerSafely(e.target)}
                placeholder="Select or type..."
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
          </div>
          <div>
            <label htmlFor="carrier" className="block text-sm font-medium text-foreground mb-1">Carrier(s)</label>
            <input id="carrier" type="text" value={form.carrier} onChange={e => setForm({...form, carrier: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>
          <div>
            <label htmlFor="flight-notes" className="block text-sm font-medium text-foreground mb-1">Notes</label>
            <textarea id="flight-notes" value={form.notes} maxLength={5000} onChange={e => setForm({...form, notes: e.target.value})}
              rows={2} className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm resize-none" />
          </div>
          <div className="flex gap-2 pt-2">
            <button type="submit" disabled={saving} className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2">{saving ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Add Flight'}</button>
            <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm">Cancel</button>
          </div>
        </form>
    </Modal>
  )
}

// Ascending/descending chevron shown on the active sort column header.
function SortIndicator({ column, sortKey, sortDir }) {
  if (sortKey !== column) return null
  return sortDir === 'asc'
    ? <ChevronUp className="w-3 h-3 inline ml-1" />
    : <ChevronDown className="w-3 h-3 inline ml-1" />
}

// The active filters as query params. Only set params that are present so the
// backend sees a clean query string. The list and the CSV export share them.
function filterParams({ filterDateFrom, filterDateTo, filterPilotId, filterVehicleId, filterPurpose, statusFilter, query }) {
  const qp = new URLSearchParams()
  if (filterDateFrom) qp.set('date_from', filterDateFrom)
  if (filterDateTo) qp.set('date_to', filterDateTo)
  if (filterPilotId) qp.set('pilot_id', filterPilotId)
  if (filterVehicleId) qp.set('vehicle_id', filterVehicleId)
  if (filterPurpose) qp.set('purpose', filterPurpose)
  if (statusFilter && statusFilter !== 'all') qp.set('review_status', statusFilter)
  // Search runs on the server, so it covers every flight, not just the page in view.
  if (query) qp.set('search', query)
  return qp
}

// Build the /flights request path from the active filters, sort and page.
function buildFlightsPath({ sortKey, sortDir, page, ...filters }) {
  const qp = filterParams(filters)
  qp.set('sort', sortKey)
  qp.set('order', sortDir)
  qp.set('page', page)
  qp.set('per_page', 100)
  const qs = qp.toString()
  return qs ? `/flights?${qs}` : '/flights'
}

/** The inline edit row's form, seeded from a flight. Review status needs
 *  flights.review; other edits do not carry it. */
function rowEditForm(flight, canReview) {
  return {
    pilot_id: flight.pilot_id || '',
    purpose: flight.purpose || '',
    date: flight.date || '',
    duration_seconds: flight.duration_seconds || '',
    ...(canReview ? { review_status: flight.review_status || 'needs_review' } : {}),
  }
}

/** The PATCH body for an inline edit. A duration cannot be cleared, so an emptied
 *  field drops out rather than being sent; an emptied date is sent as null. */
function rowEditPayload(changed) {
  const data = { ...changed }
  if ('pilot_id' in data) data.pilot_id = data.pilot_id ? Number.parseInt(data.pilot_id, 10) : null
  if (data.date === '') data.date = null
  if (data.duration_seconds) data.duration_seconds = Number.parseInt(data.duration_seconds, 10)
  else delete data.duration_seconds
  return data
}

export default function FlightsPage() {
  const [flights, setFlights] = useState([])
  const [pilots, setPilots] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [purposes, setPurposes] = useState([])
  const [batteries, setBatteries] = useState([])
  const [sensors, setSensors] = useState([])
  const [attachments, setAttachments] = useState([])
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [modal, setModal] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [sortKey, setSortKey] = useState('date')
  const [sortDir, setSortDir] = useState('desc')
  const { user, can, level, canRecord } = useAuth()
  const canReview = can('flights.review')
  const canCreate = can('flights.create')
  const canBulkEdit = level('flights.edit') === 'all'
  const canBulkDelete = level('flights.delete') === 'all'
  const canDelete = can('flights.delete')
  const [showDeleted, setShowDeleted] = useState(false)
  const toast = useToast()

  // Status filter: 'all' | 'needs_review' | 'reviewed'
  const [statusFilter, setStatusFilter] = useState('all')

  // Date range and dropdown filters
  const [filterDateFrom, setFilterDateFrom] = useState('')
  const [filterDateTo, setFilterDateTo] = useState('')
  const [filterPilotId, setFilterPilotId] = useState('')
  const [filterVehicleId, setFilterVehicleId] = useState('')
  const [filterPurpose, setFilterPurpose] = useState(() => {
    try { return new URLSearchParams(globalThis.location.search).get('purpose') || '' } catch { return '' }
  })

  // Pagination state
  const [page, setPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)
  const [total, setTotal] = useState(0)
  const [reviewCount, setReviewCount] = useState(0)

  // Inline editing state
  const [editingId, setEditingId] = useState(null)
  const [editForm, setEditForm] = useState({})
  const [showBulkApproveConfirm, setShowBulkApproveConfirm] = useState(false)
  // Bulk selection (needs flights.review): a Set of selected flight ids + action state.
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [bulkBusy, setBulkBusy] = useState(false)
  const bulkControlsOff = bulkBusy || selectedIds.size === 0
  const bulkReason = selectedIds.size === 0 ? 'Select flights first' : undefined
  const overDeleteCap = selectedIds.size > BULK_DELETE_MAX
  const [showBulkDeleteConfirm, setShowBulkDeleteConfirm] = useState(false)
  // The flight a row's delete control is asking to confirm.
  const [deleteTarget, setDeleteTarget] = useState(null)
  // A bulk edit staged for confirmation: {title, message, confirmLabel, body}.
  const [bulkConfirm, setBulkConfirm] = useState(null)

  const toggleSort = (key) => {
    if (sortKey === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortKey(key); setSortDir('asc') }
    setPage(1)
  }

  // Search once typing pauses, from the first page.
  useEffect(() => {
    const timer = setTimeout(() => { setQuery(search.trim()); setPage(1) }, 300)
    return () => clearTimeout(timer)
  }, [search])

  const abortRef = useRef(null)

  const load = () => {
    // Abort any in-flight load and tag this one, so a slow earlier request can't
    // resolve after a newer filter change and overwrite the table with stale data.
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const { signal } = controller
    setSelectedIds(new Set())  // never act on rows hidden by a filter/page change

    const path = buildFlightsPath({
      filterDateFrom, filterDateTo, filterPilotId, filterVehicleId, filterPurpose, statusFilter, query, sortKey, sortDir, page,
    })

    Promise.all([
      api.get(path, { signal }),
      api.get('/pilots/options', { signal }),
      api.get('/fleet/options', { signal }),
      api.get('/flights/purposes/list', { signal }),
      api.get('/flights/count?review_status=needs_review', { signal }),
    ]).then(([data, p, fleet, pu, rc]) => {
      // Guard against a request that resolved just before being superseded: only
      // the most recent load is allowed to write state.
      if (abortRef.current !== controller) return
      setFlights(data.flights || [])
      setTotal(data.total || 0)
      setTotalPages(data.total_pages || 1)
      setPilots(p); setVehicles(fleet.vehicles); setPurposes(pu); setBatteries(fleet.batteries); setSensors(fleet.sensors); setAttachments(fleet.attachments)
      setReviewCount(rc.count || 0)
    }).catch(err => {
      // A superseded load rejects with AbortError; ignore it (a newer load owns the UI).
      if (err.name === 'AbortError' || abortRef.current !== controller) return
      setError(err.message)
    }).finally(() => {
      if (abortRef.current === controller) setLoading(false)
    })
  }

  useEffect(() => { load() }, [filterDateFrom, filterDateTo, filterPilotId, filterVehicleId, filterPurpose, statusFilter, query, sortKey, sortDir, page])

  const handleSave = async (data) => {
    try {
      await api.post('/flights', data)
      toast.success('Flight added')
      setModal(false)
      load()
    } catch (err) { toast.error(err.message) }
  }

  const handleBulkApprove = async (ids) => {
    try {
      await api.post('/flights/bulk-update', {
        flight_ids: ids, review_status: 'reviewed', pilot_confirmed: true
      })
      toast.success(`${ids.length} flight(s) marked reviewed`)
      load()
    } catch (err) { toast.error(err.message) }
  }

  const startEditing = (flight) => {
    setEditingId(flight.id)
    setEditForm(rowEditForm(flight, canReview))
  }

  const cancelEditing = () => {
    setEditingId(null)
    setEditForm({})
  }

  const saveEditing = async () => {
    // Only changed fields go: an edit that changes a reviewed flight sends it back
    // to the review queue, so an untouched form must change nothing.
    const flight = flights.find(f => f.id === editingId)
    const data = rowEditPayload(changedFields(rowEditForm(flight, canReview), editForm))
    if (Object.keys(data).length === 0) {
      cancelEditing()
      return
    }
    try {
      const updated = await api.patch(`/flights/${editingId}`, data)
      toast.success(flightSavedMessage(flight, updated))
      setEditingId(null)
      setEditForm({})
      load()
    } catch (err) { toast.error(err.message) }
  }

  const handleExport = async () => {
    try {
      // The file holds the flights the filters select, on every page.
      const qs = filterParams({
        filterDateFrom, filterDateTo, filterPilotId, filterVehicleId, filterPurpose, statusFilter, query,
      }).toString()
      await api.download(qs ? `/export/flights/csv?${qs}` : '/export/flights/csv')
    } catch (err) { toast.error(err.message) }
  }

  // Filters, search and sort are all applied by the server.
  const filtered = flights

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>

  // Approve button acts on the visible page (after search), so base it on the
  // `filtered` set rather than the unfiltered flights list.
  const needsReview = filtered.filter(f => f.review_status === 'needs_review')
  const needsReviewCount = reviewCount

  // Bulk selection helpers (supervisor-only). Selection clears on every load()
  // (filter/page change or after an op), so we never act on rows you can't see.
  const toggleRow = (id) => setSelectedIds(prev => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const toggleSelectAll = () => setSelectedIds(prev => (
    filtered.length > 0 && filtered.every(f => prev.has(f.id)) ? new Set() : new Set(filtered.map(f => f.id))
  ))
  // A bulk edit sets one field on every selected row at once. On 2026-09-03 a
  // purpose picked from the dropdown overwrote 97 flights in a single click,
  // with nothing shown before or after. Summarising what is about to be
  // replaced, and how much of it is a real change, puts that in front of the
  // click instead of in a backup diff.
  const summariseBulk = (currentLabel, alreadyMatches) => {
    const selected = flights.filter(f => selectedIds.has(f.id))
    const changing = selected.filter(f => !alreadyMatches(f))
    const counts = new Map()
    for (const f of changing) {
      const was = currentLabel(f) || '(none)'
      counts.set(was, (counts.get(was) || 0) + 1)
    }
    const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1])
    const shown = ranked.slice(0, 6).map(([was, n]) => `${was} (${n})`).join(', ')
    const rest = ranked.length > 6 ? `, and ${ranked.length - 6} more` : ''
    return { total: selectedIds.size, changing: changing.length, breakdown: shown + rest }
  }

  const stageBulkUpdate = ({ title, confirmLabel, body, noun, target, currentLabel, alreadyMatches }) => {
    const { total, changing, breakdown } = summariseBulk(currentLabel, alreadyMatches)
    const message = changing === 0
      ? `All ${total} selected flight(s) already have ${noun} "${target}". Nothing will change.`
      : `Set ${noun} to "${target}" on ${total} selected flight(s). ${changing} will change, replacing: ${breakdown}.`
    setBulkConfirm({ title, confirmLabel, body, message })
  }

  const confirmBulkPurpose = (purpose) => stageBulkUpdate({
    title: 'Set Purpose', confirmLabel: 'Set Purpose', body: { purpose },
    noun: 'the purpose', target: purpose,
    currentLabel: f => f.purpose,
    alreadyMatches: f => (f.purpose || '') === purpose,
  })

  const confirmBulkPilot = (pilotId) => stageBulkUpdate({
    title: 'Reassign Pilot', confirmLabel: 'Reassign', body: { pilot_id: pilotId },
    noun: 'the pilot', target: pilots.find(p => p.id === pilotId)?.full_name || `#${pilotId}`,
    currentLabel: f => f.pilot_name,
    alreadyMatches: f => f.pilot_id === pilotId,
  })

  const confirmBulkReviewed = () => stageBulkUpdate({
    title: 'Mark Reviewed', confirmLabel: 'Mark Reviewed',
    body: { review_status: 'reviewed', pilot_confirmed: true },
    noun: 'the review status', target: 'reviewed',
    currentLabel: f => f.review_status,
    alreadyMatches: f => f.review_status === 'reviewed' && f.pilot_confirmed,
  })

  const runBulkUpdate = async (body) => {
    setBulkBusy(true)
    try {
      await api.post('/flights/bulk-update', { flight_ids: [...selectedIds], ...body })
      toast.success(`${selectedIds.size} flight(s) updated`)
      load()
    } catch (err) { toast.error(err.message) } finally { setBulkBusy(false) }
  }
  const runBulkDelete = async () => {
    setBulkBusy(true)
    try {
      await api.post('/flights/bulk-delete', { flight_ids: [...selectedIds] }, { timeout: 120000 })
      toast.success(`${selectedIds.size} flight(s) moved to Deleted`)
      load()
    } catch (err) { toast.error(err.message) } finally { setBulkBusy(false) }
  }

  const runDelete = async () => {
    try {
      await api.delete(`/flights/${deleteTarget.id}`, { timeout: 120000 })
      toast.success('Flight moved to Deleted')
      load()
    } catch (err) { toast.error(err.message) }
  }

  // Capped and clipped: a native select is as wide as its longest option (E-14).
  const selectCls = "max-w-64 truncate px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
  const inputCls = "px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"

  return (
    <div className="space-y-4">
      {error && <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-4 mb-4">{error}</div>}
      {/* Status filter toggle */}
      <div className="flex items-center gap-2">
        {['all', 'needs_review', 'reviewed'].map(s => (
          <button key={s} onClick={() => { setStatusFilter(s); setPage(1) }}
            className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
              statusFilter === s
                ? 'bg-primary text-primary-foreground'
                : 'bg-secondary text-secondary-foreground hover:bg-accent/30'
            }`}>
            {{ all: 'All', needs_review: `Needs Review (${needsReviewCount})`, reviewed: 'Reviewed' }[s]}
          </button>
        ))}
      </div>

      {/* Filters row */}
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="date-from" className="block text-xs text-muted-foreground mb-1">Date From</label>
          <input id="date-from" type="date" value={filterDateFrom} onChange={e => { setFilterDateFrom(e.target.value); setPage(1) }}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setFilterDateFrom(n); setPage(1) } }} className={inputCls} />
        </div>
        <div>
          <label htmlFor="date-to" className="block text-xs text-muted-foreground mb-1">Date To</label>
          <input id="date-to" type="date" value={filterDateTo} onChange={e => { setFilterDateTo(e.target.value); setPage(1) }}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setFilterDateTo(n); setPage(1) } }} className={inputCls} />
        </div>
        <div>
          <label htmlFor="pilot-1" className="block text-xs text-muted-foreground mb-1">Pilot</label>
          <select id="pilot-1" value={filterPilotId} onChange={e => { setFilterPilotId(e.target.value); setPage(1) }} className={selectCls}>
            <option value="">All Pilots</option>
            {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="vehicle-1" className="block text-xs text-muted-foreground mb-1">Vehicle</label>
          <select id="vehicle-1" value={filterVehicleId} onChange={e => { setFilterVehicleId(e.target.value); setPage(1) }} className={selectCls}>
            <option value="">All Vehicles</option>
            {sortVehicles(vehicles).map(v => <option key={v.id} value={v.id}>{vehicleDisplayName(v)}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="purpose-1" className="block text-xs text-muted-foreground mb-1">Purpose</label>
          <select id="purpose-1" value={filterPurpose} onChange={e => { setFilterPurpose(e.target.value); setPage(1) }} className={selectCls}>
            <option value="">All Purposes</option>
            <option value="__none__">No Purpose</option>
            {sortByName(purposes, 'name').map(p => <option key={p.id} value={p.name}>{p.name}</option>)}
          </select>
        </div>
      </div>

      {/* Search + actions */}
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input aria-label="Search flights" type="text" placeholder="Search flights..." value={search} onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        <div className="flex gap-2 flex-wrap">
          {canDelete && (
            <button onClick={() => setShowDeleted(true)}
              className="flex items-center gap-2 px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <History className="w-4 h-4" aria-hidden="true" /> Deleted
            </button>
          )}
          {can('reports.export') && (
            <button onClick={handleExport}
              className="flex items-center gap-2 px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <Download className="w-4 h-4" /> Export CSV
            </button>
          )}
          {needsReview.length > 0 && canReview && (
            <button
              onClick={() => setShowBulkApproveConfirm(true)}
              className="flex items-center gap-2 px-4 py-2 bg-emerald-700 text-white rounded-lg text-sm font-medium hover:opacity-90"
            >
              <CheckCircle className="w-4 h-4" /> Approve Page ({needsReview.length})
            </button>
          )}
          {canCreate && (
            <button onClick={() => setModal(true)} className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <Plus className="w-4 h-4" /> Add Flight
            </button>
          )}
        </div>
      </div>

      {canReview && (
        <div className="sticky top-14 lg:top-16 z-30 flex items-center gap-3 flex-wrap bg-card border border-primary/30 rounded-lg px-4 py-2">
          <span className="text-sm font-medium text-foreground">{selectedIds.size} selected</span>
          {/* Kept in place (only hidden) once rows are ticked, so the bar does not reflow. */}
          <span className={`text-xs text-muted-foreground ${selectedIds.size > 0 ? 'invisible' : ''}`}>Select flights to use these actions</span>
          {canBulkEdit && <select disabled={bulkControlsOff} title={bulkReason} value="" aria-label="Reassign pilot for selected flights"
            onChange={e => { if (e.target.value) confirmBulkPilot(Number.parseInt(e.target.value, 10)) }}
            className="max-w-64 truncate px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm">
            <option value="">Reassign pilot…</option>
            {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>}
          {canBulkEdit && <select disabled={bulkControlsOff} title={bulkReason} value="" aria-label="Set purpose for selected flights"
            onChange={e => { if (e.target.value) confirmBulkPurpose(e.target.value) }}
            className="max-w-64 truncate px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm">
            <option value="">Set purpose…</option>
            {sortByName(purposes, 'name').map(p => <option key={p.id} value={p.name}>{p.name}</option>)}
          </select>}
          <button disabled={bulkControlsOff} title={bulkReason} onClick={confirmBulkReviewed}
            className="px-3 py-1 bg-emerald-700 text-white rounded text-sm font-medium hover:opacity-90 disabled:opacity-50">Mark reviewed</button>
          {canBulkDelete && <button disabled={bulkControlsOff || overDeleteCap} title={bulkReason}
            aria-describedby={overDeleteCap ? 'bulk-delete-cap' : undefined} onClick={() => setShowBulkDeleteConfirm(true)}
            className="px-3 py-1 bg-destructive text-destructive-foreground rounded text-sm font-medium hover:opacity-90 disabled:opacity-50">Delete</button>}
          {canBulkDelete && overDeleteCap && (
            <span id="bulk-delete-cap" role="status" className="text-xs text-foreground">
              Delete takes at most {BULK_DELETE_MAX} flights at a time.
            </span>
          )}
          <button disabled={bulkControlsOff} title={bulkReason} onClick={() => setSelectedIds(new Set())} className="ml-auto text-sm text-muted-foreground hover:text-foreground">Clear</button>
        </div>
      )}

      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              {canReview && (
                <th className="px-4 py-3 w-10">
                  <input type="checkbox" aria-label="Select all flights on this page"
                    checked={filtered.length > 0 && filtered.every(f => selectedIds.has(f.id))}
                    onChange={toggleSelectAll} className="rounded border-border" />
                </th>
              )}
              <th className="text-left px-4 py-3 font-medium text-muted-foreground">Flight ID</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('date')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('date'))() } }} tabIndex={0}>
                Date<SortIndicator column="date" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('pilot_name')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('pilot_name'))() } }} tabIndex={0}>
                Pilot<SortIndicator column="pilot_name" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none hidden md:table-cell" onClick={() => toggleSort('vehicle_name')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('vehicle_name'))() } }} tabIndex={0}>
                Vehicle<SortIndicator column="vehicle_name" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none hidden md:table-cell" onClick={() => toggleSort('purpose')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('purpose'))() } }} tabIndex={0}>
                Purpose<SortIndicator column="purpose" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('duration_seconds')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('duration_seconds'))() } }} tabIndex={0}>
                Duration<SortIndicator column="duration_seconds" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none hidden lg:table-cell" onClick={() => toggleSort('distance_m')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('distance_m'))() } }} tabIndex={0}>
                Distance<SortIndicator column="distance_m" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Cost</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Location</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('review_status')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('review_status'))() } }} tabIndex={0}>
                Status<SortIndicator column="review_status" sortKey={sortKey} sortDir={sortDir} />
              </th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground w-20">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map(f => editingId === f.id ? (
              <FlightEditRow key={f.id} f={f} editForm={editForm} setEditForm={setEditForm}
                pilots={pilots} purposes={purposes} onSave={saveEditing} onCancel={cancelEditing} selectable={canReview}
                canReview={canReview} canReassign={level('flights.edit') === 'all'} />
            ) : (
              <tr key={f.id} className="border-b border-border/50 hover:bg-accent/30 transition-colors">
                {canReview && (
                  <td className="px-4 py-3">
                    <input type="checkbox" aria-label={`Select flight ${f.external_id || f.id}`}
                      checked={selectedIds.has(f.id)} onChange={() => toggleRow(f.id)} className="rounded border-border" />
                  </td>
                )}
                <td className="px-4 py-3 text-xs font-mono" title={f.external_id || ''}>
                  <Link to={`/flights/${f.id}`} className="text-primary hover:underline">{f.external_id ? f.external_id.slice(0, 8) : `#${f.id}`}</Link>
                </td>
                <td className="px-4 py-3 text-foreground">{f.date || '—'}</td>
                <td className="px-4 py-3 text-foreground">
                  {f.pilot_id ? <Link to={`/pilots/${f.pilot_id}`} className="text-primary hover:underline">{f.pilot_name}</Link> : (f.pilot_name || <span className="text-warning">Unassigned</span>)}
                </td>
                <td className="px-4 py-3 text-foreground hidden md:table-cell">
                  {f.vehicle_id ? <Link to={`/fleet/vehicles/${f.vehicle_id}`} className="text-primary hover:underline">{f.vehicle_name}</Link> : (f.vehicle_name || '—')}
                </td>
                <td className="px-4 py-3 text-foreground hidden md:table-cell">{f.purpose || <span className="text-warning">None</span>}</td>
                <td className="px-4 py-3 text-right text-foreground">{formatDuration(f.duration_seconds)}</td>
                <td className="px-4 py-3 text-right text-foreground whitespace-nowrap hidden lg:table-cell">{formatDistance(f.distance_m)}</td>
                <td className="px-4 py-3 text-right text-foreground whitespace-nowrap hidden lg:table-cell"><OperatingCost flight={f} /></td>
                <td className="px-4 py-3 text-foreground truncate max-w-[200px] hidden lg:table-cell">{f.takeoff_address || f.landing_address || '—'}</td>
                <td className="px-4 py-3">
                  <div className="flex flex-col gap-0.5 items-start">
                    {(() => {
                      const badgeCls = `inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${
                        f.review_status === 'needs_review' ? 'bg-warning-bg text-warning' : 'bg-success-bg text-success'
                      }`
                      const label = f.review_status === 'needs_review' ? 'Needs Review' : 'Reviewed'
                      if (canReview) {
                        const next = f.review_status === 'reviewed' ? 'needs_review' : 'reviewed'
                        const nextLabel = next === 'reviewed' ? 'Reviewed' : 'Needs Review'
                        return (
                          <button type="button" onClick={async (e) => { e.stopPropagation(); try { await api.patch(`/flights/${f.id}/review-status`, { review_status: next }); load() } catch (err) { toast.error(err.message) } }}
                            className={`${badgeCls} min-h-6 items-center cursor-pointer hover:brightness-110`} title={`Click to mark ${nextLabel}`}>{label}</button>
                        )
                      }
                      return <span className={badgeCls}>{label}</span>
                    })()}
                    {(() => {
                      const label = telemetryLabel(f)
                      if (!label) return null
                      const cls = `text-[10px] leading-none ${f.has_telemetry ? 'text-success' : 'text-muted-foreground'}`
                      return canReview
                        ? <button type="button" onClick={async (e) => { e.stopPropagation(); try { await api.patch(`/flights/${f.id}/telemetry-status`, { telemetry_synced: !f.telemetry_synced }); load() } catch (err) { toast.error(err.message) } }} className={`${cls} min-h-6 inline-flex items-center cursor-pointer hover:text-foreground`} title={f.telemetry_synced ? 'Click to let sync look for telemetry again' : 'Click to stop sync looking for telemetry'}>{label}</button>
                        : <span className={cls}>{label}</span>
                    })()}
                  </div>
                </td>
                <td className="px-4 py-3 text-right">
                  <div className="flex items-center justify-end gap-1">
                    {canCreate && (
                      <button onClick={() => setModal({
                        pilot_id: f.pilot_id, vehicle_id: f.vehicle_id, purpose: f.purpose,
                        takeoff_address: f.takeoff_address, battery_serial: f.battery_serial,
                        sensor_package: f.sensor_package, attachment_top: f.attachment_top,
                        attachment_bottom: f.attachment_bottom, attachment_left: f.attachment_left,
                        attachment_right: f.attachment_right, carrier: f.carrier,
                      })} title="Duplicate (same pilot, vehicle, purpose)" aria-label="Duplicate" className="p-1.5 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30">
                        <Copy className="w-4 h-4" />
                      </button>
                    )}
                    {canRecord('flights.edit', ownsFlight(user, f)) && (
                      <button onClick={() => startEditing(f)} title="Edit" aria-label="Edit" className="p-1.5 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30">
                        <Pencil className="w-4 h-4" />
                      </button>
                    )}
                    {canRecord('flights.delete', ownsFlight(user, f)) && (
                      <button onClick={() => setDeleteTarget(f)} title="Delete" aria-label={`Delete flight ${f.external_id || f.id}`} className="p-1.5 text-muted-foreground hover:text-destructive rounded hover:bg-destructive/10">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && <tr><td colSpan={canReview ? 12 : 11} className="px-4 py-12 text-center text-muted-foreground">No flights found</td></tr>}
          </tbody>
        </table>
        </div>
        <div className="flex items-center justify-between px-4 py-3 border-t border-border">
          <span className="text-sm text-muted-foreground">
            Showing {total === 0 ? 0 : ((page-1)*100)+1}-{Math.min(page*100, total)} of {total} flights
          </span>
          <div className="flex gap-2">
            <button disabled={page <= 1} onClick={() => setPage(p => p-1)} className="px-3 py-1 text-sm bg-secondary rounded-lg disabled:opacity-40">Previous</button>
            <span className="px-3 py-1 text-sm">Page {page} of {totalPages}</span>
            <button disabled={page >= totalPages} onClick={() => setPage(p => p+1)} className="px-3 py-1 text-sm bg-secondary rounded-lg disabled:opacity-40">Next</button>
          </div>
        </div>
      </div>

      {modal && <FlightModal initial={modal === true ? null : modal} ownPilotId={user?.pilot_id ?? null} canAssignAny={level('flights.edit') === 'all'} pilots={pilots} vehicles={vehicles} purposes={purposes} batteries={batteries} sensors={sensors} attachments={attachments} onSave={handleSave} onClose={() => setModal(false)} />}

      <ConfirmDialog
        open={showBulkApproveConfirm}
        onClose={() => setShowBulkApproveConfirm(false)}
        onConfirm={() => handleBulkApprove(needsReview.map(f => f.id))}
        title="Approve Page Flights"
        message={`Are you sure you want to approve the ${needsReview.length} flights that need review on this page?`}
        confirmLabel="Approve Page"
        confirmVariant="primary"
      />

      <ConfirmDialog
        open={bulkConfirm !== null}
        onClose={() => setBulkConfirm(null)}
        onConfirm={() => runBulkUpdate(bulkConfirm.body)}
        title={bulkConfirm?.title}
        message={bulkConfirm?.message || ''}
        confirmLabel={bulkConfirm?.confirmLabel}
        confirmVariant="primary"
      />

      <ConfirmDialog
        open={showBulkDeleteConfirm}
        onClose={() => setShowBulkDeleteConfirm(false)}
        onConfirm={runBulkDelete}
        title="Delete Flights"
        message={`Move ${selectedIds.size} selected flight(s) to Deleted? They leave every list, total and report, and keep their telemetry and links. A supervisor can restore them from Deleted.`}
        confirmLabel="Delete"
        confirmVariant="danger"
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={runDelete}
        title="Delete Flight"
        message="Move this flight to Deleted? It leaves every list, total and report, and keeps its telemetry and links. It can be restored from Deleted."
        confirmLabel="Delete"
        confirmVariant="danger"
      />

      <RecentlyDeletedModal
        kind="flights"
        open={showDeleted}
        onClose={() => setShowDeleted(false)}
        onChanged={load}
        purgeNote="Its telemetry and its photo, media and incident links are removed, and it cannot be recovered."
        heldLabel="Held evidence"
      />
    </div>
  )
}

function FlightEditRow({ f, editForm, setEditForm, pilots, purposes, onSave, onCancel, selectable, canReview, canReassign }) {
  return (
    <tr className="border-b border-border/50 bg-accent/20">
      {selectable && <td className="px-4 py-2" />}
      <td className="px-4 py-2 text-foreground text-xs font-mono" title={f.external_id || ''}>{f.external_id ? f.external_id.slice(0, 8) : '—'}</td>
      <td className="px-4 py-2">
        <input type="date" value={editForm.date} onChange={e => setEditForm({...editForm, date: e.target.value})}
          onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setEditForm(prev => ({...prev, date: n})) }}
          className="w-full px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm" />
      </td>
      <td className="px-4 py-2">
        {canReassign ? (
          <select aria-label="Pilot for this flight" value={editForm.pilot_id} onChange={e => setEditForm({...editForm, pilot_id: e.target.value})}
            className="w-full px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm">
            <option value="">Unassigned</option>
            {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
        ) : (
          <span className="text-foreground">{f.pilot_name || 'Unassigned'}</span>
        )}
      </td>
      <td className="px-4 py-2 hidden md:table-cell text-foreground">{f.vehicle_name || '—'}</td>
      <td className="px-4 py-2 hidden md:table-cell">
        <select value={editForm.purpose} onChange={e => setEditForm({...editForm, purpose: e.target.value})}
          className="w-full px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm">
          <option value="">None</option>
          {sortByName(purposes, 'name').map(p => <option key={p.id} value={p.name}>{p.name}</option>)}
        </select>
      </td>
      <td className="px-4 py-2 text-right">
        <input type="number" min="0" value={editForm.duration_seconds} onChange={e => setEditForm({...editForm, duration_seconds: e.target.value})}
          className="w-20 px-2 py-1 bg-secondary border border-border rounded text-foreground text-sm text-right" placeholder="sec" />
      </td>
      <td className="px-4 py-2 text-right whitespace-nowrap hidden lg:table-cell text-foreground">{formatDistance(f.distance_m)}</td>
      <td className="px-4 py-2 text-right whitespace-nowrap hidden lg:table-cell text-foreground"><OperatingCost flight={f} /></td>
      <td className="px-4 py-2 hidden lg:table-cell text-foreground">{f.takeoff_address || f.landing_address || '—'}</td>
      <td className="px-4 py-2">
        <div className="flex flex-col gap-0.5 items-start">
          {canReview ? (
            <button type="button" onClick={() => setEditForm({...editForm, review_status: editForm.review_status === 'reviewed' ? 'needs_review' : 'reviewed'})}
              className={`min-h-6 inline-flex px-2 py-0.5 rounded-full text-xs font-medium cursor-pointer ${
                editForm.review_status === 'needs_review' ? 'bg-warning-bg text-warning' : 'bg-success-bg text-success'
              }`}>
              {editForm.review_status === 'needs_review' ? 'Needs Review' : 'Reviewed'}
            </button>
          ) : (
            <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${
              f.review_status === 'needs_review' ? 'bg-warning-bg text-warning' : 'bg-success-bg text-success'
            }`}>
              {f.review_status === 'needs_review' ? 'Needs Review' : 'Reviewed'}
            </span>
          )}
          {telemetryLabel(f) && <span className={`text-[10px] leading-none ${f.has_telemetry ? 'text-success' : 'text-muted-foreground'}`}>{telemetryLabel(f)}</span>}
        </div>
      </td>
      <td className="px-4 py-2 text-right">
        <div className="flex items-center justify-end gap-1">
          <button onClick={onSave} title="Save" className="p-1.5 text-success hover:bg-emerald-500/15 rounded">
            <Check className="w-4 h-4" />
          </button>
          <button onClick={onCancel} title="Cancel" className="p-1.5 text-muted-foreground hover:bg-accent/30 rounded">
            <X className="w-4 h-4" />
          </button>
        </div>
      </td>
    </tr>
  )
}
