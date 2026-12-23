import { useState, useEffect, useMemo } from 'react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ownsPilot } from '@/lib/ownership'
import { Plus, Edit, Trash2, Search, ChevronUp, ChevronDown, Download, Loader2, GitMerge } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Modal } from '@/components/ui/Modal'
import { RequirementFlagBadges } from '@/components/requirements/RequirementBadges'
import { useRequirementFlags } from '@/components/requirements/useRequirementFlags'

const CONTACT_FIELDS = new Set(['email', 'phone', 'phone_type', 'phone_work'])

function withoutContacts(data) {
  return Object.fromEntries(Object.entries(data).filter(([key]) => !CONTACT_FIELDS.has(key)))
}

function PilotModal({ pilot, canManage, canSeeContacts, onSave, onClose }) {
  const [form, setForm] = useState(pilot || {
    first_name: '', last_name: '', email: '', phone: '', phone_type: 'work', phone_work: '', badge_number: '', status: 'active', counts_toward_totals: true, notes: ''
  })
  const [saving, setSaving] = useState(false)
  const toast = useToast()

  const handleSubmit = async (e) => {
    e.preventDefault()
    const missing = [['first_name', 'First Name'], ['last_name', 'Last Name']]
      .filter(([key]) => !String(form[key] ?? '').trim()).map(([, label]) => label)
    if (missing.length) { toast.error(`Required: ${missing.join(', ')}`); return }
    setSaving(true)
    try { await onSave(form) } finally { setSaving(false) }
  }

  const field = (label, key, type = 'text', required = false) => (
    <div>
      <label htmlFor={`pilot-${key}`} className="block text-sm font-medium text-foreground mb-1">{label}{required && ' *'}</label>
      <input
        id={`pilot-${key}`}
        type={type}
        required={required}
        value={form[key] || ''}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
        className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring text-sm"
      />
    </div>
  )

  return (
    <Modal open onClose={onClose} title={pilot ? 'Edit Pilot' : 'Add Pilot'} className="max-w-md">
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            {field('First Name', 'first_name', 'text', true)}
            {field('Last Name', 'last_name', 'text', true)}
          </div>
          {canSeeContacts && (
            <>
              {field('Email', 'email', 'email')}
              <div>
                <label htmlFor="personal-cell" className="block text-sm font-medium text-foreground mb-1">Personal Cell</label>
                <input id="personal-cell"
                  type="tel"
                  value={form.phone || ''}
                  onChange={(e) => {
                    const digits = e.target.value.replaceAll(/\D/g, '').slice(0, 10)
                    let formatted = digits
                    if (digits.length > 3) formatted = digits.slice(0,3) + '-' + digits.slice(3)
                    if (digits.length > 6) formatted = digits.slice(0,3) + '-' + digits.slice(3,6) + '-' + digits.slice(6)
                    setForm({ ...form, phone: formatted })
                  }}
                  placeholder="###-###-####"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
              <div>
                <label htmlFor="work-cell" className="block text-sm font-medium text-foreground mb-1">Work Cell</label>
                <input id="work-cell"
                  type="tel"
                  value={form.phone_work || ''}
                  onChange={(e) => {
                    const digits = e.target.value.replaceAll(/\D/g, '').slice(0, 10)
                    let formatted = digits
                    if (digits.length > 3) formatted = digits.slice(0,3) + '-' + digits.slice(3)
                    if (digits.length > 6) formatted = digits.slice(0,3) + '-' + digits.slice(3,6) + '-' + digits.slice(6)
                    setForm({ ...form, phone_work: formatted })
                  }}
                  placeholder="###-###-####"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
            </>
          )}
          {field('Badge Number', 'badge_number')}
          {canManage && (
            <>
              <div>
                <label htmlFor="status" className="block text-sm font-medium text-foreground mb-1">Status</label>
                <select id="status"
                  value={form.status}
                  onChange={(e) => setForm({ ...form, status: e.target.value })}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
                >
                  <option value="active">Active</option>
                  <option value="inactive">Inactive</option>
                </select>
              </div>
              <div>
                {/* Deliberately separate from Status. Somebody who leaves the unit
                    goes inactive but their flights were still the unit's work; a
                    vendor or guest operator's flights never were. */}
                <div className="flex items-start gap-2 mt-6">
                  <input
                    id="counts-toward-totals"
                    type="checkbox"
                    checked={form.counts_toward_totals !== false}
                    onChange={(e) => setForm({ ...form, counts_toward_totals: e.target.checked })}
                    className="mt-0.5 rounded border-border"
                  />
                  <div>
                    <label htmlFor="counts-toward-totals" className="block text-sm font-medium text-foreground cursor-pointer">
                      Counts towards unit totals
                    </label>
                    <p className="text-xs text-muted-foreground">
                      Turn off for a vendor or guest operator. Their flights stay on record but leave the unit&apos;s numbers.
                    </p>
                  </div>
                </div>
              </div>
            </>
          )}
          <div>
            <label htmlFor="notes" className="block text-sm font-medium text-foreground mb-1">Notes</label>
            <textarea id="notes"
              value={form.notes || ''}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm h-20 resize-none"
            />
          </div>
          <div className="flex gap-2 pt-2">
            <button type="submit" disabled={saving} className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2">
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}
              {!saving && (pilot ? 'Update' : 'Add Pilot')}
            </button>
            <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
              Cancel
            </button>
          </div>
        </form>
    </Modal>
  )
}

function MergeModal({ source, pilots, onMerge, onClose }) {
  const [targetId, setTargetId] = useState('')
  const [busy, setBusy] = useState(false)
  const candidates = useMemo(
    () => pilots.filter(p => p.id !== source.id)
      .sort((a, b) => (a.full_name || '').localeCompare(b.full_name || '')),
    [pilots, source.id],
  )
  const target = candidates.find(p => String(p.id) === String(targetId))

  const submit = async () => {
    if (!targetId || busy) return
    setBusy(true)
    try { await onMerge(source, Number(targetId)) } finally { setBusy(false) }
  }

  return (
    <Modal open onClose={onClose} title="Merge Pilot" className="max-w-md">
        <p className="text-sm text-muted-foreground mb-4">
          Move every flight, log, certification, and record from{' '}
          <span className="font-medium text-foreground">{source.full_name}</span>{source.email ? ` (${source.email})` : ''}{' '}
          into the keeper below, then delete{' '}
          <span className="font-medium text-foreground">{source.full_name}</span>. This cannot be undone.
        </p>
        <label htmlFor="merge-target" className="block text-sm font-medium text-foreground mb-1">Keep this pilot</label>
        <select
          id="merge-target"
          value={targetId}
          onChange={(e) => setTargetId(e.target.value)}
          className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
        >
          <option value="">Select keeper…</option>
          {candidates.map(p => (
            <option key={p.id} value={p.id}>{p.full_name}{p.email ? ` (${p.email})` : ''}</option>
          ))}
        </select>
        {source.email && target && !target.email && (
          <p className="text-xs text-muted-foreground mt-2">{target.full_name} will inherit {source.email}.</p>
        )}
        <div className="flex gap-2 pt-4">
          <button
            type="button"
            onClick={submit}
            disabled={!targetId || busy}
            className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2"
          >
            {busy && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy ? 'Merging…' : 'Merge'}
          </button>
          <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
            Cancel
          </button>
        </div>
    </Modal>
  )
}

export default function PilotsPage() {
  const [pilots, setPilots] = useState([])
  const [search, setSearch] = useState('')
  const [modal, setModal] = useState(null) // null | 'add' | pilot object
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [sortKey, setSortKey] = useState('last_name')
  const [sortDir, setSortDir] = useState('asc')
  const [confirmDelete, setConfirmDelete] = useState(null)
  const [mergeSource, setMergeSource] = useState(null)
  const { user, can, canRecord } = useAuth()
  const canManage = can('pilots.manage')
  const canSeeContacts = can('pilots.contacts')
  const toast = useToast()

  const toggleSort = (key) => {
    if (sortKey === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortKey(key); setSortDir('asc') }
  }

  const loadPilots = () => {
    api.get('/pilots').then(setPilots).catch(err => setError(err.message)).finally(() => setLoading(false))
  }

  useEffect(() => { loadPilots() }, [])
  const requirementFlags = useRequirementFlags(can('requirements.view'))

  const handleSave = async (data) => {
    // Contact details reach this page masked without pilots.contacts, so they
    // stay out of the save.
    const body = canSeeContacts ? data : withoutContacts(data)
    try {
      if (data.id) {
        await api.patch(`/pilots/${data.id}`, body)
      } else {
        await api.post('/pilots', body)
      }
      setModal(null)
      loadPilots()
    } catch (err) {
      toast.error(err.message)
    }
  }

  const handleDelete = async (pilot) => {
    try {
      await api.delete(`/pilots/${pilot.id}`)
      loadPilots()
    } catch (err) {
      toast.error(err.message)
    }
  }

  const handleMerge = async (source, targetId) => {
    try {
      const res = await api.post(`/pilots/${targetId}/merge`, { source_id: source.id }, { timeout: 120000 })
      toast.success(`Merged ${source.full_name} (${res.references_moved} records moved)`)
      setMergeSource(null)
      loadPilots()
    } catch (err) {
      toast.error(err.message)
    }
  }

  const filtered = useMemo(() => {
    const list = pilots.filter(p =>
      `${p.first_name} ${p.last_name} ${p.email || ''} ${p.badge_number || ''}`
        .toLowerCase().includes(search.toLowerCase())
    )
    return [...list].sort((a, b) => {
      let aVal, bVal
      if (sortKey === 'last_name') {
        aVal = `${a.last_name} ${a.first_name}`.toLowerCase()
        bVal = `${b.last_name} ${b.first_name}`.toLowerCase()
      } else if (sortKey === 'email') {
        aVal = (a.email || '').toLowerCase()
        bVal = (b.email || '').toLowerCase()
      } else if (sortKey === 'badge_number') {
        aVal = (a.badge_number || '').toLowerCase()
        bVal = (b.badge_number || '').toLowerCase()
      } else if (sortKey === 'status') {
        aVal = (a.status || '').toLowerCase()
        bVal = (b.status || '').toLowerCase()
      } else {
        aVal = (a[sortKey] || '').toString().toLowerCase()
        bVal = (b[sortKey] || '').toString().toLowerCase()
      }
      if (aVal < bVal) return sortDir === 'asc' ? -1 : 1
      if (aVal > bVal) return sortDir === 'asc' ? 1 : -1
      return 0
    })
  }, [pilots, search, sortKey, sortDir])

  if (loading) {
    return <div className="flex items-center justify-center h-64"><div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>
  }

  return (
    <div className="space-y-4">
      {error && <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-4 mb-4">{error}</div>}
      <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2 sm:gap-4">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <input aria-label="Search pilots"
            type="text"
            placeholder="Search pilots..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
        {canManage && can('reports.export') && (
          <button
            onClick={() => api.download('/export/pilots/csv')}
            className="flex items-center justify-center gap-1.5 px-3 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90"
          >
            <Download className="w-4 h-4" /> Export CSV
          </button>
        )}
        {canManage && (
          <button
            onClick={() => setModal('add')}
            className="flex items-center justify-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90"
          >
            <Plus className="w-4 h-4" /> Add Pilot
          </button>
        )}
      </div>

      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('last_name')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('last_name'))() } }} tabIndex={0}>
                Name{sortKey === 'last_name' && (sortDir === 'asc' ? <ChevronUp className="w-3 h-3 inline ml-1" /> : <ChevronDown className="w-3 h-3 inline ml-1" />)}
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none hidden md:table-cell" onClick={() => toggleSort('email')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('email'))() } }} tabIndex={0}>
                Email{sortKey === 'email' && (sortDir === 'asc' ? <ChevronUp className="w-3 h-3 inline ml-1" /> : <ChevronDown className="w-3 h-3 inline ml-1" />)}
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none hidden md:table-cell" onClick={() => toggleSort('badge_number')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('badge_number'))() } }} tabIndex={0}>
                Badge #{sortKey === 'badge_number' && (sortDir === 'asc' ? <ChevronUp className="w-3 h-3 inline ml-1" /> : <ChevronDown className="w-3 h-3 inline ml-1" />)}
              </th>
              <th className="text-left px-4 py-3 font-medium text-muted-foreground cursor-pointer hover:text-foreground select-none" onClick={() => toggleSort('status')} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); (() => toggleSort('status'))() } }} tabIndex={0}>
                Status{sortKey === 'status' && (sortDir === 'asc' ? <ChevronUp className="w-3 h-3 inline ml-1" /> : <ChevronDown className="w-3 h-3 inline ml-1" />)}
              </th>
              <th className="text-right px-4 py-3 font-medium text-muted-foreground">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((p) => (
              <tr key={p.id} className="border-b border-border/50 hover:bg-accent/30 transition-colors">
                <td className="px-4 py-3">
                  <Link to={`/pilots/${p.id}`} className="flex items-center gap-2 text-primary hover:underline">
                    <div className="w-8 h-8 rounded-full bg-primary/15 flex items-center justify-center text-primary text-xs font-medium">
                      {(p.first_name?.[0] || '?')}{(p.last_name?.[0] || '')}
                    </div>
                    {p.full_name}
                  </Link>
                </td>
                <td className="px-4 py-3 text-foreground hidden md:table-cell">{p.email || '—'}</td>
                <td className="px-4 py-3 text-foreground hidden md:table-cell">{p.badge_number || '—'}</td>
                <td className="px-4 py-3">
                  <span className={`inline-flex px-2 py-0.5 rounded-full text-xs font-medium ${
                    p.status === 'active' ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'
                  }`}>
                    {p.status}
                  </span>
                  <RequirementFlagBadges flags={requirementFlags[p.id]} className="ml-1.5" />
                </td>
                <td className="px-4 py-3 text-right">
                  <div className="flex items-center justify-end gap-1">
                    {canRecord('pilots.edit', ownsPilot(user, p.id)) && (
                      <button onClick={() => setModal(p)} className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent" aria-label="Edit">
                        <Edit className="w-4 h-4" />
                      </button>
                    )}
                    {canManage && (
                      <>
                        <button onClick={() => setMergeSource(p)} className="p-1.5 text-muted-foreground hover:text-foreground rounded-lg hover:bg-accent" aria-label="Merge into another pilot" title="Merge into another pilot">
                          <GitMerge className="w-4 h-4" />
                        </button>
                        <button onClick={() => setConfirmDelete(p)} className="p-1.5 text-muted-foreground hover:text-destructive rounded-lg hover:bg-destructive/10" aria-label="Deactivate pilot" title="Deactivate">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr><td colSpan={5} className="px-4 py-12 text-center text-muted-foreground">No pilots found</td></tr>
            )}
          </tbody>
        </table>
        </div>
      </div>

      {modal && (
        <PilotModal
          pilot={modal === 'add' ? null : modal}
          canManage={canManage}
          canSeeContacts={canSeeContacts}
          onSave={handleSave}
          onClose={() => setModal(null)}
        />
      )}

      {mergeSource && (
        <MergeModal
          source={mergeSource}
          pilots={pilots}
          onMerge={handleMerge}
          onClose={() => setMergeSource(null)}
        />
      )}

      <ConfirmDialog
        open={!!confirmDelete}
        onClose={() => setConfirmDelete(null)}
        onConfirm={() => handleDelete(confirmDelete)}
        title="Deactivate Pilot"
        message={confirmDelete ? `Are you sure you want to deactivate ${confirmDelete.first_name} ${confirmDelete.last_name}?` : ''}
        confirmLabel="Deactivate"
      />
    </div>
  )
}
