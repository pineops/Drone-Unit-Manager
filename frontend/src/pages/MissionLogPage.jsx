import React, { useState, useEffect, useRef } from 'react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ownsLog } from '@/lib/ownership'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Modal } from '@/components/ui/Modal'
import { useConfirm } from '@/hooks/useConfirm'
import { emptiedToNull, normalizeDateValue, todayLocal } from '@/lib/utils'
import { MISSION_STATUS_COLORS } from '@/lib/constants'
import { sortVehicles, formatStatusText, sortPilotsActiveFirst, vehicleDisplayName } from '@/lib/formatters'
import { Link } from 'react-router-dom'
import { Plus, Search, X, ChevronDown, ChevronUp, Trash2, Download, Loader2, Upload } from 'lucide-react'
import { ImportMappingModal } from '@/components/ImportMappingModal'

const STATUS_OPTIONS = ['planned', 'in_progress', 'completed', 'cancelled']
// The list endpoint's default page size.
const MISSION_LIMIT = 200

// A date the user has finished typing. A date input reports every keystroke,
// so the year 2020 arrives as 0002, 0020 and 0202 first.
const fullDate = (d) => /^(19|20)\d{2}-\d{2}-\d{2}$/.test(d)
const ROLE_OPTIONS = ['PIC', 'Observer', 'Spotter', 'Visual Observer', 'Support']

function MissionModal({ pilots, vehicles, purposes, onSave, onClose, initial }) {
  const [form, setForm] = useState(initial || {
    date: todayLocal(),
    title: '', description: '', reason: '', location: '',
    case_number: '', man_hours: '', start_time: '', end_time: '',
    vehicle_id: '', status: 'completed', notes: '',
  })
  const [pilotEntries, setPilotEntries] = useState(initial?.pilots?.map(p => ({
    pilot_id: String(p.pilot_id), role: p.role || '', hours: String(p.hours || 0)
  })) || [])

  const addPilotEntry = () => setPilotEntries([...pilotEntries, { pilot_id: '', role: '', hours: '0' }])
  const removePilotEntry = (i) => setPilotEntries(pilotEntries.filter((_, idx) => idx !== i))
  const updatePilotEntry = (i, field, val) => {
    const updated = [...pilotEntries]
    updated[i] = { ...updated[i], [field]: val }
    setPilotEntries(updated)
  }

  const [saving, setSaving] = useState(false)
  const handleSubmit = async (e) => {
    e.preventDefault()
    const data = { ...form }
    if (data.vehicle_id) data.vehicle_id = Number.parseInt(data.vehicle_id, 10)
    if (data.man_hours) data.man_hours = Number.parseFloat(data.man_hours)
    else data.man_hours = 0
    emptiedToNull(data, initial)
    data.pilots = pilotEntries
      .filter(p => p.pilot_id)
      .map(p => ({ pilot_id: Number.parseInt(p.pilot_id, 10), role: p.role || null, hours: Number.parseFloat(p.hours) || 0 }))
    setSaving(true)
    try { await onSave(data) } finally { setSaving(false) }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={initial ? 'Edit Mission' : 'Add Mission'}
      className="max-w-2xl max-h-[90vh] overflow-y-auto"
    >
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="date" className="block text-sm font-medium text-foreground mb-1">Date *</label>
              <input id="date" type="date" required value={form.date} onChange={e => setForm({...form, date: e.target.value})}
                onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({...prev, date: n})) }}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="status" className="block text-sm font-medium text-foreground mb-1">Status</label>
              <select id="status" value={form.status} onChange={e => setForm({...form, status: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                {STATUS_OPTIONS.map(s => <option key={s} value={s}>{formatStatusText(s)}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="title" className="block text-sm font-medium text-foreground mb-1">Title *</label>
            <input id="title" type="text" required value={form.title} onChange={e => setForm({...form, title: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>
          <div>
            <label htmlFor="reason-purpose" className="block text-sm font-medium text-foreground mb-1">Reason / Purpose</label>
            {purposes && purposes.length > 0 ? (
              <div className="flex gap-2">
                <select id="reason-purpose"
                  value={(() => {
                    if (purposes.includes(form.reason)) return form.reason
                    if (form.reason) return '__other__'
                    return ''
                  })()}
                  onChange={e => {
                    if (e.target.value === '__other__') setForm({...form, reason: ''})
                    else setForm({...form, reason: e.target.value})
                  }}
                  className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
                >
                  <option value="">Select purpose...</option>
                  {purposes.map(p => <option key={p} value={p}>{p}</option>)}
                  <option value="__other__">Other...</option>
                </select>
                {(!purposes.includes(form.reason) && form.reason !== '') && (
                  <input type="text" value={form.reason || ''} onChange={e => setForm({...form, reason: e.target.value})}
                    placeholder="Enter custom purpose..."
                    className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                )}
              </div>
            ) : (
              <input type="text" value={form.reason || ''} onChange={e => setForm({...form, reason: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            )}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="location" className="block text-sm font-medium text-foreground mb-1">Location</label>
              <input id="location" type="text" value={form.location || ''} onChange={e => setForm({...form, location: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="case-number" className="block text-sm font-medium text-foreground mb-1">Case Number</label>
              <input id="case-number" type="text" value={form.case_number || ''} onChange={e => setForm({...form, case_number: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label htmlFor="man-hours" className="block text-sm font-medium text-foreground mb-1">Man Hours</label>
              <input id="man-hours" type="number" step="0.1" value={form.man_hours} onChange={e => setForm({...form, man_hours: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="start-time" className="block text-sm font-medium text-foreground mb-1">Start Time</label>
              <input id="start-time" type="datetime-local" value={form.start_time || ''} onChange={e => setForm({...form, start_time: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="end-time" className="block text-sm font-medium text-foreground mb-1">End Time</label>
              <input id="end-time" type="datetime-local" value={form.end_time || ''} onChange={e => setForm({...form, end_time: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
          </div>
          <div>
            <label htmlFor="drone-used" className="block text-sm font-medium text-foreground mb-1">Drone Used</label>
            <select id="drone-used" value={form.vehicle_id} onChange={e => setForm({...form, vehicle_id: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
              <option value="">Select vehicle...</option>
              {sortVehicles(vehicles).map(v => <option key={v.id} value={v.id}>{vehicleDisplayName(v)}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="description" className="block text-sm font-medium text-foreground mb-1">Description</label>
            <textarea id="description" rows={2} value={form.description || ''} onChange={e => setForm({...form, description: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>
          <div>
            <label htmlFor="notes" className="block text-sm font-medium text-foreground mb-1">Notes</label>
            <textarea id="notes" rows={2} value={form.notes || ''} onChange={e => setForm({...form, notes: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>

          {/* Pilots Section */}
          <div className="border border-border rounded-lg p-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium text-foreground">Pilots Involved</span>
              <button type="button" onClick={addPilotEntry} className="text-xs text-primary hover:underline">+ Add Pilot</button>
            </div>
            {pilotEntries.length === 0 && <p className="text-xs text-muted-foreground">No pilots added yet.</p>}
            {pilotEntries.map((pe, i) => (
              <div key={`pilot-${i}-${pe.pilot_id || 'empty'}`} className="flex items-center gap-2 mb-2">
                <select aria-label="Pilot" value={pe.pilot_id} onChange={e => updatePilotEntry(i, 'pilot_id', e.target.value)}
                  className="flex-1 px-2 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                  <option value="">Select pilot...</option>
                  {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
                </select>
                <select aria-label="Role" value={pe.role} onChange={e => updatePilotEntry(i, 'role', e.target.value)}
                  className="w-32 px-2 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                  <option value="">Role...</option>
                  {ROLE_OPTIONS.map(r => <option key={r} value={r}>{r}</option>)}
                </select>
                <input aria-label="Hours" type="number" step="0.1" placeholder="Hrs" value={pe.hours}
                  onChange={e => updatePilotEntry(i, 'hours', e.target.value)}
                  className="w-20 px-2 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                <button aria-label="Remove pilot" type="button" onClick={() => removePilotEntry(i)} className="text-muted-foreground hover:text-destructive p-1">
                  <X className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>

          <div className="flex gap-2 pt-2">
            <button type="submit" disabled={saving} className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2">
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              {!saving && (initial ? 'Save Changes' : 'Add Mission')}
            </button>
            <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm">Cancel</button>
          </div>
        </form>
    </Modal>
  )
}

export default function MissionLogPage() {
  const [missions, setMissions] = useState([])
  const [pilots, setPilots] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [missionPurposes, setMissionPurposes] = useState([])
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const latestLoad = useRef(0)
  const [modal, setModal] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [editMission, setEditMission] = useState(null)
  const [expanded, setExpanded] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [filterPilot, setFilterPilot] = useState('')
  const { user, isAdmin, can, level, canRecord } = useAuth()
  const canEditSome = level('logs.edit') !== 'none'
  const canEditLog = (log) => canRecord('logs.edit', ownsLog(user, log))
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()

  const fromParam = fullDate(dateFrom) ? dateFrom : ''
  const toParam = fullDate(dateTo) ? dateTo : ''

  // Search once typing pauses, not on every keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 300)
    return () => clearTimeout(timer)
  }, [search])

  const load = () => {
    const params = new URLSearchParams()
    if (fromParam) params.set('date_from', fromParam)
    if (toParam) params.set('date_to', toParam)
    if (filterPilot) params.set('pilot_id', filterPilot)
    if (query) params.set('search', query)
    const qs = params.toString() ? `?${params.toString()}` : ''
    // Responses can arrive out of order; only the newest request's may land.
    const thisLoad = ++latestLoad.current
    Promise.all([
      api.get(`/mission-logs${qs}`),
      api.get('/pilots/options'),
      api.get('/fleet/options'),
      // The flight_purposes table, same as the flight pages. This used to read a
      // separate mission_purposes setting, so the two lists drifted apart and
      // editing one never affected the other.
      api.get('/flights/purposes/list').catch(() => []),
    ]).then(([m, p, fleet, purposes]) => {
      if (thisLoad !== latestLoad.current) return
      setMissions(m); setPilots(p); setVehicles(fleet.vehicles)
      if (Array.isArray(purposes)) setMissionPurposes(purposes.map(x => x.name))
    }).catch(err => setError(err.message)).finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [fromParam, toParam, filterPilot, query])

  const handleSave = async (data) => {
    try {
      if (editMission) {
        await api.patch(`/mission-logs/${editMission.id}`, data)
        toast.success('Mission updated')
      } else {
        await api.post('/mission-logs', data)
        toast.success('Mission added')
      }
      setModal(false)
      setEditMission(null)
      load()
    } catch (err) { toast.error(err.message) }
  }

  const handleDelete = (id) => {
    requestConfirm({
      title: 'Delete Mission Log',
      message: 'Are you sure you want to delete this mission log?',
      onConfirm: async () => {
        try {
          await api.delete(`/mission-logs/${id}`)
          toast.success('Mission deleted')
          load()
        } catch (err) { toast.error(err.message) }
      }
    })
  }

  const handleEdit = (mission) => {
    setEditMission(mission)
    setModal(true)
  }

  const activePilots = sortPilotsActiveFirst(pilots).filter(p => p.status === 'active')
  const inactivePilots = sortPilotsActiveFirst(pilots).filter(p => p.status !== 'active')

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>

  return (
    <div className="space-y-4">
      {error && <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-4 mb-4">{error}</div>}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-4 flex-wrap">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input aria-label="Search missions" type="text" placeholder="Search missions..." value={search} onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <input aria-label="From date" type="date" value={dateFrom} onChange={e => setDateFrom(e.target.value)} placeholder="From"
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setDateFrom(n) } }}
            className="px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          <input aria-label="To date" type="date" value={dateTo} onChange={e => setDateTo(e.target.value)} placeholder="To"
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setDateTo(n) } }}
            className="px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          <select aria-label="Filter by pilot" value={filterPilot} onChange={e => setFilterPilot(e.target.value)}
            className="max-w-64 truncate px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
            <option value="">All Pilots</option>
            {activePilots.map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
            {inactivePilots.length > 0 && (
              <optgroup label="Inactive">
                {inactivePilots.map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </optgroup>
            )}
          </select>
          {can('reports.export') && (
            <button
              onClick={() => api.download('/export/mission-logs/csv')}
              className="flex items-center gap-1.5 px-3 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90"
            >
              <Download className="w-4 h-4" /> Export CSV
            </button>
          )}
          {isAdmin && (
            <button onClick={() => setImportOpen(true)} className="flex items-center gap-2 px-3 py-2 bg-secondary text-foreground rounded-lg text-sm font-medium hover:bg-secondary/80">
              <Upload className="w-4 h-4" /> Import
            </button>
          )}
          {can('logs.create') && (
            <button onClick={() => { setEditMission(null); setModal(true) }} className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <Plus className="w-4 h-4" /> Add Mission
            </button>
          )}
        </div>
      </div>

      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              <th className="w-8 px-2"></th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground">Date</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground">Title</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Reason</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Location</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Drone</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Pilots</th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Man Hours</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground">Status</th>
              {canEditSome && <th className="w-10 px-2"></th>}
            </tr>
          </thead>
          <tbody>
            {missions.map(m => (
              <React.Fragment key={m.id}>
                <tr className="border-b border-border/50 hover:bg-accent/30 transition-colors cursor-pointer"
                  onClick={() => setExpanded(expanded === m.id ? null : m.id)}>
                  <td className="px-2 text-muted-foreground">
                    <button type="button" aria-expanded={expanded === m.id} aria-label={`Details for ${m.title}`}
                      onClick={e => { e.stopPropagation(); setExpanded(expanded === m.id ? null : m.id) }}
                      className="min-h-6 min-w-6 inline-flex items-center justify-center rounded hover:text-foreground">
                      {expanded === m.id ? <ChevronUp className="w-4 h-4" aria-hidden="true" /> : <ChevronDown className="w-4 h-4" aria-hidden="true" />}
                    </button>
                  </td>
                  <td className="px-4 py-3 text-foreground">{m.date}</td>
                  <td className="px-4 py-3 text-foreground font-medium">{m.title}</td>
                  <td className="px-4 py-3 text-foreground hidden md:table-cell">{m.reason || '—'}</td>
                  <td className="px-4 py-3 text-foreground truncate max-w-[150px] hidden lg:table-cell">{m.location || '—'}</td>
                  <td className="px-4 py-3 text-foreground hidden md:table-cell">{m.vehicle_id ? <Link to={`/fleet/vehicles/${m.vehicle_id}`} className="text-primary hover:underline">{m.vehicle_name || '—'}</Link> : (m.vehicle_name || '—')}</td>
                  <td className="px-4 py-3 text-foreground hidden lg:table-cell">
                    {m.pilots?.length > 0 ? m.pilots.map((p, i) => (
                      <span key={p.pilot_id || i}>{i > 0 && ', '}{p.pilot_id ? <Link to={`/pilots/${p.pilot_id}`} className="text-primary hover:underline">{p.pilot_name}</Link> : p.pilot_name}</span>
                    )) : '—'}
                  </td>
                  <td className="px-4 py-3 text-right text-foreground hidden md:table-cell">{m.man_hours || 0}</td>
                  <td className="px-4 py-3">
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${MISSION_STATUS_COLORS[m.status] || 'bg-gray-500/15 text-muted-foreground'}`}>
                      {formatStatusText(m.status)}
                    </span>
                  </td>
                  {canEditSome && (
                    <td className="px-2" onClick={e => e.stopPropagation()}>
                      {canEditLog(m) && (
                        <button onClick={() => handleDelete(m.id)} className="text-muted-foreground hover:text-destructive p-1" aria-label={`Delete mission log ${m.date}, ${m.title}`}>
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </td>
                  )}
                </tr>
                {expanded === m.id && (
                  <tr key={`${m.id}-detail`} className="border-b border-border/50 bg-muted/10">
                    <td colSpan={canEditSome ? 10 : 9} className="px-8 py-4">
                      <div className="grid grid-cols-2 gap-4 text-sm">
                        {m.description && <div><span className="text-muted-foreground">Description:</span> <span className="text-foreground">{m.description}</span></div>}
                        {m.case_number && <div><span className="text-muted-foreground">Case #:</span> <span className="text-foreground">{m.case_number}</span></div>}
                        {m.start_time && <div><span className="text-muted-foreground">Start:</span> <span className="text-foreground">{new Date(m.start_time).toLocaleString()}</span></div>}
                        {m.end_time && <div><span className="text-muted-foreground">End:</span> <span className="text-foreground">{new Date(m.end_time).toLocaleString()}</span></div>}
                        {m.notes && <div className="col-span-2"><span className="text-muted-foreground">Notes:</span> <span className="text-foreground">{m.notes}</span></div>}
                        {m.pilots?.length > 0 && (
                          <div className="col-span-2">
                            <span className="text-muted-foreground block mb-1">Pilot Details:</span>
                            <div className="space-y-1">
                              {m.pilots.map(p => (
                                <div key={p.id} className="text-foreground">
                                  {p.pilot_id ? <Link to={`/pilots/${p.pilot_id}`} className="text-primary hover:underline">{p.pilot_name}</Link> : p.pilot_name} {p.role && <span className="text-muted-foreground">({p.role})</span>} — {p.hours}h
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                      {canEditLog(m) && (
                        <button onClick={() => handleEdit(m)} className="mt-3 px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-xs hover:opacity-90">
                          Edit Mission
                        </button>
                      )}
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
            {missions.length === 0 && <tr><td colSpan={canEditSome ? 10 : 9} className="px-4 py-12 text-center text-muted-foreground">No mission logs found</td></tr>}
          </tbody>
        </table>
        </div>
        {missions.length >= MISSION_LIMIT && (
          <p className="px-4 py-2 border-t border-border text-xs text-muted-foreground">
            Showing the {MISSION_LIMIT} most recent matches. Narrow the dates or search to reach older missions.
          </p>
        )}
      </div>

      {modal && (
        <MissionModal
          pilots={pilots}
          vehicles={vehicles}
          purposes={missionPurposes}
          onSave={handleSave}
          onClose={() => { setModal(false); setEditMission(null) }}
          initial={editMission}
        />
      )}
      {importOpen && (
        <ImportMappingModal
          entity="missions"
          onClose={() => setImportOpen(false)}
          onComplete={load}
        />
      )}
      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
