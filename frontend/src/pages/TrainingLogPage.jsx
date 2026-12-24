import React, { useState, useEffect } from 'react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ownsLog } from '@/lib/ownership'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Modal } from '@/components/ui/Modal'
import { useConfirm } from '@/hooks/useConfirm'
import { emptiedToNull, normalizeDateValue, todayLocal } from '@/lib/utils'
import { OUTCOME_COLORS } from '@/lib/constants'
import { sortVehicles, sortPilotsActiveFirst, vehicleDisplayName } from '@/lib/formatters'
import { Link } from 'react-router-dom'
import { Plus, Search, X, ChevronDown, ChevronUp, Trash2, Download, Loader2, Upload } from 'lucide-react'
import { ImportMappingModal } from '@/components/ImportMappingModal'

const TRAINING_TYPES = ['Initial', 'Recurrent', 'Proficiency', 'Special']
const OUTCOME_OPTIONS = ['completed', 'incomplete', 'failed']
const ROLE_OPTIONS = ['PIC', 'Observer', 'Spotter', 'Visual Observer', 'Student', 'Support']

function TrainingModal({ pilots, vehicles, onSave, onClose, initial }) {
  const [form, setForm] = useState(initial || {
    date: todayLocal(),
    title: '', training_type: 'Recurrent', description: '', location: '',
    man_hours: '', start_time: '', end_time: '', vehicle_id: '',
    instructor: '', objectives: '', outcome: 'completed', notes: '',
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
    // Ensure required fields are present
    if (!data.training_type) data.training_type = 'Recurrent'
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
      title={initial ? 'Edit Training' : 'Add Training'}
      className="max-w-2xl max-h-[90vh] overflow-y-auto"
    >
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label htmlFor="date" className="block text-sm font-medium text-foreground mb-1">Date *</label>
              <input id="date" type="date" required value={form.date} onChange={e => setForm({...form, date: e.target.value})}
                onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({...prev, date: n})) }}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="training-type" className="block text-sm font-medium text-foreground mb-1">Training Type *</label>
              <select id="training-type" value={form.training_type} onChange={e => setForm({...form, training_type: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                {TRAINING_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="outcome" className="block text-sm font-medium text-foreground mb-1">Outcome</label>
              <select id="outcome" value={form.outcome} onChange={e => setForm({...form, outcome: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                {OUTCOME_OPTIONS.map(o => <option key={o} value={o}>{o.replaceAll(/\b\w/g, l => l.toUpperCase())}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="title" className="block text-sm font-medium text-foreground mb-1">Title *</label>
            <input id="title" type="text" required value={form.title} onChange={e => setForm({...form, title: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="location" className="block text-sm font-medium text-foreground mb-1">Location</label>
              <input id="location" type="text" value={form.location || ''} onChange={e => setForm({...form, location: e.target.value})}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
            </div>
            <div>
              <label htmlFor="instructor" className="block text-sm font-medium text-foreground mb-1">Instructor</label>
              <input id="instructor" type="text" value={form.instructor || ''} onChange={e => setForm({...form, instructor: e.target.value})}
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
            <label htmlFor="objectives" className="block text-sm font-medium text-foreground mb-1">Objectives</label>
            <textarea id="objectives" rows={2} value={form.objectives || ''} onChange={e => setForm({...form, objectives: e.target.value})}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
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
              <span className="text-sm font-medium text-foreground">Pilots / Trainees</span>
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
              {!saving && (initial ? 'Save Changes' : 'Add Training')}
            </button>
            <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm">Cancel</button>
          </div>
        </form>
    </Modal>
  )
}

export default function TrainingLogPage() {
  const [trainings, setTrainings] = useState([])
  const [pilots, setPilots] = useState([])
  const [vehicles, setVehicles] = useState([])
  const [search, setSearch] = useState('')
  const [modal, setModal] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [editTraining, setEditTraining] = useState(null)
  const [expanded, setExpanded] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [filterPilot, setFilterPilot] = useState('')
  const [filterType, setFilterType] = useState('')
  const { user, isAdmin, can, level, canRecord } = useAuth()
  const canEditSome = level('logs.edit') !== 'none'
  const canEditLog = (log) => canRecord('logs.edit', ownsLog(user, log))
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()

  const load = () => {
    const params = new URLSearchParams()
    if (dateFrom) params.set('date_from', dateFrom)
    if (dateTo) params.set('date_to', dateTo)
    if (filterPilot) params.set('pilot_id', filterPilot)
    if (filterType) params.set('training_type', filterType)
    const qs = params.toString() ? `?${params.toString()}` : ''
    Promise.all([
      api.get(`/training-logs${qs}`),
      api.get('/pilots/options'),
      api.get('/fleet/options'),
    ]).then(([t, p, fleet]) => {
      setTrainings(t); setPilots(p); setVehicles(fleet.vehicles)
    }).catch(err => setError(err.message)).finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [dateFrom, dateTo, filterPilot, filterType])

  const handleSave = async (data) => {
    try {
      if (editTraining) {
        await api.patch(`/training-logs/${editTraining.id}`, data)
        toast.success('Training updated')
      } else {
        await api.post('/training-logs', data)
        toast.success('Training added')
      }
      setModal(false)
      setEditTraining(null)
      load()
    } catch (err) { toast.error(err.message) }
  }

  const handleDelete = (id) => {
    requestConfirm({
      title: 'Delete Training Log',
      message: 'Are you sure you want to delete this training log?',
      onConfirm: async () => {
        try {
          await api.delete(`/training-logs/${id}`)
          toast.success('Training deleted')
          load()
        } catch (err) { toast.error(err.message) }
      }
    })
  }

  const handleEdit = (training) => {
    setEditTraining(training)
    setModal(true)
  }

  const filtered = trainings.filter(t =>
    `${t.title} ${t.training_type || ''} ${t.location || ''} ${t.instructor || ''} ${t.pilots?.map(p => p.pilot_name).join(' ') || ''}`
      .toLowerCase().includes(search.toLowerCase())
  )

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>

  return (
    <div className="space-y-4">
      {error && <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-4 mb-4">{error}</div>}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-4 flex-wrap">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input aria-label="Search training" type="text" placeholder="Search training..." value={search} onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <input aria-label="From date" type="date" value={dateFrom} onChange={e => setDateFrom(e.target.value)}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setDateFrom(n) } }}
            className="px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          <input aria-label="To date" type="date" value={dateTo} onChange={e => setDateTo(e.target.value)}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) { e.target.value = n; setDateTo(n) } }}
            className="px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
          <select aria-label="Filter by pilot" value={filterPilot} onChange={e => setFilterPilot(e.target.value)}
            className="max-w-64 truncate px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
            <option value="">All Pilots</option>
            {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
          </select>
          <select aria-label="Filter by type" value={filterType} onChange={e => setFilterType(e.target.value)}
            className="max-w-64 truncate px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
            <option value="">All Types</option>
            {TRAINING_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
          {can('reports.export') && (
            <button
              onClick={() => api.download('/export/training-logs/csv')}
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
            <button onClick={() => { setEditTraining(null); setModal(true) }} className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
              <Plus className="w-4 h-4" /> Add Training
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
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Type</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Instructor</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Location</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden lg:table-cell">Pilots</th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Man Hours</th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground">Outcome</th>
              {canEditSome && <th className="w-10 px-2"></th>}
            </tr>
          </thead>
          <tbody>
            {filtered.map(t => (
              <React.Fragment key={t.id}>
                <tr className="border-b border-border/50 hover:bg-accent/30 transition-colors cursor-pointer"
                  onClick={() => setExpanded(expanded === t.id ? null : t.id)}>
                  <td className="px-2 text-muted-foreground">
                    <button type="button" aria-expanded={expanded === t.id} aria-label={`Details for ${t.title}`}
                      onClick={e => { e.stopPropagation(); setExpanded(expanded === t.id ? null : t.id) }}
                      className="min-h-6 min-w-6 inline-flex items-center justify-center rounded hover:text-foreground">
                      {expanded === t.id ? <ChevronUp className="w-4 h-4" aria-hidden="true" /> : <ChevronDown className="w-4 h-4" aria-hidden="true" />}
                    </button>
                  </td>
                  <td className="px-4 py-3 text-foreground">{t.date}</td>
                  <td className="px-4 py-3 text-foreground font-medium">{t.title}</td>
                  <td className="px-4 py-3 hidden md:table-cell">
                    <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-medium bg-primary/15 text-primary">{t.training_type}</span>
                  </td>
                  <td className="px-4 py-3 text-foreground hidden md:table-cell">{t.instructor || '—'}</td>
                  <td className="px-4 py-3 text-foreground truncate max-w-[150px] hidden lg:table-cell">{t.location || '—'}</td>
                  <td className="px-4 py-3 text-foreground hidden lg:table-cell">
                    {t.pilots?.length > 0 ? t.pilots.map((p, i) => (
                      <span key={p.pilot_id || i}>{i > 0 && ', '}{p.pilot_id ? <Link to={`/pilots/${p.pilot_id}`} className="text-primary hover:underline">{p.pilot_name}</Link> : p.pilot_name}</span>
                    )) : '—'}
                  </td>
                  <td className="px-4 py-3 text-right text-foreground hidden md:table-cell">{t.man_hours || 0}</td>
                  <td className="px-4 py-3">
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${OUTCOME_COLORS[t.outcome] || 'bg-gray-500/15 text-muted-foreground'}`}>
                      {t.outcome?.replaceAll(/\b\w/g, l => l.toUpperCase())}
                    </span>
                  </td>
                  {canEditSome && (
                    <td className="px-2" onClick={e => e.stopPropagation()}>
                      {canEditLog(t) && (
                        <button onClick={() => handleDelete(t.id)} className="text-muted-foreground hover:text-destructive p-1" aria-label={`Delete training log ${t.date}, ${t.title}`}>
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </td>
                  )}
                </tr>
                {expanded === t.id && (
                  <tr key={`${t.id}-detail`} className="border-b border-border/50 bg-muted/10">
                    <td colSpan={canEditSome ? 10 : 9} className="px-8 py-4">
                      <div className="grid grid-cols-2 gap-4 text-sm">
                        {t.description && <div><span className="text-muted-foreground">Description:</span> <span className="text-foreground">{t.description}</span></div>}
                        {t.vehicle_name && <div><span className="text-muted-foreground">Drone:</span> <span className="text-foreground">{t.vehicle_id ? <Link to={`/fleet/vehicles/${t.vehicle_id}`} className="text-primary hover:underline">{t.vehicle_name}</Link> : t.vehicle_name}</span></div>}
                        {t.objectives && <div className="col-span-2"><span className="text-muted-foreground">Objectives:</span> <span className="text-foreground">{t.objectives}</span></div>}
                        {t.start_time && <div><span className="text-muted-foreground">Start:</span> <span className="text-foreground">{new Date(t.start_time).toLocaleString()}</span></div>}
                        {t.end_time && <div><span className="text-muted-foreground">End:</span> <span className="text-foreground">{new Date(t.end_time).toLocaleString()}</span></div>}
                        {t.notes && <div className="col-span-2"><span className="text-muted-foreground">Notes:</span> <span className="text-foreground">{t.notes}</span></div>}
                        {t.pilots?.length > 0 && (
                          <div className="col-span-2">
                            <span className="text-muted-foreground block mb-1">Pilot Details:</span>
                            <div className="space-y-1">
                              {t.pilots.map(p => (
                                <div key={p.id} className="text-foreground">
                                  {p.pilot_id ? <Link to={`/pilots/${p.pilot_id}`} className="text-primary hover:underline">{p.pilot_name}</Link> : p.pilot_name} {p.role && <span className="text-muted-foreground">({p.role})</span>} — {p.hours}h
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                      {canEditLog(t) && (
                        <button onClick={() => handleEdit(t)} className="mt-3 px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-xs hover:opacity-90">
                          Edit Training
                        </button>
                      )}
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
            {filtered.length === 0 && <tr><td colSpan={canEditSome ? 10 : 9} className="px-4 py-12 text-center text-muted-foreground">No training logs found</td></tr>}
          </tbody>
        </table>
        </div>
      </div>

      {modal && (
        <TrainingModal
          pilots={pilots}
          vehicles={vehicles}
          onSave={handleSave}
          onClose={() => { setModal(false); setEditTraining(null) }}
          initial={editTraining}
        />
      )}
      {importOpen && (
        <ImportMappingModal
          entity="training"
          onClose={() => setImportOpen(false)}
          onComplete={load}
        />
      )}
      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
