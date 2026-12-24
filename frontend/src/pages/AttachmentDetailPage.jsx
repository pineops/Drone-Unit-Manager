import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import { api, getSection } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { formatDuration } from '@/lib/utils'
import { STATUS_COLORS, statusOptions } from '@/lib/constants'
import { ArrowLeft, Paperclip, Clock, Edit, Users } from 'lucide-react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'
import DocumentUpload from '@/components/DocumentUpload'
import MaintenanceHistoryCard from '@/components/MaintenanceHistoryCard'
import EditActions from '@/components/EditActions'

export default function AttachmentDetailPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const canManage = can('fleet.manage')
  const canSeeFlights = can('flights.view')
  const canSeeMaintenance = can('maintenance.view')
  const toast = useToast()
  const [attachment, setAttachment] = useState(null)
  const [stats, setStats] = useState(null)
  const [flights, setFlights] = useState([])
  const [maintenance, setMaintenance] = useState([])
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(false)
  const [editForm, setEditForm] = useState({})
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    Promise.all([
      api.get(`/attachments/${id}`),
      getSection(canSeeFlights, `/attachments/${id}/stats`, null),
      getSection(canSeeFlights, `/attachments/${id}/flights`, []),
      getSection(canSeeMaintenance, `/maintenance?entity_type=attachment&entity_id=${id}`, []),
    ]).then(([a, st, fl, m]) => {
      setAttachment(a)
      setStats(st)
      setFlights(Array.isArray(fl) ? fl : [])
      setMaintenance(Array.isArray(m) ? m : [])
    }).catch(() => {}).finally(() => setLoading(false))
  }, [id, canSeeFlights, canSeeMaintenance])

  const startEditing = () => {
    setEditForm({
      serial_number: attachment.serial_number || '',
      name: attachment.name || '',
      type: attachment.type || '',
      manufacturer: attachment.manufacturer || '',
      model: attachment.model || '',
      status: attachment.status || 'active',
      notes: attachment.notes || '',
    })
    setEditing(true)
  }

  const cancelEditing = () => {
    setEditForm({})
    setEditing(false)
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      const payload = { ...editForm }
      const updated = await api.patch(`/attachments/${id}`, payload)
      setAttachment(updated)
      setEditing(false)
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  if (!attachment) return <div className="text-center text-muted-foreground py-12">Attachment not found</div>

  const displayName = attachment.name || attachment.serial_number

  return (
    <div className="space-y-6">
      <Link to="/fleet?tab=attachments" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="w-4 h-4" /> Back to Fleet
      </Link>

      {/* Header */}
      <div className="bg-card border border-border rounded-xl p-6">
        <div className="flex items-start gap-4">
          <div className="w-16 h-16 rounded-2xl bg-primary/15 flex items-center justify-center text-primary shrink-0">
            <Paperclip className="w-8 h-8" />
          </div>
          <div className="flex-1">
            {editing ? (
              <div className="space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="edit-serial-number" className="block text-xs font-medium text-muted-foreground mb-1">Serial Number</label>
                    <input id="edit-serial-number" type="text" value={editForm.serial_number} onChange={e => setEditForm({...editForm, serial_number: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="edit-name" className="block text-xs font-medium text-muted-foreground mb-1">Name</label>
                    <input id="edit-name" type="text" value={editForm.name} onChange={e => setEditForm({...editForm, name: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="edit-type" className="block text-xs font-medium text-muted-foreground mb-1">Type</label>
                    <input id="edit-type" type="text" value={editForm.type} onChange={e => setEditForm({...editForm, type: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="edit-manufacturer" className="block text-xs font-medium text-muted-foreground mb-1">Manufacturer</label>
                    <input id="edit-manufacturer" type="text" value={editForm.manufacturer} onChange={e => setEditForm({...editForm, manufacturer: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="edit-model" className="block text-xs font-medium text-muted-foreground mb-1">Model</label>
                    <input id="edit-model" type="text" value={editForm.model} onChange={e => setEditForm({...editForm, model: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="edit-status" className="block text-xs font-medium text-muted-foreground mb-1">Status</label>
                    <select id="edit-status" value={editForm.status} onChange={e => setEditForm({...editForm, status: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                      {statusOptions('attachment', editForm.status).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  </div>
                </div>
                <div>
                  <label htmlFor="edit-notes" className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
                  <textarea id="edit-notes" value={editForm.notes} onChange={e => setEditForm({...editForm, notes: e.target.value})}
                    className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm h-16 resize-none focus:outline-none focus:ring-2 focus:ring-ring" />
                </div>
                <EditActions saving={saving} onSave={handleSave} onCancel={cancelEditing} />
              </div>
            ) : (
              <>
                <div className="flex items-center gap-3">
                  <h2 className="text-xl font-bold text-foreground">{displayName}</h2>
                  {canManage && (
                    <button aria-label="Edit details" onClick={startEditing} className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent">
                      <Edit className="w-4 h-4" />
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-4 mt-2 text-sm text-muted-foreground">
                  {attachment.manufacturer && <span>{attachment.manufacturer}</span>}
                  {attachment.model && <span>{attachment.model}</span>}
                  {attachment.type && <span>Type: {attachment.type}</span>}
                  <span>S/N: {attachment.serial_number}</span>
                </div>
                <span className={`inline-flex mt-2 px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[attachment.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                  {attachment.status || 'unknown'}
                </span>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Stats Row */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-info-bg flex items-center justify-center text-info"><QuadcopterIcon className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{stats?.total_flights || 0}</p><p className="text-xs text-muted-foreground">Total Flights</p></div>
        </div>
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-warning-bg flex items-center justify-center text-warning"><Clock className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{stats?.total_hours == null ? '--' : `${stats.total_hours}h`}</p><p className="text-xs text-muted-foreground">Total Hours</p></div>
        </div>
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-success-bg flex items-center justify-center text-success"><Users className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{stats?.unique_pilots || 0}</p><p className="text-xs text-muted-foreground">Unique Pilots</p></div>
        </div>
      </div>

      {/* Flight History */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border">
          <h3 className="font-semibold text-foreground">Flight History</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left px-4 py-2 text-muted-foreground font-medium">Date</th>
                <th className="text-left px-4 py-2 text-muted-foreground font-medium">Pilot</th>
                <th className="text-left px-4 py-2 text-muted-foreground font-medium hidden md:table-cell">Vehicle</th>
                <th className="text-left px-4 py-2 text-muted-foreground font-medium hidden md:table-cell">Purpose</th>
                <th className="text-left px-4 py-2 text-muted-foreground font-medium">Duration</th>
                <th className="text-left px-4 py-2 text-muted-foreground font-medium hidden lg:table-cell">Position</th>
              </tr>
            </thead>
            <tbody>
              {flights.map(f => (
                <tr key={f.id} className="border-b border-border/50 hover:bg-accent/30">
                  <td className="px-4 py-2 text-foreground">
                    <Link to={`/flights/${f.id}`} className="text-primary hover:underline">{f.date || '--'}</Link>
                  </td>
                  <td className="px-4 py-2 text-foreground">
                    {f.pilot_id ? (
                      <Link to={`/pilots/${f.pilot_id}`} className="text-primary hover:underline">{f.pilot_name || `Pilot #${f.pilot_id}`}</Link>
                    ) : '--'}
                  </td>
                  <td className="px-4 py-2 text-foreground hidden md:table-cell">
                    {f.vehicle_id ? (
                      <Link to={`/fleet/vehicles/${f.vehicle_id}`} className="text-primary hover:underline">{f.vehicle_name || `Vehicle #${f.vehicle_id}`}</Link>
                    ) : '--'}
                  </td>
                  <td className="px-4 py-2 text-foreground hidden md:table-cell">{f.purpose || '--'}</td>
                  <td className="px-4 py-2 text-foreground">{formatDuration(f.duration_seconds)}</td>
                  <td className="px-4 py-2 text-foreground hidden lg:table-cell">{f.positions?.length ? f.positions.join(', ') : '--'}</td>
                </tr>
              ))}
              {flights.length === 0 && <tr><td colSpan={6} className="px-4 py-8 text-center text-muted-foreground">No flights recorded for this attachment</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <MaintenanceHistoryCard records={maintenance} />

      {/* Notes */}
      {attachment.notes && (
        <div className="bg-card border border-border rounded-xl p-4">
          <h3 className="text-sm font-semibold text-foreground mb-2">Notes</h3>
          <p className="text-sm text-muted-foreground whitespace-pre-wrap">{attachment.notes}</p>
        </div>
      )}

      {/* Documents */}
      <DocumentUpload entityType="attachment" entityId={id} />
    </div>
  )
}
