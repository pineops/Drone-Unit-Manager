import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useConfirm } from '@/hooks/useConfirm'
import { daysUntil, normalizeDateValue } from '@/lib/utils'
import { FREQUENCY_COLORS, FREQUENCY_LABELS } from '@/lib/constants'
import { sortPilotsActiveFirst, vehicleDisplayName } from '@/lib/formatters'
import { ownsRecord } from '@/lib/ownership'
import { Plus, Trash2, Search, Wrench, CalendarClock, History, Download, Edit, CheckCircle, Clock, Upload, Paperclip } from 'lucide-react'
import { ImportMappingModal } from '@/components/ImportMappingModal'
import { DocumentsModal } from '@/components/DocumentsModal'
import { Modal } from '@/components/ui/Modal'

// Get display name for an entity from its data
/** Short note beside a due date: overdue, due today, or days left. */
function dueLabel(days) {
  if (days < 0) return 'Overdue'
  if (days === 0) return 'Due today'
  return `${days}d`
}

function getEntityName(entity, entityType) {
  if (!entity) return '—'
  if (entityType === 'vehicle') return vehicleDisplayName(entity)
  return entity.name || `#${entity.id}`
}

// Only in-fleet entities are selectable for new maintenance/schedules:
// retired and damaged items are excluded; every in-service status (active,
// maintenance, charging, online, offline) stays. Entities without a status are kept.
function isActiveEntity(entity) {
  return !['retired', 'damaged'].includes(entity.status)
}

// Filter a list to active entities, keeping the currently-referenced entity
// when editing so an existing record's selection isn't blanked out.
function selectableEntities(list, currentId) {
  const options = list.filter(e => isActiveEntity(e) || e.id === currentId)
  return options
}

function MaintenanceModal({ record, onSave, onClose, entityLists, pilots }) {
  const [form, setForm] = useState(record || {
    entity_type: 'vehicle', entity_id: '', maintenance_type: 'scheduled',
    description: '', performed_by: '', performed_date: '', notes: ''
  })
  const [entityOptions, setEntityOptions] = useState([])

  // Update entity options when entity_type changes
  useEffect(() => {
    const list = entityLists[form.entity_type] || []
    const currentId = record && record.entity_type === form.entity_type ? record.entity_id : null
    setEntityOptions(selectableEntities(list, currentId))
    // Reset entity_id if switching types (unless editing)
    if (!record) {
      setForm(prev => ({ ...prev, entity_id: '' }))
    }
  }, [form.entity_type, entityLists, record])

  const [submitting, setSubmitting] = useState(false)
  const submitLabel = record ? 'Update' : 'Add Maintenance'
  const [submitError, setSubmitError] = useState(null)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSubmitError(null)
    const data = { ...form }
    const needsEntity = data.entity_type !== 'other' && data.entity_type !== 'organization'
    if (needsEntity && !data.entity_id) {
      setSubmitError(`Please select a ${data.entity_type}.`)
      return
    }
    if (!(data.description || '').trim()) {
      setSubmitError('Description is required.')
      return
    }
    if (data.entity_id) data.entity_id = Number.parseInt(data.entity_id, 10)
    Object.keys(data).forEach(k => { if (data[k] === '') delete data[k] })
    for (const k of ['cost', 'next_due_hours']) {
      if (data[k] != null) data[k] = Number.parseFloat(data[k])
    }
    setSubmitting(true)
    try {
      await onSave(data)
    } catch (err) {
      setSubmitError(err?.message || String(err) || 'Failed to save maintenance record')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal open onClose={onClose} title={record ? 'Edit Maintenance' : 'Add Maintenance'} className="max-h-[90vh] overflow-y-auto">
      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="entity-type" className="block text-sm font-medium text-foreground mb-1">Entity Type</label>
            <select id="entity-type"
              value={form.entity_type}
              onChange={(e) => setForm({ ...form, entity_type: e.target.value, entity_id: '' })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            >
              <option value="vehicle">Vehicle</option>
              <option value="battery">Battery</option>
              <option value="controller">Controller</option>
              <option value="dock">Dock</option>
              <option value="sensor">Sensor</option>
              <option value="attachment">Attachment</option>
              <option value="organization">Organization-wide</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div>
            <label htmlFor="entity" className="block text-sm font-medium text-foreground mb-1">Entity</label>
            {form.entity_type === 'organization' ? (
              <input id="entity" type="text" disabled value="All" className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-muted-foreground text-sm" />
            ) : (
              <select id="entity"
                value={form.entity_id || ''}
                onChange={(e) => setForm({ ...form, entity_id: e.target.value })}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
              >
                <option value="">{form.entity_type === 'other' ? 'No specific item' : `Select ${form.entity_type}...`}</option>
                {[...entityOptions].sort((a, b) => getEntityName(a, form.entity_type).localeCompare(getEntityName(b, form.entity_type))).map(ent => (
                  <option key={ent.id} value={ent.id}>{getEntityName(ent, form.entity_type)}</option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div>
          <label htmlFor="maintenance-type" className="block text-sm font-medium text-foreground mb-1">Maintenance Type</label>
          <select id="maintenance-type"
            value={form.maintenance_type}
            onChange={(e) => setForm({ ...form, maintenance_type: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
          >
            <option value="scheduled">Scheduled</option>
            <option value="unscheduled">Unscheduled</option>
            <option value="inspection">Inspection</option>
          </select>
          {form.maintenance_type === 'scheduled' && !record && (
            <p className="text-xs text-muted-foreground mt-1">
              This logs work that was already performed. To plan a future or recurring task, use Add Schedule / Task instead.
            </p>
          )}
        </div>
        <div>
          <label htmlFor="description" className="block text-sm font-medium text-foreground mb-1">Description *</label>
          <input id="description"
            type="text"
            required
            value={form.description || ''}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring text-sm"
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="performed-by" className="block text-sm font-medium text-foreground mb-1">Performed By</label>
            <select id="performed-by"
              value={form.performed_by || ''}
              onChange={(e) => setForm({ ...form, performed_by: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            >
              <option value="">Select pilot...</option>
              {sortPilotsActiveFirst(pilots).map(p => (
                <option key={p.id} value={p.full_name}>{p.full_name}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="performed-date" className="block text-sm font-medium text-foreground mb-1">Performed Date</label>
            <input id="performed-date"
              type="date"
              value={form.performed_date || ''}
              onChange={(e) => setForm({ ...form, performed_date: e.target.value })}
              onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({...prev, performed_date: n})) }}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring text-sm"
            />
          </div>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div>
            <label htmlFor="cost" className="block text-sm font-medium text-foreground mb-1">Cost</label>
            <input id="cost" type="number" min="0" step="0.01"
              value={form.cost ?? ''}
              onChange={(e) => setForm({ ...form, cost: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            />
          </div>
          <div>
            <label htmlFor="next-due-date" className="block text-sm font-medium text-foreground mb-1">Next Due Date</label>
            <input id="next-due-date" type="date"
              value={form.next_due_date || ''}
              onChange={(e) => setForm({ ...form, next_due_date: e.target.value })}
              onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({...prev, next_due_date: n})) }}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            />
          </div>
          <div>
            <label htmlFor="next-due-hours" className="block text-sm font-medium text-foreground mb-1">Next Due Hours</label>
            <input id="next-due-hours" type="number" min="0" step="0.1"
              value={form.next_due_hours ?? ''}
              onChange={(e) => setForm({ ...form, next_due_hours: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            />
          </div>
        </div>
        <div>
          <label htmlFor="notes" className="block text-sm font-medium text-foreground mb-1">Notes</label>
          <textarea id="notes"
            value={form.notes || ''}
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm h-20 resize-none"
          />
        </div>
        {submitError && <div className="text-sm text-danger bg-red-500/10 border border-red-500/30 rounded-lg p-2">{submitError}</div>}
        <div className="flex gap-2 pt-2">
          <button type="submit" disabled={submitting} className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
            {submitting ? 'Saving...' : submitLabel}
          </button>
          <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
            Cancel
          </button>
        </div>
      </form>
    </Modal>
  )
}

function ScheduleModal({ schedule, onSave, onClose, entityLists }) {
  const [form, setForm] = useState(schedule || {
    name: '', entity_type: 'vehicle', entity_id: '', frequency: 'monthly',
    description: '', assigned_to_id: '', next_due: ''
  })
  const [pilots, setPilots] = useState([])
  const [entities, setEntities] = useState([])

  useEffect(() => {
    api.get('/pilots/options').then(setPilots).catch(() => {})
  }, [])

  useEffect(() => {
    if (form.entity_type === 'organization') {
      setEntities([])
      return
    }
    const list = entityLists[form.entity_type] || []
    const currentId = schedule && schedule.entity_type === form.entity_type ? schedule.entity_id : null
    setEntities(selectableEntities(list, currentId))
  }, [form.entity_type, schedule, entityLists])

  const [submitting, setSubmitting] = useState(false)
  const submitLabel = schedule ? 'Update' : 'Add Schedule'
  const [submitError, setSubmitError] = useState(null)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSubmitError(null)
    const data = { ...form }
    if (data.entity_id) data.entity_id = Number.parseInt(data.entity_id, 10)
    else data.entity_id = null
    if (data.assigned_to_id) data.assigned_to_id = Number.parseInt(data.assigned_to_id, 10)
    else data.assigned_to_id = null
    // Only send next_due when set; omitting it keeps a recurring schedule's
    // auto-calculated date instead of clearing it.
    if (!data.next_due) delete data.next_due
    setSubmitting(true)
    try {
      await onSave(data)
    } catch (err) {
      setSubmitError(err?.message || String(err) || 'Failed to create schedule')
    } finally {
      setSubmitting(false)
    }
  }

  const getEntityLabel = (entity) => {
    const name = entity.name || `#${entity.id}`
    return entity.serial_number && entity.serial_number !== name ? `${name} (${entity.serial_number})` : name
  }

  return (
    <Modal open onClose={onClose} title={schedule ? 'Edit Schedule / Task' : 'Add Schedule / Task'} className="max-h-[90vh] overflow-y-auto">
      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label htmlFor="name" className="block text-sm font-medium text-foreground mb-1">Name *</label>
          <input id="name"
            type="text"
            required
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="entity-type-1" className="block text-sm font-medium text-foreground mb-1">Entity Type</label>
            <select id="entity-type-1"
              value={form.entity_type}
              onChange={(e) => setForm({ ...form, entity_type: e.target.value, entity_id: '' })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            >
              <option value="vehicle">Vehicle</option>
              <option value="battery">Battery</option>
              <option value="controller">Controller</option>
              <option value="dock">Dock</option>
              <option value="sensor">Sensor</option>
              <option value="attachment">Attachment</option>
              <option value="organization">Organization-wide</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div>
            <label htmlFor="entity-1" className="block text-sm font-medium text-foreground mb-1">Entity</label>
            {form.entity_type === 'organization' ? (
              <input id="entity-1" type="text" disabled value="All" className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-muted-foreground text-sm" />
            ) : (
              <select id="entity-1"
                value={form.entity_id}
                onChange={(e) => setForm({ ...form, entity_id: e.target.value })}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
              >
                <option value="">{form.entity_type === 'other' ? 'No specific item' : 'Select...'}</option>
                {[...entities].sort((a, b) => getEntityLabel(a).localeCompare(getEntityLabel(b))).map(e => (
                  <option key={e.id} value={e.id}>{getEntityLabel(e)}</option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="frequency" className="block text-sm font-medium text-foreground mb-1">Frequency</label>
            <select id="frequency"
              value={form.frequency}
              onChange={(e) => setForm({ ...form, frequency: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            >
              <option value="monthly">Monthly</option>
              <option value="quarterly">Quarterly</option>
              <option value="yearly">Yearly</option>
              <option value="two_years">Every 2 Years</option>
              <option value="three_years">Every 3 Years</option>
              <option value="one_time">One-time task</option>
            </select>
          </div>
          <div>
            <label htmlFor="assigned-to" className="block text-sm font-medium text-foreground mb-1">Assigned To</label>
            <select id="assigned-to"
              value={form.assigned_to_id}
              onChange={(e) => setForm({ ...form, assigned_to_id: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
            >
              <option value="">Unassigned</option>
              {sortPilotsActiveFirst(pilots).map(p => <option key={p.id} value={p.id}>{p.full_name}</option>)}
            </select>
          </div>
        </div>
        <div>
          <label htmlFor="next-due" className="block text-sm font-medium text-foreground mb-1">
            {form.frequency === 'one_time' ? 'Due Date *' : 'Due Date (optional override)'}
          </label>
          <input id="next-due"
            type="date"
            required={form.frequency === 'one_time'}
            value={form.next_due || ''}
            onChange={(e) => setForm({ ...form, next_due: e.target.value })}
            onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setForm(prev => ({ ...prev, next_due: n })) }}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring text-sm"
          />
          {form.frequency !== 'one_time' && (
            <p className="text-xs text-muted-foreground mt-1">
              {schedule ? 'Leave blank to keep the current due date.' : 'Leave blank to auto-calculate from the frequency.'}
            </p>
          )}
        </div>
        <div>
          <label htmlFor="description-1" className="block text-sm font-medium text-foreground mb-1">Description</label>
          <textarea id="description-1"
            value={form.description || ''}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm h-20 resize-none"
          />
        </div>
        {submitError && <div className="text-sm text-danger bg-red-500/10 border border-red-500/30 rounded-lg p-2">{submitError}</div>}
        <div className="flex gap-2 pt-2">
          <button type="submit" disabled={submitting} className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
            {submitting ? 'Saving...' : submitLabel}
          </button>
          <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
            Cancel
          </button>
        </div>
      </form>
    </Modal>
  )
}

// Resolve entity name from the entity lists
function resolveEntityName(entityType, entityId, entityLists) {
  if (entityType === 'organization') return 'Organization-wide'
  // Legacy "other" records (and typeless ones) carry no entity reference.
  if (entityType === 'other' && !entityId) return 'Other'
  const typeLabel = entityType ? entityType.charAt(0).toUpperCase() + entityType.slice(1) : 'Item'
  if (!entityId) return `${typeLabel} (no item)`
  const list = entityLists[entityType] || []
  const entity = list.find(e => e.id === entityId)
  return entity ? getEntityName(entity, entityType) : `${typeLabel} #${entityId}`
}

// Render entity reference — clickable Link for vehicles, plain text for others
function EntityRef({ entityType, entityId, entityLists }) {
  const name = resolveEntityName(entityType, entityId, entityLists)
  // Names are shown as stored: no CSS capitalizing, which altered serials.
  if (entityType === 'vehicle' && entityId) {
    return <Link to={`/fleet/vehicles/${entityId}`} className="text-primary hover:underline">{name}</Link>
  }
  return <span className="text-foreground">{name}</span>
}

export default function MaintenancePage() {
  const [upcomingRecords, setUpcomingRecords] = useState([])
  const [historyRecords, setHistoryRecords] = useState([])
  const [schedules, setSchedules] = useState([])
  const [search, setSearch] = useState('')
  const [modal, setModal] = useState(null)
  const [importOpen, setImportOpen] = useState(false)
  const [scheduleModal, setScheduleModal] = useState(null)
  const [docsModal, setDocsModal] = useState(null)
  const [loading, setLoading] = useState(true)
  const [showAllUpcoming, setShowAllUpcoming] = useState(false)
  const { user, isAdmin, can, canRecord } = useAuth()
  const canManageSchedules = can('schedules.manage')
  const canEditRecord = (record) => canRecord('maintenance.edit', ownsRecord(user, record.created_by_id))
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()

  // Entity lists for name resolution and dropdowns
  const [entityLists, setEntityLists] = useState({ vehicle: [], battery: [], controller: [], dock: [], sensor: [], attachment: [], other: [] })
  const [pilots, setPilots] = useState([])

  // Load entity lists and pilots on mount
  useEffect(() => {
    void Promise.all([
      api.get('/fleet/options').catch(() => ({})),
      api.get('/pilots/options').catch(() => []),
    ]).then(([fleet, pilotsData]) => {
      setEntityLists({
        vehicle: fleet.vehicles || [],
        battery: fleet.batteries || [],
        controller: fleet.controllers || [],
        dock: fleet.docks || [],
        sensor: fleet.sensors || [],
        attachment: fleet.attachments || [],
        other: fleet.other_equipment || [],
      })
      setPilots(pilotsData)
    })
  }, [])

  // Only the initial load swaps the page for a spinner; refreshes after a
  // save/delete update in place so the scroll position is preserved.
  const loadAll = (initial = false) => {
    if (initial) setLoading(true)
    void Promise.all([
      api.get('/maintenance?upcoming=true').catch(() => []),
      api.get('/maintenance').catch(() => []),
      api.get('/maintenance/schedules?all=true').catch(() => []),
    ]).then(([upcoming, history, sched]) => {
      setUpcomingRecords(upcoming)
      setHistoryRecords(history)
      setSchedules(sched)
    }).finally(() => { if (initial) setLoading(false) })
  }

  useEffect(() => { loadAll(true) }, [])

  const handleSave = async (data) => {
    try {
      if (data.id) {
        await api.patch(`/maintenance/${data.id}`, data)
        toast.success('Maintenance record updated')
      } else {
        await api.post('/maintenance', data)
        toast.success('Maintenance record added')
      }
      setModal(null)
      loadAll()
    } catch (err) {
      toast.error(err.message || 'Failed to save maintenance record')
      throw err
    }
  }

  const handleDelete = (id) => {
    requestConfirm({
      title: 'Delete Maintenance Record',
      message: 'Are you sure you want to delete this maintenance record?',
      onConfirm: async () => {
        try {
          await api.delete(`/maintenance/${id}`)
          toast.success('Maintenance record deleted')
          loadAll()
        } catch (err) {
          toast.error(err.message)
        }
      }
    })
  }

  const handleScheduleSave = async (data) => {
    try {
      if (data.id) {
        await api.patch(`/maintenance/schedules/${data.id}`, data)
        toast.success('Schedule updated')
      } else {
        await api.post('/maintenance/schedules', data)
        toast.success('Schedule added')
      }
      setScheduleModal(null)
      loadAll()
    } catch (err) {
      toast.error(err.message || 'Failed to save schedule')
      throw err
    }
  }

  const handleScheduleDelete = (id) => {
    requestConfirm({
      title: 'Delete Schedule',
      message: 'Are you sure you want to delete this maintenance schedule?',
      onConfirm: async () => {
        try {
          await api.delete(`/maintenance/schedules/${id}`)
          toast.success('Schedule deleted')
          loadAll()
        } catch (err) {
          toast.error(err.message)
        }
      }
    })
  }

  const handleScheduleComplete = (id) => {
    requestConfirm({
      title: 'Complete Maintenance',
      message: 'Mark this maintenance schedule as complete? This logs a completed maintenance event and cannot be undone.',
      confirmLabel: 'Mark Complete',
      confirmVariant: 'primary',
      onConfirm: async () => {
        try {
          await api.post(`/maintenance/schedules/${id}/complete`)
          toast.success('Marked complete')
          loadAll()
        } catch (err) {
          toast.error(err.message)
        }
      }
    })
  }

  const filterRecords = (recs) => recs.filter(r =>
    `${r.description || ''} ${r.entity_type || ''} ${r.performed_by || ''} ${r.maintenance_type || ''} ${resolveEntityName(r.entity_type, r.entity_id, entityLists)}`
      .toLowerCase().includes(search.toLowerCase())
  )

  const filteredUpcoming = filterRecords(upcomingRecords)
  const filteredHistory = filterRecords(historyRecords)
  const filteredSchedules = schedules.filter(s =>
    `${s.name || ''} ${s.entity_type || ''} ${s.frequency || ''} ${s.assigned_to_name || ''}`
      .toLowerCase().includes(search.toLowerCase())
  )
  const displayedUpcoming = showAllUpcoming ? filteredUpcoming : filteredUpcoming.slice(0, 10)

  const TYPE_COLORS = {
    scheduled: 'bg-info-bg text-info',
    unscheduled: 'bg-warning-bg text-warning',
    inspection: 'bg-success-bg text-success',
  }

  if (loading) {
    return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  }

  return (
    <div className="space-y-6">
      {/* Top Controls */}
      <div className="flex flex-wrap items-center gap-4">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input aria-label="Search maintenance"
            type="text"
            placeholder="Search maintenance..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
        <div className="flex-1" />
        {can('reports.export') && (
          <button
            onClick={() => api.download('/export/maintenance/csv')}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90"
          >
            <Download className="w-4 h-4" /> Export CSV
          </button>
        )}
        {isAdmin && (
          <button onClick={() => setImportOpen(true)} className="flex items-center gap-2 px-3 py-1.5 bg-secondary text-foreground rounded-lg text-sm font-medium hover:bg-secondary/80">
            <Upload className="w-4 h-4" /> Import
          </button>
        )}
        {can('maintenance.create') && (
          <button onClick={() => setModal('add')} className="flex items-center gap-2 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
            <Plus className="w-4 h-4" /> Add Maintenance
          </button>
        )}
        {canManageSchedules && (
          <button onClick={() => setScheduleModal('add')} className="flex items-center gap-2 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
            <CalendarClock className="w-4 h-4" /> Add Schedule / Task
          </button>
        )}
      </div>

      {/* ── Upcoming Section ────────────────────────────────────────────── */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CalendarClock className="w-4 h-4 text-primary" />
            <h2 className="font-semibold text-foreground">Upcoming</h2>
            <span className="text-xs text-muted-foreground">({filteredUpcoming.length})</span>
          </div>
        </div>
        {displayedUpcoming.length > 0 ? (
          <>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 p-4">
              {displayedUpcoming.map(r => {
                const days = daysUntil(r.next_due_date)
                const urgencyColor = (() => {
                  if (days === null) return 'text-muted-foreground'
                  if (days < 0) return 'text-danger'
                  if (days <= 7) return 'text-warning'
                  return 'text-success'
                })()

                return (
                  <div key={r.id} className="bg-secondary/30 border border-border/50 rounded-lg p-3">
                    <div className="flex items-start justify-between">
                      <div className="flex items-center gap-2">
                        <Wrench className="w-4 h-4 text-primary" />
                        <h4 className="font-medium text-foreground text-sm">{r.description || 'Maintenance'}</h4>
                      </div>
                      {canEditRecord(r) && (
                        <button aria-label="Delete maintenance record" onClick={() => handleDelete(r.id)} className="p-1 text-muted-foreground hover:text-destructive">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                    <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                      <p>Entity: <EntityRef entityType={r.entity_type} entityId={r.entity_id} entityLists={entityLists} /></p>
                      <p>Type: <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${TYPE_COLORS[r.maintenance_type] || 'bg-zinc-500/15 text-muted-foreground'}`}>{r.maintenance_type}</span></p>
                      <p>Next Due: <span className={`font-medium ${urgencyColor}`}>{r.next_due_date || 'N/A'}</span>
                        {days !== null && <span className={`ml-1 ${urgencyColor}`}>({dueLabel(days)})</span>}
                      </p>
                      {r.performed_by && <p>By: <span className="text-foreground">{r.performed_by}</span></p>}
                    </div>
                  </div>
                )
              })}
            </div>
            {filteredUpcoming.length > 10 && !showAllUpcoming && (
              <div className="px-4 pb-3">
                <button onClick={() => setShowAllUpcoming(true)} className="text-sm text-primary hover:opacity-80 font-medium">
                  Show all ({filteredUpcoming.length})
                </button>
              </div>
            )}
            {showAllUpcoming && filteredUpcoming.length > 10 && (
              <div className="px-4 pb-3">
                <button onClick={() => setShowAllUpcoming(false)} className="text-sm text-primary hover:opacity-80 font-medium">
                  Show less
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="px-4 py-8 text-center text-muted-foreground text-sm">No upcoming maintenance</div>
        )}
      </div>

      {/* ── Schedules Section ───────────────────────────────────────────── */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-primary" />
            <h2 className="font-semibold text-foreground">Schedules & Tasks</h2>
            <span className="text-xs text-muted-foreground">({filteredSchedules.length})</span>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Name</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Entity</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Frequency</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Assigned To</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground hidden md:table-cell">Last Completed</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Next Due</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Status</th>
                <th className="text-right px-4 py-3 font-medium text-muted-foreground">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredSchedules.map(s => {
                // A done or ended schedule is not due, so it gets no countdown.
                const days = s.is_active ? daysUntil(s.next_due) : null
                const urgencyColor = (() => {
                  if (days === null) return 'text-muted-foreground'
                  if (days < 0) return 'text-danger'
                  if (days <= 7) return 'text-warning'
                  return 'text-success'
                })()

                return (
                  <tr key={s.id} className="border-b border-border/50 hover:bg-accent/30 transition-colors">
                    <td className="px-4 py-3 text-foreground font-medium">{s.name}</td>
                    <td className="px-4 py-3">
                      <EntityRef entityType={s.entity_type} entityId={s.entity_id} entityLists={entityLists} />
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${FREQUENCY_COLORS[s.frequency] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                        {FREQUENCY_LABELS[s.frequency] || s.frequency}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-foreground hidden md:table-cell">{s.assigned_to_name || '\u2014'}</td>
                    <td className="px-4 py-3 text-foreground hidden md:table-cell">{s.last_completed || '\u2014'}</td>
                    <td className="px-4 py-3">
                      <span className={urgencyColor}>{s.next_due || '\u2014'}</span>
                      {days !== null && (
                        <span className={`ml-1 text-xs ${urgencyColor}`}>
                          ({dueLabel(days)})
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${s.is_active ? 'bg-success-bg text-success' : 'bg-zinc-500/15 text-muted-foreground'}`}>
                        {(() => {
                          if (s.is_active) return 'Active'
                          return s.frequency === 'one_time' && s.last_completed ? 'Done' : 'Inactive'
                        })()}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={() => setDocsModal({ entityType: 'maintenance_schedule', entityId: s.id, title: s.name })}
                          title="Documents"
                          aria-label="Documents"
                          className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent"
                        >
                          <Paperclip className="w-4 h-4" />
                        </button>
                        {s.is_active && can('schedules.complete') && (
                          <button
                            onClick={() => handleScheduleComplete(s.id)}
                            title="Mark Complete"
                            aria-label="Mark Complete"
                            className="p-1.5 text-muted-foreground hover:text-success rounded-lg hover:bg-emerald-500/10"
                          >
                            <CheckCircle className="w-4 h-4" />
                          </button>
                        )}
                        {canManageSchedules && (
                          <>
                            <button
                              onClick={() => setScheduleModal(s)}
                              title="Edit schedule"
                              aria-label="Edit schedule"
                              className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent"
                            >
                              <Edit className="w-4 h-4" />
                            </button>
                            <button
                              onClick={() => handleScheduleDelete(s.id)}
                              title="Delete schedule"
                              aria-label="Delete schedule"
                              className="p-1.5 text-muted-foreground hover:text-destructive rounded-lg hover:bg-destructive/10"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
              {filteredSchedules.length === 0 && (
                <tr><td colSpan={8} className="px-4 py-12 text-center text-muted-foreground">No maintenance schedules found</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* ── History Section ─────────────────────────────────────────────── */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-primary" />
            <h2 className="font-semibold text-foreground">History</h2>
            <span className="text-xs text-muted-foreground">({filteredHistory.length})</span>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Description</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Entity</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Type</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Performed By</th>
                <th className="text-left px-4 py-3 font-medium text-muted-foreground">Date</th>
                <th className="text-right px-4 py-3 font-medium text-muted-foreground">Actions</th>
              </tr>
            </thead>
            <tbody>
              {filteredHistory.map(r => (
                <tr key={r.id} className="border-b border-border/50 hover:bg-accent/30 transition-colors">
                  <td className="px-4 py-3 text-foreground">{r.description || '\u2014'}</td>
                  <td className="px-4 py-3">
                    <EntityRef entityType={r.entity_type} entityId={r.entity_id} entityLists={entityLists} />
                  </td>
                  <td className="px-4 py-3">
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${TYPE_COLORS[r.maintenance_type] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                      {r.maintenance_type}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-foreground">{r.performed_by || '\u2014'}</td>
                  <td className="px-4 py-3 text-foreground">{r.performed_date || '\u2014'}</td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <button
                        onClick={() => setDocsModal({ entityType: 'maintenance', entityId: r.id, title: r.description })}
                        className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent"
                        title="Documents"
                      >
                        <Paperclip className="w-4 h-4" />
                      </button>
                      {canEditRecord(r) && (
                        <>
                          <button
                            onClick={() => setModal(r)}
                            className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent"
                            title="Edit"
                          >
                            <Edit className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => handleDelete(r.id)}
                            className="p-1.5 text-muted-foreground hover:text-destructive rounded-lg hover:bg-destructive/10"
                            title="Delete"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
              {filteredHistory.length === 0 && (
                <tr><td colSpan={6} className="px-4 py-12 text-center text-muted-foreground">No maintenance records found</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {modal && (
        <MaintenanceModal
          record={modal === 'add' ? null : modal}
          onSave={handleSave}
          onClose={() => setModal(null)}
          entityLists={entityLists}
          pilots={pilots}
        />
      )}
      {importOpen && (
        <ImportMappingModal
          entity="maintenance"
          onClose={() => setImportOpen(false)}
          onComplete={() => loadAll()}
        />
      )}

      {scheduleModal && (
        <ScheduleModal
          schedule={scheduleModal === 'add' ? null : scheduleModal}
          entityLists={entityLists}
          onSave={handleScheduleSave}
          onClose={() => setScheduleModal(null)}
        />
      )}
      {docsModal && (
        <DocumentsModal
          entityType={docsModal.entityType}
          entityId={docsModal.entityId}
          title={docsModal.title}
          onClose={() => setDocsModal(null)}
        />
      )}
      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
