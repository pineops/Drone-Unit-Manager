import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import { api, getSection } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useConfirm } from '@/hooks/useConfirm'
import { addMonths, daysUntil, formatHours, formatDuration, normalizeDateValue } from '@/lib/utils'
import { STATUS_COLORS, statusOptions } from '@/lib/constants'
import { ArrowLeft, Clock, Calendar, Battery, Edit, Gamepad2, Cpu, Paperclip, Camera, ShieldCheck, Plus, Trash2, AlertTriangle, Cog, X, Save } from 'lucide-react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'
import DocumentUpload from '@/components/DocumentUpload'
import MaintenanceHistoryCard from '@/components/MaintenanceHistoryCard'
import { useAuthedImage } from '@/hooks/useAuthedImage'

export default function VehicleDetailPage() {
  const { id } = useParams()
  const { isAdmin, can } = useAuth()
  const canManage = can('fleet.manage')
  const canManageRegs = can('registrations.manage')
  const canSeeRegs = can('registrations.view')
  const canSeeFlights = can('flights.view')
  const canSeeMaintenance = can('maintenance.view')
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()
  const [vehicle, setVehicle] = useState(null)
  const photoSrc = useAuthedImage(vehicle?.photo_url)
  const [stats, setStats] = useState(null)
  const [flights, setFlights] = useState([])
  const [batteries, setBatteries] = useState([])
  const [controllers, setControllers] = useState([])
  const [sensors, setSensors] = useState([])
  const [attachments, setAttachments] = useState([])
  const [maintenance, setMaintenance] = useState([])
  const [registrations, setRegistrations] = useState([])
  const [loading, setLoading] = useState(true)
  const [equipTab, setEquipTab] = useState('batteries')
  const [showRegForm, setShowRegForm] = useState(false)
  const [regForm, setRegForm] = useState({ registration_number: '', registration_date: '', notes: '' })
  const [editing, setEditing] = useState(false)
  const [editForm, setEditForm] = useState({})
  const [saving, setSaving] = useState(false)
  const [components, setComponents] = useState([])
  const [showComponentForm, setShowComponentForm] = useState(false)
  const [componentForm, setComponentForm] = useState({
    name: '', component_type: 'propeller', serial_number: '', manufacturer: '', model: '',
    status: 'active', install_date: '', flight_hours: 0, max_flight_hours: '', warranty_expiry: '',
    replacement_cost: '', notes: ''
  })

  // Auto-file documents to Maintenance folder
  const [maintenanceFolderId, setMaintenanceFolderId] = useState(null)
  useEffect(() => {
    api.get('/folders').then(folders => {
      const f = (Array.isArray(folders) ? folders : folders.folders || []).find(f => f.name === 'Maintenance')
      if (f) setMaintenanceFolderId(f.id)
    }).catch(() => {})
  }, [])

  const loadRegistrations = () => {
    api.get(`/vehicles/${id}/registrations`).then(setRegistrations).catch(() => [])
  }

  const loadComponents = () => {
    api.get(`/components?vehicle_id=${id}`).then(setComponents).catch(() => [])
  }

  useEffect(() => {
    Promise.all([
      api.get(`/vehicles/${id}`),
      getSection(canSeeFlights, `/vehicles/${id}/stats`, null),
      getSection(canSeeFlights, `/flights?vehicle_id=${id}&per_page=50`, []),
      api.get('/batteries').catch(() => []),
      api.get('/controllers').catch(() => []),
      api.get('/sensors').catch(() => []),
      api.get('/attachments').catch(() => []),
      getSection(canSeeMaintenance, `/maintenance?entity_type=vehicle&entity_id=${id}`, []),
      getSection(canSeeRegs, `/vehicles/${id}/registrations`, []),
      api.get(`/components?vehicle_id=${id}`).catch(() => []),
    ]).then(([v, s, fData, bat, ctrl, sens, att, maint, regs, comp]) => {
      setVehicle(v)
      setStats(s)
      setFlights(fData.flights || fData)
      setBatteries(bat)
      setControllers(ctrl)
      setSensors(sens)
      setAttachments(att)
      setMaintenance(maint)
      setRegistrations(regs)
      setComponents(comp)
    }).catch(() => {}).finally(() => setLoading(false))
  }, [id, canSeeFlights, canSeeMaintenance, canSeeRegs])

  const startEditing = () => {
    setEditForm({
      nickname: vehicle.nickname || '',
      manufacturer: vehicle.manufacturer || '',
      model: vehicle.model || '',
      serial_number: vehicle.serial_number || '',
      provider_serial: vehicle.provider_serial || '',
      faa_registration: vehicle.faa_registration || '',
      status: vehicle.status || 'active',
      hourly_operating_cost: vehicle.hourly_operating_cost ?? '',
      notes: vehicle.notes || '',
    })
    setEditing(true)
  }

  const cancelEditing = () => {
    setEditForm({})
    setEditing(false)
  }

  const handleSaveEdit = async () => {
    setSaving(true)
    try {
      const rate = editForm.hourly_operating_cost
      const updated = await api.patch(`/vehicles/${id}`, {
        ...editForm,
        hourly_operating_cost: rate === '' ? null : Number(rate),
      })
      setVehicle(updated)
      setEditing(false)
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  if (!vehicle) return <div className="text-center text-muted-foreground py-12">Vehicle not found</div>

  const vehicleName = `${vehicle.manufacturer || ''} ${vehicle.model || ''}`.trim()
  const displayName = vehicle.nickname ? `${vehicleName} (${vehicle.nickname})` : vehicleName

  // Extract unique battery serials from flights
  const flightBatterySerials = [...new Set(flights.map(f => f.battery_serial).filter(Boolean))]
  // Match to battery records
  const matchedBatteries = flightBatterySerials.map(serial => {
    const record = batteries.find(b => b.serial_number === serial)
    return { serial, record }
  })

  // Count active batteries compatible with this vehicle model
  const activeBatteryCount = batteries.filter(
    b => b.vehicle_model && vehicle.model && b.vehicle_model.toLowerCase() === vehicle.model.toLowerCase() && b.status !== 'retired'
  ).length

  const equipTabs = [
    { key: 'batteries', label: 'Batteries', icon: Battery },
    { key: 'controllers', label: 'Controllers', icon: Gamepad2 },
    { key: 'sensors', label: 'Sensors', icon: Cpu },
    { key: 'attachments', label: 'Mounted Accessories', icon: Paperclip },
  ]

  return (
    <div className="space-y-6">
      <Link to="/fleet" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="w-4 h-4" /> Back to Fleet
      </Link>

      {/* Header */}
      <div className="bg-card border border-border rounded-xl p-6">
        <div className="flex items-start gap-4">
          <div className="relative shrink-0">
            {photoSrc ? (
              <img src={photoSrc} alt={displayName}
                className="w-16 h-16 rounded-2xl object-cover" />
            ) : (
              <div className="w-16 h-16 rounded-2xl bg-primary/15 flex items-center justify-center text-primary">
                <QuadcopterIcon className="w-8 h-8" />
              </div>
            )}
            {isAdmin && (
              <label className="absolute -bottom-1 -right-1 w-6 h-6 bg-primary text-primary-foreground rounded-full flex items-center justify-center cursor-pointer hover:opacity-90 shadow-sm">
                <Camera className="w-3 h-3" />
                <input type="file" accept="image/*" className="hidden" onChange={async (e) => {
                  const file = e.target.files[0]
                  if (!file) return
                  const formData = new FormData()
                  formData.append('file', file)
                  try {
                    const result = await api.upload(`/vehicles/${id}/photo`, formData)
                    setVehicle({ ...vehicle, photo_url: result.photo_url + '?t=' + Date.now() })
                  } catch (err) { toast.error(err.message) }
                  e.target.value = ''
                }} />
              </label>
            )}
          </div>
          <div className="flex-1">
            {editing ? (
              <div className="space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="nickname" className="block text-xs font-medium text-muted-foreground mb-1">Nickname</label>
                    <input id="nickname" type="text" value={editForm.nickname} onChange={e => setEditForm({...editForm, nickname: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="manufacturer" className="block text-xs font-medium text-muted-foreground mb-1">Manufacturer</label>
                    <input id="manufacturer" type="text" value={editForm.manufacturer} onChange={e => setEditForm({...editForm, manufacturer: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="model" className="block text-xs font-medium text-muted-foreground mb-1">Model</label>
                    <input id="model" type="text" value={editForm.model} onChange={e => setEditForm({...editForm, model: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="serial-number" className="block text-xs font-medium text-muted-foreground mb-1">Serial Number</label>
                    <input id="serial-number" type="text" value={editForm.serial_number} onChange={e => setEditForm({...editForm, serial_number: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="provider-serial" className="block text-xs font-medium text-muted-foreground mb-1">API Serial (what the provider calls this aircraft)</label>
                    <input id="provider-serial" type="text" value={editForm.provider_serial} onChange={e => setEditForm({...editForm, provider_serial: e.target.value})}
                      placeholder="e.g. SkydioX2-1234"
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="faa-registration" className="block text-xs font-medium text-muted-foreground mb-1">FAA Registration</label>
                    <input id="faa-registration" type="text" value={editForm.faa_registration} onChange={e => setEditForm({...editForm, faa_registration: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="status" className="block text-xs font-medium text-muted-foreground mb-1">Status</label>
                    <select id="status" value={editForm.status} onChange={e => setEditForm({...editForm, status: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                      {statusOptions('vehicle', editForm.status).map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="hourly-operating-cost" className="block text-xs font-medium text-muted-foreground mb-1">Hourly Operating Cost ($)</label>
                    <input id="hourly-operating-cost" type="number" min="0" max="100000" step="0.01" value={editForm.hourly_operating_cost} onChange={e => setEditForm({...editForm, hourly_operating_cost: e.target.value})}
                      className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                </div>
                <div>
                  <label htmlFor="notes" className="block text-xs font-medium text-muted-foreground mb-1">Notes</label>
                  <textarea id="notes" value={editForm.notes} onChange={e => setEditForm({...editForm, notes: e.target.value})}
                    className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm h-16 resize-none focus:outline-none focus:ring-2 focus:ring-ring" />
                </div>
                <div className="flex gap-2">
                  <button onClick={handleSaveEdit} disabled={saving}
                    className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
                    {saving ? <div className="w-4 h-4 border-2 border-primary-foreground border-t-transparent rounded-full animate-spin" /> : <Save className="w-4 h-4" />} Save
                  </button>
                  <button onClick={cancelEditing}
                    className="flex items-center gap-1.5 px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
                    <X className="w-4 h-4" /> Cancel
                  </button>
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-center gap-3">
                  <h2 className="text-xl font-bold text-foreground">{displayName || 'Unnamed Vehicle'}</h2>
                  {canManage && (
                    <button onClick={startEditing} className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent" aria-label="Edit">
                      <Edit className="w-4 h-4" />
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-4 mt-2 text-sm text-muted-foreground">
                  {vehicle.serial_number && <span>S/N: {vehicle.serial_number}</span>}
                  {vehicle.provider_serial && <span>API: {vehicle.provider_serial}</span>}
                  {vehicle.faa_registration && <span>FAA: {vehicle.faa_registration}</span>}
                  {vehicle.acquired_date && <span>Acquired: {vehicle.acquired_date}</span>}
                  {vehicle.hourly_operating_cost != null && <span>Operating cost: ${Number(vehicle.hourly_operating_cost).toFixed(2)}/h</span>}
                </div>
                <span className={`inline-flex mt-2 px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[vehicle.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                  {vehicle.status || 'unknown'}
                </span>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Stats Row */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-primary/15 flex items-center justify-center text-primary"><QuadcopterIcon className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{stats?.total_flights || 0}</p><p className="text-xs text-muted-foreground">Total Flights</p></div>
        </div>
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-info-bg flex items-center justify-center text-info"><Clock className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{formatHours(stats?.total_flight_hours * 3600 || 0)}</p><p className="text-xs text-muted-foreground">Total Hours</p></div>
        </div>
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-success-bg flex items-center justify-center text-success"><Calendar className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{stats?.last_flight_date || 'Never'}</p><p className="text-xs text-muted-foreground">Last Flight</p></div>
        </div>
        <div className="bg-card border border-border rounded-xl p-4 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-warning-bg flex items-center justify-center text-warning"><Battery className="w-5 h-5" /></div>
          <div><p className="text-2xl font-bold text-foreground">{activeBatteryCount}</p><p className="text-xs text-muted-foreground">Active Batteries</p></div>
        </div>
      </div>

      {/* Equipment History */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border">
          <h3 className="font-semibold text-foreground">Equipment History</h3>
        </div>
        <div className="flex items-center gap-1 px-4 pt-3 overflow-x-auto">
          {equipTabs.map(tab => {
            const Icon = tab.icon
            return (
              <button
                key={tab.key}
                onClick={() => setEquipTab(tab.key)}
                className={`text-sm font-medium pb-2 border-b-2 transition-colors flex items-center gap-1.5 px-3 whitespace-nowrap ${
                  equipTab === tab.key
                    ? 'border-primary text-primary'
                    : 'border-transparent text-muted-foreground hover:text-foreground'
                }`}
              >
                <Icon className="w-4 h-4" /> {tab.label}
              </button>
            )
          })}
        </div>
        <div className="p-4">
          {equipTab === 'batteries' && (
            <div className="space-y-2">
              {matchedBatteries.length > 0 ? matchedBatteries.map(({ serial, record }) => (
                <div key={serial} className="flex items-center justify-between px-3 py-2 bg-secondary/50 rounded-lg">
                  <div className="flex items-center gap-2">
                    <Battery className="w-4 h-4 text-muted-foreground" />
                    <span className="text-sm text-foreground font-medium">{serial}</span>
                    {record && (
                      <span className="text-xs text-muted-foreground">
                        {record.manufacturer} {record.model} | {record.cycle_count ?? '?'} cycles | {record.health_pct == null ? '?' : `${record.health_pct}%`} health
                      </span>
                    )}
                  </div>
                  {record && (
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[record.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                      {record.status}
                    </span>
                  )}
                </div>
              )) : (
                <p className="text-sm text-muted-foreground text-center py-4">No batteries found in flight records</p>
              )}
            </div>
          )}
          {equipTab === 'controllers' && (
            <div className="space-y-2">
              {controllers.length > 0 ? controllers.map(c => (
                <div key={c.id} className="flex items-center justify-between px-3 py-2 bg-secondary/50 rounded-lg">
                  <div className="flex items-center gap-2">
                    <Gamepad2 className="w-4 h-4 text-muted-foreground" />
                    <span className="text-sm text-foreground font-medium">{c.serial_number}</span>
                    <span className="text-xs text-muted-foreground">{c.manufacturer} {c.model}</span>
                  </div>
                  <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[c.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                    {c.status}
                  </span>
                </div>
              )) : (
                <p className="text-sm text-muted-foreground text-center py-4">No controllers found</p>
              )}
            </div>
          )}
          {equipTab === 'sensors' && (
            <div className="space-y-2">
              {sensors.length > 0 ? sensors.map(s => (
                <div key={s.id} className="flex items-center justify-between px-3 py-2 bg-secondary/50 rounded-lg">
                  <div className="flex items-center gap-2">
                    <Cpu className="w-4 h-4 text-muted-foreground" />
                    <span className="text-sm text-foreground font-medium">{s.name || s.serial_number}</span>
                    <span className="text-xs text-muted-foreground">{s.type} | {s.manufacturer} {s.model}</span>
                  </div>
                  <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[s.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                    {s.status}
                  </span>
                </div>
              )) : (
                <p className="text-sm text-muted-foreground text-center py-4">No sensors found</p>
              )}
            </div>
          )}
          {equipTab === 'attachments' && (
            <div className="space-y-2">
              {attachments.length > 0 ? attachments.map(a => (
                <div key={a.id} className="flex items-center justify-between px-3 py-2 bg-secondary/50 rounded-lg">
                  <div className="flex items-center gap-2">
                    <Paperclip className="w-4 h-4 text-muted-foreground" />
                    <span className="text-sm text-foreground font-medium">{a.name || a.serial_number}</span>
                    <span className="text-xs text-muted-foreground">{a.type} | {a.manufacturer} {a.model}</span>
                  </div>
                  <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_COLORS[a.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                    {a.status}
                  </span>
                </div>
              )) : (
                <p className="text-sm text-muted-foreground text-center py-4">No attachments found</p>
              )}
            </div>
          )}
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
              <th className="text-left px-4 py-2 text-foreground font-medium">Date</th>
              <th className="text-left px-4 py-2 text-foreground font-medium">Pilot</th>
              <th className="text-left px-4 py-2 text-foreground font-medium hidden md:table-cell">Purpose</th>
              <th className="text-left px-4 py-2 text-foreground font-medium">Duration</th>
              <th className="text-left px-4 py-2 text-foreground font-medium hidden md:table-cell">Battery</th>
              <th className="text-left px-4 py-2 text-foreground font-medium hidden lg:table-cell">Location</th>
            </tr>
          </thead>
          <tbody>
            {flights.map(f => (
              <tr key={f.id} className="border-b border-border/50 hover:bg-accent/30">
                <td className="px-4 py-2 text-foreground">
                  <Link to={`/flights/${f.id}`} className="text-primary hover:underline">{f.date || '—'}</Link>
                </td>
                <td className="px-4 py-2 text-foreground">
                  {f.pilot_id ? (
                    <Link to={`/pilots/${f.pilot_id}`} className="text-primary hover:underline">{f.pilot_name || `Pilot #${f.pilot_id}`}</Link>
                  ) : '—'}
                </td>
                <td className="px-4 py-2 text-foreground hidden md:table-cell">{f.purpose || '—'}</td>
                <td className="px-4 py-2 text-foreground">{formatDuration(f.duration_seconds)}</td>
                <td className="px-4 py-2 text-foreground hidden md:table-cell">{f.battery_serial ? (() => {
                  const bat = batteries.find(b => b.serial_number === f.battery_serial)
                  return bat ? <Link to={`/fleet/batteries/${bat.id}`} className="text-primary hover:underline">{f.battery_serial}</Link> : f.battery_serial
                })() : '—'}</td>
                <td className="px-4 py-2 text-foreground truncate max-w-[200px] hidden lg:table-cell">{f.takeoff_address || '—'}</td>
              </tr>
            ))}
            {flights.length === 0 && <tr><td colSpan={6} className="px-4 py-8 text-center text-muted-foreground">No flights recorded</td></tr>}
          </tbody>
        </table>
        </div>
      </div>

      <MaintenanceHistoryCard records={maintenance} />

      {/* FAA Registration */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-primary" />
            <h3 className="font-semibold text-foreground">FAA Registration</h3>
          </div>
          {canManageRegs && (
            <button
              onClick={() => setShowRegForm(!showRegForm)}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-xs font-medium hover:opacity-90"
            >
              <Plus className="w-3.5 h-3.5" /> Add Registration
            </button>
          )}
        </div>

        {/* Current Registration Summary */}
        {(() => {
          const current = registrations.find(r => r.is_current)
          if (current) {
            const daysLeft = daysUntil(current.expiry_date)
            const isExpired = daysLeft !== null && daysLeft < 0
            const isUrgent = daysLeft !== null && daysLeft >= 0 && daysLeft < 30
            const isWarning = daysLeft !== null && daysLeft >= 30 && daysLeft <= 90
            const rowBg = (() => {
              if (isExpired) return 'bg-red-900/10'
              if (isUrgent) return 'bg-red-500/5'
              if (isWarning) return 'bg-amber-500/5'
              return 'bg-emerald-500/5'
            })()
            const badgeStyle = (() => {
              if (isExpired) return 'bg-red-900/20 text-danger'
              if (isUrgent) return 'bg-danger-bg text-danger'
              if (isWarning) return 'bg-warning-bg text-warning'
              return 'bg-success-bg text-success'
            })()
            return (
              <div className={`px-4 py-3 border-b border-border flex items-center gap-4 ${rowBg}`}>
                <div className="flex-1">
                  <p className="text-lg font-semibold text-foreground">
                    Next Due: {current.expiry_date || 'N/A'}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {current.registration_number || 'No registration number'} | Registered: {current.registration_date || 'N/A'}
                  </p>
                </div>
                <div className="text-right">
                  {daysLeft !== null && (
                    <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold ${badgeStyle}`}>
                      {isExpired && <AlertTriangle className="w-3.5 h-3.5" />}
                      {isUrgent && <AlertTriangle className="w-3.5 h-3.5" />}
                      {isExpired ? `Overdue ${Math.abs(daysLeft)}d` :
                       `${daysLeft} days remaining`}
                    </span>
                  )}
                </div>
              </div>
            )
          }
          return null
        })()}

        {/* Add Registration Form */}
        {showRegForm && canManageRegs && (
          <div className="px-4 py-3 border-b border-border bg-muted/20 space-y-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
              <div>
                <label htmlFor="registration" className="block text-xs font-medium text-foreground mb-1">Registration #</label>
                <input id="registration" type="text" value={regForm.registration_number}
                  onChange={e => setRegForm({...regForm, registration_number: e.target.value})}
                  placeholder="FA..."
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
              </div>
              <div>
                <label htmlFor="registration-date" className="block text-xs font-medium text-foreground mb-1">Registration Date</label>
                <input id="registration-date" type="date" value={regForm.registration_date}
                  onChange={e => setRegForm({...regForm, registration_date: e.target.value})}
                  onBlur={e => { const n = normalizeDateValue(e.target.value); if (n !== e.target.value) setRegForm(prev => ({...prev, registration_date: n})) }}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
              </div>
              <div>
                <label htmlFor="expiry-auto-3-years" className="block text-xs font-medium text-foreground mb-1">Expiry (auto: +3 years)</label>
                <input id="expiry-auto-3-years" type="text" readOnly
                  value={regForm.registration_date ? (() => {
                    return addMonths(regForm.registration_date, 36)
                  })() : '--'}
                  className="w-full px-3 py-1.5 bg-muted border border-border rounded-lg text-muted-foreground text-sm cursor-not-allowed" />
              </div>
              <div>
                <label htmlFor="notes-1" className="block text-xs font-medium text-foreground mb-1">Notes</label>
                <input id="notes-1" type="text" value={regForm.notes}
                  onChange={e => setRegForm({...regForm, notes: e.target.value})}
                  placeholder="Optional"
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
              </div>
            </div>
            <div className="flex gap-2">
              <button
                onClick={async () => {
                  try {
                    await api.post(`/vehicles/${id}/registrations`, {
                      registration_number: regForm.registration_number || null,
                      registration_date: regForm.registration_date || null,
                      notes: regForm.notes || null,
                    })
                    setRegForm({ registration_number: '', registration_date: '', notes: '' })
                    setShowRegForm(false)
                    loadRegistrations()
                  } catch (err) { toast.error(err.message) }
                }}
                className="px-4 py-1.5 bg-primary text-primary-foreground rounded-lg text-xs font-medium hover:opacity-90"
              >
                Save Registration
              </button>
              <button onClick={() => setShowRegForm(false)}
                className="px-4 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-xs hover:opacity-90">
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Registration History */}
        {registrations.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="text-left px-4 py-2 text-foreground font-medium">Reg #</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium">Registered</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium">Expires</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium">Status</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium hidden md:table-cell">Notes</th>
                  {canManageRegs && <th className="text-right px-4 py-2 text-foreground font-medium">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {registrations.map(r => {
                  const isExpired = r.expiry_date && daysUntil(r.expiry_date) < 0
                  const statusLabel = (() => {
                    if (isExpired) return 'Expired'
                    if (r.is_current) return 'Current'
                    return 'Previous'
                  })()
                  const statusColor = (() => {
                    if (r.is_current && !isExpired) return 'bg-success-bg text-success'
                    if (isExpired) return 'bg-danger-bg text-danger'
                    return 'bg-zinc-500/15 text-muted-foreground'
                  })()
                  return (
                  <tr key={r.id} className="border-b border-border/50 hover:bg-accent/30">
                    <td className="px-4 py-2 text-foreground font-medium">{r.registration_number || '--'}</td>
                    <td className="px-4 py-2 text-foreground">{r.registration_date || '--'}</td>
                    <td className="px-4 py-2 text-foreground">{r.expiry_date || '--'}</td>
                    <td className="px-4 py-2">
                      <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${statusColor}`}>
                        {statusLabel}
                      </span>
                    </td>
                    <td className="px-4 py-2 text-foreground hidden md:table-cell">{r.notes || '--'}</td>
                    {canManageRegs && (
                      <td className="px-4 py-2 text-right">
                        <button onClick={() => {
                          requestConfirm({
                            title: 'Delete Registration',
                            message: 'Delete this registration?',
                            onConfirm: async () => {
                              try {
                                await api.delete(`/vehicle-registrations/${r.id}`)
                                loadRegistrations()
                              } catch (err) { toast.error(err.message) }
                            }
                          })
                        }} aria-label="Delete registration" title="Delete registration" className="p-1.5 text-muted-foreground hover:text-destructive rounded hover:bg-destructive/10">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    )}
                  </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="px-4 py-8 text-center text-muted-foreground text-sm">No FAA registrations recorded</div>
        )}
      </div>

      {/* Components */}
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Cog className="w-4 h-4 text-primary" />
            <h3 className="font-semibold text-foreground">Components</h3>
          </div>
          {canManage && (
            <button
              onClick={() => setShowComponentForm(!showComponentForm)}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-xs font-medium hover:opacity-90"
            >
              <Plus className="w-3.5 h-3.5" /> Add Component
            </button>
          )}
        </div>

        {/* Add Component Form */}
        {showComponentForm && canManage && (
          <div className="px-4 py-3 border-b border-border bg-muted/20 space-y-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
              <div>
                <label htmlFor="name" className="block text-xs font-medium text-foreground mb-1">Name *</label>
                <input id="name" type="text" value={componentForm.name}
                  onChange={e => setComponentForm({...componentForm, name: e.target.value})}
                  placeholder="e.g. Front Left Propeller"
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="type" className="block text-xs font-medium text-foreground mb-1">Type *</label>
                <select id="type" value={componentForm.component_type}
                  onChange={e => setComponentForm({...componentForm, component_type: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                  <option value="propeller">Propeller</option>
                  <option value="motor">Motor</option>
                  <option value="esc">ESC</option>
                  <option value="gimbal">Gimbal</option>
                  <option value="camera">Camera</option>
                  <option value="frame">Frame</option>
                  <option value="landing_gear">Landing Gear</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label htmlFor="serial-number-1" className="block text-xs font-medium text-foreground mb-1">Serial Number</label>
                <input id="serial-number-1" type="text" value={componentForm.serial_number}
                  onChange={e => setComponentForm({...componentForm, serial_number: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="manufacturer-1" className="block text-xs font-medium text-foreground mb-1">Manufacturer</label>
                <input id="manufacturer-1" type="text" value={componentForm.manufacturer}
                  onChange={e => setComponentForm({...componentForm, manufacturer: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="model-1" className="block text-xs font-medium text-foreground mb-1">Model</label>
                <input id="model-1" type="text" value={componentForm.model}
                  onChange={e => setComponentForm({...componentForm, model: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="status-1" className="block text-xs font-medium text-foreground mb-1">Status</label>
                <select id="status-1" value={componentForm.status}
                  onChange={e => setComponentForm({...componentForm, status: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm">
                  <option value="active">Active</option>
                  <option value="needs_replacement">Needs Replacement</option>
                  <option value="replaced">Replaced</option>
                  <option value="retired">Retired</option>
                </select>
              </div>
              <div>
                <label htmlFor="install-date" className="block text-xs font-medium text-foreground mb-1">Install Date</label>
                <input id="install-date" type="date" value={componentForm.install_date}
                  onChange={e => setComponentForm({...componentForm, install_date: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="flight-hours" className="block text-xs font-medium text-foreground mb-1">Flight Hours</label>
                <input id="flight-hours" type="number" step="0.1" value={componentForm.flight_hours}
                  onChange={e => setComponentForm({...componentForm, flight_hours: Number.parseFloat(e.target.value) || 0})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="max-flight-hours" className="block text-xs font-medium text-foreground mb-1">Max Flight Hours</label>
                <input id="max-flight-hours" type="number" step="0.1" value={componentForm.max_flight_hours}
                  onChange={e => setComponentForm({...componentForm, max_flight_hours: e.target.value})}
                  placeholder="Optional"
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="warranty-expiry" className="block text-xs font-medium text-foreground mb-1">Warranty Expiry</label>
                <input id="warranty-expiry" type="date" value={componentForm.warranty_expiry}
                  onChange={e => setComponentForm({...componentForm, warranty_expiry: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="replacement-cost" className="block text-xs font-medium text-foreground mb-1">Replacement Cost</label>
                <input id="replacement-cost" type="number" step="0.01" value={componentForm.replacement_cost}
                  onChange={e => setComponentForm({...componentForm, replacement_cost: e.target.value})}
                  placeholder="$"
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
              <div>
                <label htmlFor="notes-4" className="block text-xs font-medium text-foreground mb-1">Notes</label>
                <input id="notes-4" type="text" value={componentForm.notes}
                  onChange={e => setComponentForm({...componentForm, notes: e.target.value})}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm" />
              </div>
            </div>
            <div className="flex gap-2">
              <button
                onClick={async () => {
                  if (!componentForm.name) { toast.error('Name is required'); return }
                  try {
                    await api.post('/components', {
                      ...componentForm,
                      vehicle_id: Number.parseInt(id, 10),
                      max_flight_hours: componentForm.max_flight_hours ? Number.parseFloat(componentForm.max_flight_hours) : null,
                      replacement_cost: componentForm.replacement_cost ? Number.parseFloat(componentForm.replacement_cost) : null,
                      install_date: componentForm.install_date || null,
                      warranty_expiry: componentForm.warranty_expiry || null,
                      serial_number: componentForm.serial_number || null,
                      manufacturer: componentForm.manufacturer || null,
                      model: componentForm.model || null,
                      notes: componentForm.notes || null,
                    })
                    setComponentForm({
                      name: '', component_type: 'propeller', serial_number: '', manufacturer: '', model: '',
                      status: 'active', install_date: '', flight_hours: 0, max_flight_hours: '', warranty_expiry: '',
                      replacement_cost: '', notes: ''
                    })
                    setShowComponentForm(false)
                    loadComponents()
                    toast.success('Component added')
                  } catch (err) { toast.error(err.message) }
                }}
                className="px-4 py-1.5 bg-primary text-primary-foreground rounded-lg text-xs font-medium hover:opacity-90"
              >
                Save Component
              </button>
              <button onClick={() => setShowComponentForm(false)}
                className="px-4 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-xs hover:opacity-90">
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Components Table */}
        {components.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="text-left px-4 py-2 text-foreground font-medium">Name</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium">Type</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium hidden md:table-cell">Serial</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium">Status</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium hidden md:table-cell">Flight Hours</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium hidden lg:table-cell">Install Date</th>
                  <th className="text-left px-4 py-2 text-foreground font-medium hidden lg:table-cell">Warranty</th>
                  {canManage && <th className="text-right px-4 py-2 text-foreground font-medium">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {components.map(c => {
                  const statusColors = {
                    active: 'bg-success-bg text-success',
                    needs_replacement: 'bg-warning-bg text-warning',
                    replaced: 'bg-zinc-500/15 text-muted-foreground',
                    retired: 'bg-danger-bg text-danger',
                  }
                  const hoursDisplay = c.max_flight_hours
                    ? `${c.flight_hours} / ${c.max_flight_hours}h`
                    : `${c.flight_hours}h`
                  const hoursWarning = c.max_flight_hours && c.flight_hours >= c.max_flight_hours * 0.9
                  return (
                    <tr key={c.id} className="border-b border-border/50 hover:bg-accent/30">
                      <td className="px-4 py-2 text-foreground font-medium">{c.name}</td>
                      <td className="px-4 py-2 text-foreground capitalize">{(c.component_type || '').replaceAll('_', ' ')}</td>
                      <td className="px-4 py-2 text-foreground hidden md:table-cell">{c.serial_number || '--'}</td>
                      <td className="px-4 py-2">
                        <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${statusColors[c.status] || 'bg-zinc-500/15 text-muted-foreground'}`}>
                          {(c.status || '').replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td className={`px-4 py-2 hidden md:table-cell ${hoursWarning ? 'text-warning font-medium' : 'text-muted-foreground'}`}>
                        {hoursDisplay}
                      </td>
                      <td className="px-4 py-2 text-foreground hidden lg:table-cell">{c.install_date || '--'}</td>
                      <td className="px-4 py-2 text-foreground hidden lg:table-cell">{c.warranty_expiry || '--'}</td>
                      {canManage && (
                        <td className="px-4 py-2 text-right">
                          <button onClick={() => {
                            requestConfirm({
                              title: 'Delete Component',
                              message: 'Delete this component?',
                              onConfirm: async () => {
                                try {
                                  await api.delete(`/components/${c.id}`)
                                  loadComponents()
                                } catch (err) { toast.error(err.message) }
                              }
                            })
                          }} aria-label="Delete component" title="Delete component" className="p-1.5 text-muted-foreground hover:text-destructive rounded hover:bg-destructive/10">
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="px-4 py-8 text-center text-muted-foreground text-sm">No components tracked</div>
        )}
      </div>

      {/* Documents */}
      <DocumentUpload entityType="vehicle" entityId={id} folderId={maintenanceFolderId} />
      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
