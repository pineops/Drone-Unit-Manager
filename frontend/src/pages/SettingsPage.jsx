import React, { useState, useEffect, useCallback } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { useToast } from '@/contexts/ToastContext'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Modal } from '@/components/ui/Modal'
import RolePermissionsGrid from '@/components/settings/RolePermissionsGrid'
import DigestPreferencesCard from '@/components/settings/DigestPreferencesCard'
import EmailReadinessCard from '@/components/settings/EmailReadinessCard'
import SignedInDevicesCard from '@/components/settings/SignedInDevicesCard'
import SignInSecurityCard from '@/components/settings/SignInSecurityCard'
import OutsideServicesCard from '@/components/settings/OutsideServicesCard'
import { ADDRESS_LOOKUP, OFF_MESSAGES } from '@/lib/outsideServices'
import { useConfirm } from '@/hooks/useConfirm'
import { sortPilotsActiveFirst } from '@/lib/formatters'
import { DEFAULT_ORG_LOCATION } from '@/lib/location'
import { TIMEZONES } from '@/lib/utils'
import { IDLE_LOCK_MINUTES, idleLockLabel } from '@/lib/idleLock'
import { Save, Loader2, Upload, Download, UserPlus, Key, Trash2, Shield, Image as ImageIcon, ChevronUp, ChevronDown, ExternalLink, X, Edit2, MapPin, Search, GripVertical, AlertTriangle } from 'lucide-react'
import { SIDEBAR_META, GROUP_ORDER } from '@/lib/sidebarNav'

const IntegrationsContent = React.lazy(() => import('@/pages/IntegrationsPage'))
const ApiTokensSection = React.lazy(() => import('@/components/ApiTokensSection'))

const DEFAULT_PLACES = ['North', 'Central', 'South']

// Rows are edited in place and removed from the middle, so each needs an
// identity of its own. Keyed by index, React reuses the input that held a
// deleted row's text for whichever row shifts up into its position, and the
// wrong name appears in the wrong box. The id never leaves the component: the
// setting is stored as a plain array of strings.
let placeIdCounter = 0
const asPlace = (value) => ({ id: ++placeIdCounter, value })

// Parse a JSON-encoded setting, returning fallback for missing or invalid input.
function parseJsonSetting(raw, fallback) {
  if (raw === undefined || raw === null) return fallback
  try { return JSON.parse(raw) } catch { return fallback }
}

// Merge a saved sidebar config over the shared nav metadata: new items are
// appended after the saved ones (as the sidebar shows them), saved
// visibility/order win, and each item keeps its group (so the editor can
// present the same grouping the sidebar renders). Returns defaults for a missing
// or invalid config.
function buildSidebarItems(rawConfig) {
  const defaults = SIDEBAR_META.map((item, i) => ({ ...item, visible: true, order: i }))
  const parsed = parseJsonSetting(rawConfig, null)
  if (!Array.isArray(parsed)) return defaults
  const configMap = {}
  parsed.forEach(c => { configMap[c.to] = c })
  return SIDEBAR_META.map((item, i) => {
    const existing = configMap[item.to]
    return {
      ...item,
      visible: existing ? existing.visible !== false : true,
      order: existing ? existing.order : parsed.length + i,
    }
  }).sort((a, b) => a.order - b.order)
}

/** Why the server would refuse a new password (auth.py _validate_password), or null. */
function passwordProblem(password) {
  if (password.length < 12) return 'Password must be at least 12 characters'
  if (!/[A-Z]/.test(password)) return 'Password must contain at least one uppercase letter'
  if (!/\d/.test(password)) return 'Password must contain at least one number'
  return null
}

/** A pilot login with no linked pilot record owns no profile and only the flights
 *  it logged, so Own settings do little for it until an admin links it. */
function NoLinkedPilotBadge({ user }) {
  if (user.role !== 'pilot' || user.pilot_id) return null
  return (
    <span title="Link this login to its pilot record so Own permissions cover that pilot's flights and profile"
      className="inline-block mt-1 px-2 py-0.5 rounded-full text-xs font-medium bg-warning-bg text-warning">
      No linked pilot
    </span>
  )
}

/** Under the profile email: where sign-in codes go, and what is waiting. */
function EmailStatus({ user }) {
  const toast = useToast()
  const { updateUser } = useAuth()
  const [sending, setSending] = useState(false)
  const sendLink = async () => {
    setSending(true)
    try {
      updateUser(await api.post('/auth/email-change', { email: user.email }))
      toast.success(`A confirmation link was sent to ${user.email}`)
    } catch (err) { toast.error(err.message) }
    finally { setSending(false) }
  }
  let text = 'No email address yet. Sign-in codes and password reset links need one.'
  if (user?.pending_email) {
    text = `Waiting for ${user.pending_email} to open its confirmation link. Until then codes go to the current address.`
  } else if (user?.email && user.email_confirmed_at) {
    text = 'Confirmed. Sign-in codes and password reset links go here.'
  } else if (user?.email) {
    text = 'Not confirmed yet. The first sign-in code you enter confirms it, or a confirmation link.'
  }
  return (
    <div className="mt-1.5">
      <p id="profile-email-hint" className="text-xs text-muted-foreground">{text}</p>
      {user?.email && !user.email_confirmed_at && !user.pending_email && (
        <button type="button" onClick={sendLink} disabled={sending}
          className="mt-1 text-xs text-primary underline-offset-2 hover:underline disabled:opacity-50">
          {sending ? 'Sending...' : 'Send a confirmation link'}
        </button>
      )}
    </div>
  )
}

/** On a user row: a dormant lock, or an address not yet confirmed. */
function SignInBadges({ user }) {
  return (
    <>
      {user.locked_at && (
        <span title="Not signed in for the set number of days. A password reset unlocks it."
          className="inline-block mt-1 mr-1 px-2 py-0.5 rounded-full text-xs font-medium bg-danger-bg text-danger">
          Locked: not used
        </span>
      )}
      {user.email && !user.email_confirmed_at && (
        <span title="Confirmed by the first sign-in code entered, or a confirmation link"
          className="inline-block mt-1 mr-1 px-2 py-0.5 rounded-full text-xs font-medium bg-warning-bg text-warning">
          Email not confirmed
        </span>
      )}
      {user.pending_email && (
        <span className="inline-block mt-1 px-2 py-0.5 rounded-full text-xs font-medium bg-secondary text-muted-foreground">
          Waiting for {user.pending_email}
        </span>
      )}
    </>
  )
}

export default function SettingsPage() {
  const [searchParams] = useSearchParams()
  // Flight Requirements was a Settings tab before it moved to Compliance; old links still land there.
  if (searchParams.get('tab') === 'requirements') return <Navigate to="/compliance?tab=requirements" replace />
  return <SettingsTabs />
}

function SettingsTabs() {
  // A tab can be linked to, e.g. /settings?tab=users.
  const [searchParams] = useSearchParams()
  const [requestedTab, setRequestedTab] = useState(() => searchParams.get('tab') || 'general')
  const [settings, setSettings] = useState({})
  // The General fields stay disabled until the stored values arrive, so
  // nothing typed early is wiped when the loaded value replaces it.
  const [settingsLoaded, setSettingsLoaded] = useState(false)
  const [saving, setSaving] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportedBytes, setExportedBytes] = useState(0)
  const [includeTelemetry, setIncludeTelemetry] = useState(false)

  // Automated backup state
  const [backupStatus, setBackupStatus] = useState(null)
  const [backupForm, setBackupForm] = useState({ enabled: true, retention: 7, hour: 3 })
  const [savingBackup, setSavingBackup] = useState(false)
  const [backupKey, setBackupKey] = useState('')
  const [backupKeyError, setBackupKeyError] = useState('')
  const [savingBackupKey, setSavingBackupKey] = useState(false)
  const { isAdmin, can, user: currentUser, updateUser } = useAuth()
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()

  // Own profile: only an admin may change a display name
  const [profile, setProfile] = useState({
    display_name: currentUser?.display_name || '', email: currentUser?.email || '',
  })
  const [profilePassword, setProfilePassword] = useState('')
  const typedEmail = profile.email.trim()
  const emailChanging = typedEmail !== '' && typedEmail !== (currentUser?.email || '')
  // The signed-in user is fetched again on focus, so take up values that
  // changed on the server since the card was filled.
  const profileSource = [currentUser?.id, currentUser?.display_name, currentUser?.email].join('\n')
  const [shownSource, setShownSource] = useState(profileSource)
  if (profileSource !== shownSource) {
    setShownSource(profileSource)
    setProfile({ display_name: currentUser?.display_name || '', email: currentUser?.email || '' })
  }
  const [savingProfile, setSavingProfile] = useState(false)

  // User management state
  const [users, setUsers] = useState([])
  const [pilots, setPilots] = useState([])
  const [showAddUser, setShowAddUser] = useState(false)
  const [newUser, setNewUser] = useState({ username: '', password: '', display_name: '', email: '', role: 'pilot', pilot_id: '' })
  const [addingUser, setAddingUser] = useState(false)

  // The running version, and whether the API docs exist (only when the server
  // sets EXPOSE_API_DOCS), and the server's warnings. All come from the admin-only health details.
  const [apiDocs, setApiDocs] = useState(false)
  const [appVersion, setAppVersion] = useState('')
  const [healthWarnings, setHealthWarnings] = useState([])
  useEffect(() => {
    if (!isAdmin) return
    api.get('/health/details').then(h => {
      setApiDocs(h?.api_docs === true)
      setAppVersion(h?.version || '')
      setHealthWarnings(Array.isArray(h?.warnings) ? h.warnings : [])
    }).catch(() => {})
  }, [isAdmin])

  // Logo state
  const [logoUrl, setLogoUrl] = useState(null)
  const [uploadingLogo, setUploadingLogo] = useState(false)

  // Sidebar config state
  const [sidebarItems, setSidebarItems] = useState([])
  const [savingSidebar, setSavingSidebar] = useState(false)
  const [showSidebarGroups, setShowSidebarGroups] = useState(true)
  const [draggedIdx, setDraggedIdx] = useState(null)

  // Certification status labels state
  const [certLabels, setCertLabels] = useState({})
  const [savingCertLabels, setSavingCertLabels] = useState(false)

  // Weather thresholds state
  const [weatherThresholds, setWeatherThresholds] = useState({})
  const [savingWeatherThresholds, setSavingWeatherThresholds] = useState(false)

  // Mission purposes state
  const [purposeRows, setPurposeRows] = useState([])
  const [newPurpose, setNewPurpose] = useState('')
  const [savingPurposes, setSavingPurposes] = useState(false)

  // Drone location places state
  const [dronePlaces, setDronePlaces] = useState(() => DEFAULT_PLACES.map(asPlace))

  // Default location (org) state
  const [addressQuery, setAddressQuery] = useState('')
  const [geoResult, setGeoResult] = useState(null)
  const [geoLoading, setGeoLoading] = useState(false)
  const [savingLocation, setSavingLocation] = useState(false)

  const handleGeocodeSearch = async () => {
    const q = addressQuery.trim()
    if (q.length < 2) { toast.error('Enter an address to search'); return }
    setGeoLoading(true)
    try {
      const result = await api.get('/geocode?q=' + encodeURIComponent(q))
      setGeoResult(result)
    } catch (err) {
      setGeoResult(null)
      toast.error(err.message?.includes('No match') ? 'No match for that address' : 'Lookup failed')
    } finally {
      setGeoLoading(false)
    }
  }

  const handleSaveLocation = async () => {
    if (!geoResult) return
    setSavingLocation(true)
    try {
      await api.put('/settings/bulk', [
        { key: 'org_default_lat', value: String(geoResult.lat) },
        { key: 'org_default_lon', value: String(geoResult.lon) },
        { key: 'org_location_name', value: geoResult.display_name },
      ])
      setSettings(prev => ({
        ...prev,
        org_default_lat: String(geoResult.lat),
        org_default_lon: String(geoResult.lon),
        org_location_name: geoResult.display_name,
      }))
      setGeoResult(null)
      setAddressQuery('')
      toast.success('Default location saved')
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSavingLocation(false)
    }
  }

  // Unsaved changes state
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false)

  useEffect(() => {
    if (!hasUnsavedChanges) return
    const handler = (e) => {
      e.preventDefault()
      e.returnValue = ''
    }
    globalThis.addEventListener('beforeunload', handler)
    return () => globalThis.removeEventListener('beforeunload', handler)
  }, [hasUnsavedChanges])

  // Change password state
  const [pwForm, setPwForm] = useState({ current_password: '', new_password: '', confirm_password: '' })
  const [pwMsg, setPwMsg] = useState(null)
  const [changingPw, setChangingPw] = useState(false)
  // Bumped when a password change signs the other devices out, so their list reloads.
  const [devicesVersion, setDevicesVersion] = useState(0)
  // Bumped after a profile save, so Email Readiness sees an admin's own new address.
  const [readinessVersion, setReadinessVersion] = useState(0)

  // Edit user state
  const [editUser, setEditUser] = useState(null)
  const [editUserForm, setEditUserForm] = useState({ display_name: '', role: '', pilot_id: '', email: '' })
  const [savingEditUser, setSavingEditUser] = useState(false)

  const openEditUser = (u) => {
    setEditUser(u)
    setEditUserForm({
      display_name: u.display_name || '',
      role: u.role || 'viewer',
      pilot_id: u.pilot_id ? String(u.pilot_id) : '',
      email: u.email || '',
    })
  }

  const handleSaveEditUser = async () => {
    if (!editUser) return
    const displayName = editUserForm.display_name.trim()
    if (!displayName) { toast.error('Required: Display Name'); return }
    setSavingEditUser(true)
    try {
      const payload = { display_name: displayName, role: editUserForm.role }
      payload.pilot_id = editUserForm.pilot_id ? Number.parseInt(editUserForm.pilot_id, 10) : 0
      // Sent only when edited: a user with no email takes the linked pilot's.
      const email = editUserForm.email.trim()
      if (email !== (editUser.email || '')) payload.email = email
      const updated = await api.patch(`/auth/users/${editUser.id}`, payload)
      setUsers(users.map(x => x.id === editUser.id ? updated : x))
      setEditUser(null)
      // A confirmed address changes only when the new one opens its link.
      toast.success(updated.pending_email && updated.pending_email !== editUser.pending_email
        ? `User updated. The new address takes effect when ${updated.pending_email} opens its confirmation link.`
        : 'User updated')
    } catch (err) { toast.error(err.message) }
    finally { setSavingEditUser(false) }
  }

  const handleSendUserConfirmLink = async (u) => {
    try {
      const updated = await api.post(`/auth/users/${u.id}/confirm-link`)
      setUsers(prev => prev.map(x => x.id === u.id ? updated : x))
      // Only while that user's dialog is still open: closed or switched to
      // another user meanwhile, it stays that way.
      setEditUser(prev => prev?.id === u.id ? updated : prev)
      toast.success(`A confirmation link was sent to ${u.email}`)
    } catch (err) { toast.error(err.message) }
  }

  // Closes the edit window first, so the confirmation is not a dialog on a dialog.
  const handleEndUserSessions = (u) => {
    setEditUser(null)
    requestConfirm({
      title: 'Sign out of all devices',
      message: `This signs ${u.display_name} out on every device. They can sign in again with their password.`,
      confirmLabel: 'Sign out of all devices',
      onConfirm: async () => {
        try {
          const result = await api.post(`/auth/users/${u.id}/end-sessions`)
          const count = result?.sessions_ended ?? 0
          toast.success(`${u.display_name} was signed out of ${count} ${count === 1 ? 'device' : 'devices'}`)
        } catch (err) { toast.error(err.message) }
      },
    })
  }

  const handleSaveProfile = async () => {
    const displayName = profile.display_name.trim()
    if (isAdmin && !displayName) { toast.error('Required: Display Name'); return }
    setSavingProfile(true)
    try {
      const payload = isAdmin ? { display_name: displayName, email: profile.email } : { email: profile.email }
      // A new address needs the current password, and is not used until it
      // opens the link the server sent it.
      if (emailChanging) payload.current_password = profilePassword
      const updated = await api.patch('/auth/me', payload)
      updateUser(updated)
      setProfile(p => ({ ...p, email: updated.email || '' }))
      setReadinessVersion(v => v + 1)
      setProfilePassword('')
      if (updated.pending_email && updated.pending_email !== currentUser?.pending_email) {
        toast.success(`Profile saved. Open the link sent to ${updated.pending_email} to start using it.`)
      } else {
        toast.success('Profile saved')
      }
    } catch (err) { toast.error(err.message) }
    finally { setSavingProfile(false) }
  }

  // Reset password state
  const [resetUserId, setResetUserId] = useState(null)
  const [resetPw, setResetPw] = useState('')

  // The flight_purposes table is the source of truth: it is what the Flights
  // and Flight-detail dropdowns read. Editing here used to write a separate
  // mission_purposes setting instead, so removing an option changed nothing on
  // the flight pages.
  const canReadPurposeUsage = can('flights.review')
  const loadPurposes = useCallback(() => {
    if (!canReadPurposeUsage) return
    api.get('/flights/purposes/usage')
      .then(rows => { if (Array.isArray(rows)) setPurposeRows(rows) })
      .catch(() => {})
  }, [canReadPurposeUsage])

  const loadBackupStatus = () => {
    if (!isAdmin) return
    api.get('/backup/status').then(status => {
      setBackupStatus(status)
      setBackupKey(status.public_key || '')
      setBackupForm({
        enabled: status.enabled !== false,
        retention: status.retention ?? 7,
        hour: status.hour ?? 3,
      })
    }).catch(() => {})
  }

  useEffect(() => { loadBackupStatus() }, [isAdmin]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleSaveBackupKey = async () => {
    setSavingBackupKey(true)
    setBackupKeyError('')
    try {
      await api.put('/settings', { key: 'backup_public_key', value: backupKey.trim() })
      toast.success('Backup public key saved')
      loadBackupStatus()
    } catch (err) {
      setBackupKeyError(err.message)
    } finally {
      setSavingBackupKey(false)
    }
  }

  const handleSaveBackupSettings = async () => {
    setSavingBackup(true)
    try {
      await api.put('/settings/bulk', [
        { key: 'backup_enabled', value: backupForm.enabled ? 'true' : 'false' },
        { key: 'backup_retention', value: String(backupForm.retention) },
        { key: 'backup_hour', value: String(backupForm.hour) },
      ])
      toast.success('Backup settings saved')
      loadBackupStatus()
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSavingBackup(false)
    }
  }

  const addPurpose = async () => {
    const name = newPurpose.trim()
    if (!name) return
    setSavingPurposes(true)
    try {
      await api.post('/flights/purposes', { name })
      setNewPurpose('')
      loadPurposes()
      toast.success(`Added "${name}"`)
    } catch (err) {
      // The API rejects names differing only in case, which is how "CPTED" and
      // "CPTEd" both ended up in the list; surface that reason rather than
      // failing silently.
      toast.error(err.message)
    } finally {
      setSavingPurposes(false)
    }
  }

  const handlePurposeKeyDown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      void addPurpose()
    }
  }

  const requestPurposeDelete = (purpose) => {
    const flights = purpose.flight_count || 0
    const missions = purpose.mission_count || 0
    const parts = []
    if (flights) parts.push(`${flights} flight${flights === 1 ? '' : 's'} will have their purpose cleared and will show as "—"`)
    if (missions) parts.push(`${missions} mission log${missions === 1 ? '' : 's'} will keep "${purpose.name}" as their written reason`)

    requestConfirm({
      title: `Delete "${purpose.name}"?`,
      message: parts.length
        ? `${parts.join('. ')}. This cannot be undone.`
        : `Nothing currently uses "${purpose.name}", so no records will change.`,
      confirmLabel: 'Delete purpose',
      confirmVariant: 'destructive',
      onConfirm: async () => {
        try {
          const res = await api.delete(`/flights/purposes/${purpose.id}`)
          loadPurposes()
          toast.success(
            res?.flights_cleared
              ? `Deleted "${purpose.name}" and cleared it from ${res.flights_cleared} flight(s)`
              : `Deleted "${purpose.name}"`
          )
        } catch (err) {
          toast.error(err.message)
        }
      },
    })
  }

  useEffect(() => {
    api.get('/settings').then(data => {
      const map = {}
      data.forEach(s => { map[s.key] = s.value })
      setSettings(map)
      setSettingsLoaded(true)
      if (map.org_logo) setLogoUrl(map.org_logo + '?t=' + Date.now())
      setSidebarItems(buildSidebarItems(map.sidebar_config))
      // Sidebar group headers default to shown unless explicitly disabled.
      if (map.sidebar_show_groups !== undefined) {
        setShowSidebarGroups(map.sidebar_show_groups !== 'false')
      }
      const certLabelsSaved = parseJsonSetting(map.cert_status_labels, null)
      if (certLabelsSaved) setCertLabels(certLabelsSaved)
      const thresholdsSaved = parseJsonSetting(map.weather_thresholds, null)
      if (thresholdsSaved) setWeatherThresholds(thresholdsSaved)
      loadPurposes()
      const placesSaved = parseJsonSetting(map.drone_location_places, null)
      if (Array.isArray(placesSaved)) setDronePlaces(placesSaved.map(asPlace))
    }).catch(console.error)
    if (isAdmin) {
      api.get('/auth/users').then(setUsers).catch(console.error)
      api.get('/pilots').then(setPilots).catch(console.error)
    }
  }, [isAdmin])

  const handleAddUser = async (e) => {
    e.preventDefault()
    setAddingUser(true)
    try {
      const payload = { ...newUser }
      if (payload.pilot_id) {
        payload.pilot_id = Number.parseInt(payload.pilot_id, 10)
      } else {
        delete payload.pilot_id
      }
      const created = await api.post('/auth/users', payload)
      setUsers([...users, created])
      setNewUser({ username: '', password: '', display_name: '', email: '', role: 'pilot', pilot_id: '' })
      setShowAddUser(false)
    } catch (err) { toast.error(err.message) }
    finally { setAddingUser(false) }
  }

  const handleDeleteUser = (id) => {
    requestConfirm({
      title: 'Delete User',
      message: 'Delete this user?',
      onConfirm: async () => {
        try {
          await api.delete(`/auth/users/${id}`)
          setUsers(users.filter(u => u.id !== id))
        } catch (err) { toast.error(err.message) }
      }
    })
  }

  const handleToggleActive = async (u) => {
    try {
      const updated = await api.patch(`/auth/users/${u.id}`, { is_active: !u.is_active })
      setUsers(users.map(x => x.id === u.id ? updated : x))
    } catch (err) { toast.error(err.message) }
  }

  const handleChangeRole = async (u, role) => {
    try {
      const updated = await api.patch(`/auth/users/${u.id}`, { role })
      setUsers(users.map(x => x.id === u.id ? updated : x))
    } catch (err) { toast.error(err.message) }
  }

  const handleResetPassword = async (userId) => {
    const problem = passwordProblem(resetPw)
    if (problem) { toast.warning(problem); return }
    try {
      await api.post(`/auth/users/${userId}/reset-password`, { new_password: resetPw })
      setResetUserId(null)
      setResetPw('')
      toast.success('Password reset successfully')
    } catch (err) { toast.error(err.message) }
  }

  const handleChangePassword = async (e) => {
    e.preventDefault()
    if (pwForm.new_password !== pwForm.confirm_password) {
      setPwMsg({ ok: false, message: 'Passwords do not match' }); return
    }
    setChangingPw(true)
    try {
      // Changing the password ends every session, this one included; the
      // server sets a new session cookie so this browser carries on.
      const result = await api.post('/auth/change-password', {
        current_password: pwForm.current_password,
        new_password: pwForm.new_password,
      })
      setPwMsg({ ok: true, message: `${result.message}. Other signed-in devices were signed out.` })
      setDevicesVersion(v => v + 1)
      setPwForm({ current_password: '', new_password: '', confirm_password: '' })
    } catch (err) {
      setPwMsg({ ok: false, message: err.message })
    } finally { setChangingPw(false) }
  }

  const handleSave = async () => {
    const changed = changedInputs()
    if ('org_name' in changed) {
      changed.org_name = changed.org_name.trim()
      if (!changed.org_name) { toast.error('Required: Organization Name'); return }
    }
    setSaving(true)
    try {
      const items = Object.entries(changed).map(([key, value]) => ({ key, value }))
      if (items.length) await api.put('/settings/bulk', items)
      setSettings(prev => ({ ...prev, ...changed }))
      setHasUnsavedChanges(false)
      toast.success(items.length ? 'Settings saved!' : 'No changes to save')
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSaving(false)
    }
  }

  // Use refs for settings inputs to avoid re-renders on keystroke/paste
  const inputRefs = React.useRef({})

  // Only the fields on this card whose value differs from what was loaded.
  // Sending every loaded key reverted changes saved since by other cards,
  // other tabs or other admins (sidebar, SMTP, sync intervals).
  const changedInputs = () => {
    const changed = {}
    for (const [key, ref] of Object.entries(inputRefs.current)) {
      if (!ref) continue
      // A password field left empty keeps the stored secret.
      if (ref.type === 'password' && ref.value === '') continue
      if (ref.value !== shownValue(key)) changed[key] = ref.value
    }
    return changed
  }

  // What a field showed when the settings loaded. The two selects show a
  // default when nothing (or nothing valid) is stored; an untouched default is
  // not a change.
  const shownValue = (key) => {
    if (key === 'display_timezone') return settings.display_timezone || 'America/Chicago'
    if (key === 'idle_lock_minutes') {
      return IDLE_LOCK_MINUTES.map(String).includes(settings.idle_lock_minutes) ? settings.idle_lock_minutes : '30'
    }
    return settings[key] ?? ''
  }

  const field = (label, key, type = 'text', description = '') => {
    const isPassword = type === 'password'
    const hasMaskedValue = isPassword && settings[key]?.includes('********')
    const fieldId = `setting-${key}`
    return (
      <div>
        <label htmlFor={fieldId} className="block text-sm font-medium text-foreground mb-1">{label}</label>
        {description && <p className="text-xs text-muted-foreground mb-1.5">{description}</p>}
        <input
          id={fieldId}
          type={type}
          ref={el => { inputRefs.current[key] = el }}
          key={`${key}-${settings[key] === undefined ? 'loading' : 'loaded'}`}
          defaultValue={isPassword ? '' : (settings[key] || '')}
          placeholder={hasMaskedValue ? 'Token saved (enter new to replace)' : ''}
          className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          disabled={!isAdmin || !settingsLoaded}
          onInput={() => setHasUnsavedChanges(true)}
        />
      </div>
    )
  }

  const TABS = [
    { id: 'general', label: 'General' },
    ...(isAdmin ? [{ id: 'users', label: 'Users' }] : []),
    ...(isAdmin ? [{ id: 'integrations', label: 'Integrations' }] : []),
    ...(isAdmin ? [{ id: 'api-tokens', label: 'API Tokens' }] : []),
  ]
  // A linked or remembered tab the user cannot see falls back to General.
  const activeTab = TABS.some(tab => tab.id === requestedTab) ? requestedTab : 'general'

  const renderUsersTab = () => {
    if (activeTab !== 'users' || !isAdmin) return null
    return (
        <div className="max-w-2xl space-y-6">
          {/* User Management */}
          <div className="bg-card border border-border rounded-xl p-6">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
              <h3 className="text-lg font-semibold text-foreground flex items-center gap-2">
                <Shield className="w-5 h-5" /> User Management
              </h3>
              <button onClick={() => setShowAddUser(!showAddUser)}
                className="flex items-center gap-2 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90">
                <UserPlus className="w-4 h-4" /> Add User
              </button>
            </div>

            {/* Role descriptions */}
            <div className="mb-4 p-3 bg-muted/30 rounded-lg text-xs text-muted-foreground space-y-1">
              <p><span className="font-medium text-foreground">Admin:</span> Full access, always on: settings, API keys, user management, audit logs</p>
              <p><span className="font-medium text-foreground">Supervisor, Pilot and Viewer:</span> What each role can do is set in Role Permissions below. Viewers can never change unit data.</p>
            </div>

            {/* Add user form */}
            {showAddUser && (
              <form onSubmit={handleAddUser} className="mb-4 p-4 bg-muted/20 rounded-lg border border-border space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="username" className="block text-sm font-medium text-foreground mb-1">Username</label>
                    <input id="username" type="text" value={newUser.username} onChange={e => setNewUser({...newUser, username: e.target.value})} required
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div>
                    <label htmlFor="display-name" className="block text-sm font-medium text-foreground mb-1">Display Name</label>
                    <input id="display-name" type="text" value={newUser.display_name} onChange={e => setNewUser({...newUser, display_name: e.target.value})} required
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="new-user-email" className="block text-sm font-medium text-foreground mb-1">Email</label>
                    <input id="new-user-email" type="email" value={newUser.email} onChange={e => setNewUser({...newUser, email: e.target.value})} required
                      aria-describedby="new-user-email-hint"
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                    <p id="new-user-email-hint" className="text-xs text-muted-foreground mt-2">Sign-in codes and password reset links go here.</p>
                  </div>
                  <div>
                    <label htmlFor="password" className="block text-sm font-medium text-foreground mb-1">Password</label>
                    <input id="password" type="password" value={newUser.password} onChange={e => setNewUser({...newUser, password: e.target.value})} required minLength={12}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                    <p className="text-xs text-muted-foreground mt-2">Username and password are case-sensitive.</p>
                  </div>
                  <div>
                    <label htmlFor="role" className="block text-sm font-medium text-foreground mb-1">Role</label>
                    <select id="role" value={newUser.role} onChange={e => setNewUser({...newUser, role: e.target.value})}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                      <option value="admin">Admin</option>
                      <option value="supervisor">Supervisor</option>
                      <option value="pilot">Pilot</option>
                      <option value="viewer">Viewer</option>
                    </select>
                  </div>
                  <div className="sm:col-span-2">
                    <label htmlFor="link-to-pilot" className="block text-sm font-medium text-foreground mb-1">Link to Pilot</label>
                    <select id="link-to-pilot" value={newUser.pilot_id} onChange={e => setNewUser({...newUser, pilot_id: e.target.value})}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                      <option value="">-- No pilot linked --</option>
                      {sortPilotsActiveFirst(pilots).map(p => (
                        <option key={p.id} value={p.id}>{p.full_name}{p.badge_number ? ` (Badge: ${p.badge_number})` : ''}</option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="flex gap-2">
                  <button type="submit" disabled={addingUser}
                    className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
                    {addingUser ? 'Creating...' : 'Create User'}
                  </button>
                  <button type="button" onClick={() => setShowAddUser(false)}
                    className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {/* User list */}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border">
                    <th className="text-left px-3 py-2 font-medium text-muted-foreground">User</th>
                    <th className="text-left px-3 py-2 font-medium text-muted-foreground">Role</th>
                    <th className="text-left px-3 py-2 font-medium text-muted-foreground">Status</th>
                    <th className="text-right px-3 py-2 font-medium text-muted-foreground">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map(u => (
                    <tr key={u.id} className="border-b border-border/50">
                      <td className="px-3 py-2">
                        <div className="font-medium text-foreground">{u.display_name}</div>
                        <div className="text-xs text-muted-foreground">{u.username}</div>
                        <NoLinkedPilotBadge user={u} />
                        <SignInBadges user={u} />
                      </td>
                      <td className="px-3 py-2">
                        <select aria-label={`Role for ${u.username}`} value={u.role} onChange={e => handleChangeRole(u, e.target.value)}
                          disabled={u.id === currentUser?.id}
                          className="px-2 py-1 bg-secondary border border-border rounded text-xs text-foreground disabled:opacity-50">
                          <option value="admin">Admin</option>
                          <option value="supervisor">Supervisor</option>
                          <option value="pilot">Pilot</option>
                          <option value="viewer">Viewer</option>
                        </select>
                      </td>
                      <td className="px-3 py-2">
                        <button onClick={() => handleToggleActive(u)} disabled={u.id === currentUser?.id}
                          className={`min-h-6 px-2 py-0.5 rounded-full text-xs font-medium ${u.is_active ? 'bg-success-bg text-success' : 'bg-danger-bg text-danger'} disabled:opacity-50`}>
                          {u.is_active ? 'Active' : 'Disabled'}
                        </button>
                      </td>
                      <td className="px-3 py-2 text-right">
                        <div className="flex items-center justify-end gap-1">
                          {resetUserId === u.id ? (
                            <div className="flex items-center gap-1">
                              <input aria-label={`New password for ${u.username}`} type="password" placeholder="New password" value={resetPw} onChange={e => setResetPw(e.target.value)}
                                className="w-28 px-2 py-1 bg-secondary border border-border rounded text-xs text-foreground" />
                              <button onClick={() => handleResetPassword(u.id)} className="px-2 py-1 bg-primary text-primary-foreground rounded text-xs">Set</button>
                              <button onClick={() => { setResetUserId(null); setResetPw('') }} className="px-2 py-1 bg-secondary text-secondary-foreground rounded text-xs">Cancel</button>
                            </div>
                          ) : (
                            <>
                              <button onClick={() => openEditUser(u)} title="Edit user"
                                className="p-1.5 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30">
                                <Edit2 className="w-3.5 h-3.5" />
                              </button>
                              <button onClick={() => setResetUserId(u.id)} title="Reset password"
                                className="p-1.5 text-muted-foreground hover:text-foreground rounded hover:bg-accent/30">
                                <Key className="w-3.5 h-3.5" />
                              </button>
                              {u.id !== currentUser?.id && (
                                <button onClick={() => handleDeleteUser(u.id)} title="Delete user"
                                  className="p-1.5 text-muted-foreground hover:text-destructive rounded hover:bg-accent/30">
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <RolePermissionsGrid />
        </div>
    )
  }

  const renderCertLabels = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Certification Status Labels</h3>
          <p className="text-sm text-muted-foreground mb-3">Customize the display names for certification statuses.</p>
          <div className="space-y-2">
            {['not_issued', 'pending', 'complete', 'active', 'expired', 'not_eligible'].map(status => (
              <div key={status} className="flex items-center gap-3">
                <span className="text-sm text-muted-foreground w-28 shrink-0">{status.replaceAll('_', ' ')}</span>
                <input aria-label={`Label for ${status.replaceAll('_', ' ')}`}
                  type="text"
                  defaultValue={certLabels[status] || ''}
                  placeholder={status.replaceAll('_', ' ')}
                  onBlur={e => setCertLabels(prev => ({ ...prev, [status]: e.target.value }))}
                  className="flex-1 px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
            ))}
          </div>
          <button
            onClick={async () => {
              setSavingCertLabels(true)
              try {
                await api.put('/settings/bulk', [{ key: 'cert_status_labels', value: JSON.stringify(certLabels) }])
                toast.success('Certification labels saved')
              } catch (err) { toast.error(err.message) }
              finally { setSavingCertLabels(false) }
            }}
            disabled={savingCertLabels}
            className="mt-4 flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {savingCertLabels ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Save Labels
          </button>
        </div>
    )
  }

  const renderWeatherThresholds = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Weather Thresholds</h3>
          <p className="text-sm text-muted-foreground mb-3">Customize weather advisory thresholds for GO / CAUTION / NO-GO.</p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              { key: 'wind_sustained_go', label: 'Wind Sustained GO (mph)', default: 15 },
              { key: 'wind_sustained_caution', label: 'Wind Sustained CAUTION (mph)', default: 25 },
              { key: 'wind_gusts_go', label: 'Wind Gusts GO (mph)', default: 20 },
              { key: 'wind_gusts_caution', label: 'Wind Gusts CAUTION (mph)', default: 30 },
              { key: 'visibility_go', label: 'Visibility GO (miles)', default: 3 },
              { key: 'visibility_caution', label: 'Visibility CAUTION (miles)', default: 1 },
              { key: 'ceiling_go', label: 'Ceiling GO (ft AGL)', default: 500 },
              { key: 'ceiling_caution', label: 'Ceiling CAUTION (ft AGL)', default: 200 },
              { key: 'temp_low_go', label: 'Temp Low GO (F)', default: 32 },
              { key: 'temp_low_caution', label: 'Temp Low CAUTION (F)', default: 20 },
              { key: 'temp_high_go', label: 'Temp High GO (F)', default: 100 },
              { key: 'precip_caution', label: 'Precip CAUTION (in)', default: 0.01 },
            ].map(t => (
              <div key={t.key}>
                <label htmlFor={`weather-${t.key}`} className="block text-xs text-muted-foreground mb-1">{t.label}</label>
                <input
                  id={`weather-${t.key}`}
                  key={`weather-${t.key}-${weatherThresholds[t.key] ?? t.default}`}
                  type="number"
                  step="any"
                  defaultValue={weatherThresholds[t.key] ?? t.default}
                  onBlur={e => {
                    const val = Number.parseFloat(e.target.value)
                    if (!Number.isNaN(val)) setWeatherThresholds(prev => ({ ...prev, [t.key]: val }))
                  }}
                  className="w-full px-3 py-1.5 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                />
              </div>
            ))}
          </div>
          <div className="mt-4 flex items-center gap-3">
            <button
              onClick={async () => {
                setSavingWeatherThresholds(true)
                try {
                  await api.put('/settings/bulk', [{ key: 'weather_thresholds', value: JSON.stringify(weatherThresholds) }])
                  toast.success('Weather thresholds saved')
                } catch (err) { toast.error(err.message) }
                finally { setSavingWeatherThresholds(false) }
              }}
              disabled={savingWeatherThresholds}
              className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
            >
              {savingWeatherThresholds ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
              Save Thresholds
            </button>
            <button
              onClick={async () => {
                const defaults = {
                  wind_sustained_go: 15, wind_sustained_caution: 25,
                  wind_gusts_go: 20, wind_gusts_caution: 30,
                  visibility_go: 3, visibility_caution: 1,
                  ceiling_go: 500, ceiling_caution: 200,
                  temp_low_go: 32, temp_low_caution: 20,
                  temp_high_go: 100, precip_caution: 0.01,
                }
                setWeatherThresholds(defaults)
                try {
                  await api.put('/settings/bulk', [{ key: 'weather_thresholds', value: JSON.stringify(defaults) }])
                  toast.success('Weather thresholds reset to defaults')
                } catch (err) { toast.error(err.message) }
              }}
              className="flex items-center gap-2 px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm font-medium hover:opacity-90"
            >
              Reset to Defaults
            </button>
          </div>
        </div>
    )
  }

  const renderPurposes = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Mission / Flight Purposes</h3>
          <p className="text-sm text-muted-foreground mb-3">
            These are the options offered on flights and missions. Changes apply immediately.
          </p>
          <div className="flex flex-wrap gap-2 mb-3">
            {purposeRows.map((p) => (
              <div key={p.id} className="flex items-center gap-1.5 px-3 py-1 bg-secondary border border-border rounded-full text-sm text-foreground">
                <span>{p.name}</span>
                {(p.flight_count > 0 || p.mission_count > 0) && (
                  <span className="text-xs text-muted-foreground">
                    ({p.flight_count + p.mission_count} in use)
                  </span>
                )}
                <button
                  aria-label={`Delete purpose ${p.name}`}
                  onClick={() => requestPurposeDelete(p)}
                  className="text-muted-foreground hover:text-destructive ml-1"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
            {purposeRows.length === 0 && <p className="text-sm text-muted-foreground">No purposes configured.</p>}
          </div>
          <div className="flex gap-2">
            <input aria-label="New purpose"
              type="text"
              value={newPurpose}
              onChange={e => setNewPurpose(e.target.value)}
              onKeyDown={handlePurposeKeyDown}
              placeholder="Add a purpose..."
              className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            />
            <button
              onClick={addPurpose}
              disabled={savingPurposes}
              className="px-3 py-2 bg-secondary border border-border rounded-lg text-sm text-foreground hover:bg-accent/30 disabled:opacity-50"
            >
              Add
            </button>
          </div>
        </div>
    )
  }

  const renderDroneLocations = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h2 className="text-lg font-semibold text-foreground mb-1">Drone Locations</h2>
          <p className="text-xs text-muted-foreground mb-3">Named places shown in the dashboard location dropdown (pilots are always available too).</p>
          <div className="space-y-2 mb-3">
            {dronePlaces.map((pl, i) => (
              <div key={pl.id} className="flex gap-2">
                <input
                  aria-label={`Location ${i + 1}`}
                  className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm"
                  value={pl.value}
                  onChange={(e) => setDronePlaces(dronePlaces.map(x => x.id === pl.id ? { ...x, value: e.target.value } : x))}
                />
                <button type="button" className="px-3 py-2 text-sm text-danger hover:bg-red-500/10 rounded-lg"
                  onClick={() => setDronePlaces(dronePlaces.filter(x => x.id !== pl.id))}>Remove</button>
              </div>
            ))}
          </div>
          <div className="flex gap-2">
            <button type="button" className="px-3 py-2 text-sm bg-secondary border border-border rounded-lg text-foreground"
              onClick={() => setDronePlaces([...dronePlaces, asPlace('')])}>Add place</button>
            <button type="button" className="px-3 py-2 text-sm bg-primary text-primary-foreground rounded-lg"
              onClick={async () => {
                const cleaned = dronePlaces.map(p => p.value.trim()).filter(Boolean)
                try {
                  await api.put('/settings/bulk', [{ key: 'drone_location_places', value: JSON.stringify(cleaned) }])
                  setDronePlaces(cleaned.map(asPlace))
                  toast.success('Locations saved')
                } catch (err) { toast.error(err.message) }
              }}>Save locations</button>
          </div>
        </div>
    )
  }

  const renderDefaultLocation = () => {
    const lookupOff = settings.outside_address_lookup === 'false'
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1 flex items-center gap-2">
            <MapPin className="w-5 h-5" /> Default Location
          </h3>
          <p className="text-sm text-muted-foreground mb-3">
            Organization default used by the Weather and Airspace pages, and for day and night in flight requirements. Search an address to set it.
          </p>
          <div className="mb-3 p-3 bg-muted/30 rounded-lg text-sm">
            {settings.org_default_lat && settings.org_default_lon ? (
              <>
                <p className="text-foreground">{settings.org_location_name || 'Saved location'}</p>
                <p className="text-xs text-muted-foreground">{settings.org_default_lat}, {settings.org_default_lon}</p>
              </>
            ) : (
              <p className="text-muted-foreground">Defaults to the White House ({DEFAULT_ORG_LOCATION.lat}, {DEFAULT_ORG_LOCATION.lon}).</p>
            )}
          </div>
          {lookupOff && (
            <p id="default-location-lookup-off" className="text-sm text-foreground mb-2">
              {OFF_MESSAGES[ADDRESS_LOOKUP]} Turn it on under Outside Services to search an address.
            </p>
          )}
          <div className="flex gap-2">
            <input
              type="text"
              aria-label="Address or place"
              disabled={lookupOff}
              aria-describedby={lookupOff ? 'default-location-lookup-off' : undefined}
              value={addressQuery}
              onChange={e => setAddressQuery(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); void handleGeocodeSearch() } }}
              placeholder="Enter an address or place..."
              className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            />
            <button
              type="button"
              onClick={handleGeocodeSearch}
              disabled={geoLoading || lookupOff}
              className="flex items-center gap-2 px-4 py-2 bg-secondary border border-border rounded-lg text-sm text-foreground hover:bg-accent/30 disabled:opacity-50"
            >
              {geoLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
              Search
            </button>
          </div>
          {geoResult && (
            <div className="mt-3 p-3 bg-muted/20 border border-border rounded-lg space-y-2">
              <p className="text-sm text-foreground">{geoResult.display_name}</p>
              <p className="text-xs text-muted-foreground">{geoResult.lat}, {geoResult.lon}</p>
              <button
                type="button"
                onClick={handleSaveLocation}
                disabled={savingLocation}
                className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
              >
                {savingLocation ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                Save as Default Location
              </button>
            </div>
          )}
        </div>
    )
  }

  const renderBackupExport = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Backup & Restore</h3>
          <p className="text-sm text-muted-foreground mb-4">
            Download a complete backup of your database, settings, and uploaded files. Every backup, downloaded or scheduled, is encrypted with age to the backup public key below, so only the matching secret key opens it. Keep that secret key off this server, somewhere you can reach if the server is lost. To restore a backup made here, start the app on an empty data folder and use the Setup page with the secret key. A server backup made with scripts/backup.sh is restored with scripts/restore.sh. The user manual (Backup & Restore) and docs/upgrading.md (Restoring a backup) give the steps.
          </p>
          <div className="mb-4">
            <label htmlFor="backup-public-key" className="block text-sm font-medium text-foreground mb-1">Backup public key</label>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                id="backup-public-key"
                type="text"
                autoComplete="off"
                spellCheck="false"
                value={backupKey}
                onChange={e => { setBackupKey(e.target.value); setBackupKeyError('') }}
                placeholder="age1..."
                aria-describedby={backupKeyError ? 'backup-public-key-help backup-public-key-error' : 'backup-public-key-help'}
                aria-invalid={backupKeyError ? 'true' : undefined}
                className="flex-1 min-w-0 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
              />
              <button
                type="button"
                onClick={handleSaveBackupKey}
                disabled={savingBackupKey}
                className="flex items-center justify-center gap-2 min-h-[24px] px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
              >
                {savingBackupKey ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                Save Key
              </button>
            </div>
            <p id="backup-public-key-help" className="text-xs text-muted-foreground mt-1">
              Make a key pair on another computer with <code className="text-foreground">age-keygen</code> and paste the public key (it starts with age1) here. Scheduled backups do not run until a key is set.
            </p>
            {backupKeyError && (
              <p id="backup-public-key-error" role="alert" className="text-xs text-destructive mt-1">{backupKeyError}</p>
            )}
          </div>
          <label className="flex items-center gap-2 mb-4 cursor-pointer">
            <input type="checkbox" checked={includeTelemetry} onChange={e => setIncludeTelemetry(e.target.checked)} className="rounded border-border" />
            <span className="text-sm text-foreground">Include telemetry data</span>
            <span className="text-xs text-muted-foreground">(flight GPS/altitude/speed — can be very large)</span>
          </label>
          <button
            onClick={async () => {
              setExporting(true)
              setExportedBytes(0)
              try {
                // No timeout: a full backup with telemetry runs for minutes,
                // so the 30s default aborted any sizeable backup. The archive
                // streams while it is built, so show how much has arrived.
                // The restore path in SetupPage does the same for the same reason.
                await api.download(`/backup/export?include_telemetry=${includeTelemetry}`,
                  { timeout: 0, onProgress: setExportedBytes })
                toast.success('Backup exported successfully')
              } catch (err) { toast.error(err.message) }
              finally { setExporting(false) }
            }}
            disabled={exporting || !backupStatus?.public_key}
            aria-describedby={backupStatus?.public_key ? undefined : 'backup-export-needs-key'}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {exporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
            {exporting ? `Exporting... ${(exportedBytes / (1024 * 1024)).toFixed(1)} MB` : 'Export Backup'}
          </button>
          {backupStatus && !backupStatus.public_key && (
            <p id="backup-export-needs-key" className="text-xs text-muted-foreground mt-2">Set and save the backup public key first.</p>
          )}
        </div>
    )
  }

  const renderAutomatedBackups = () => {
    if (!isAdmin) return null
    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Automated Backups</h3>
          <p className="text-sm text-muted-foreground mb-4">
            Keeps the last N full backups (DB + uploads), encrypted to the backup public key, under /app/data/backups.
            Schedule changes (enable/time) take effect after the next app restart.
          </p>

          <label className="flex items-center gap-2 mb-4 cursor-pointer">
            <input
              type="checkbox"
              checked={backupForm.enabled}
              onChange={e => setBackupForm(f => ({ ...f, enabled: e.target.checked }))}
              className="rounded border-border"
            />
            <span className="text-sm text-foreground">Enable daily automated backups</span>
          </label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
            <div>
              <label htmlFor="backup-retention" className="block text-sm font-medium text-foreground mb-1">Retention (backups to keep)</label>
              <input
                id="backup-retention"
                type="number"
                min="1"
                value={backupForm.retention}
                onChange={e => setBackupForm(f => ({ ...f, retention: e.target.value }))}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              />
            </div>
            <div>
              <label htmlFor="backup-hour" className="block text-sm font-medium text-foreground mb-1">Run at hour (24h)</label>
              <select
                id="backup-hour"
                value={backupForm.hour}
                onChange={e => setBackupForm(f => ({ ...f, hour: Number.parseInt(e.target.value, 10) }))}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {Array.from({ length: 24 }, (_, h) => (
                  <option key={h} value={h}>{String(h).padStart(2, '0')}:00</option>
                ))}
              </select>
            </div>
          </div>

          <button
            onClick={handleSaveBackupSettings}
            disabled={savingBackup}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {savingBackup ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Save Backup Settings
          </button>

          {backupStatus && (
            <div className="mt-4 p-3 bg-muted/20 border border-border rounded-lg text-sm space-y-1">
              <p className="text-foreground">
                Stored backups: <span className="font-medium">{backupStatus.count}</span>
              </p>
              <p className="text-muted-foreground">
                Last backup: {backupStatus.last_backup_at
                  ? new Date(backupStatus.last_backup_at).toLocaleString()
                  : 'never'}
              </p>
              {backupStatus.last_backup_result && (
                <p className="text-muted-foreground">
                  Result: {backupStatus.last_backup_result.ok
                    ? `OK (${backupStatus.last_backup_result.file}, ${backupStatus.last_backup_result.bytes} bytes)`
                    : `Failed — ${backupStatus.last_backup_result.error || 'unknown error'}`}
                </p>
              )}
            </div>
          )}
        </div>
    )
  }

  const renderSaveButton = () => {
    if (!isAdmin) return null
    return (
        <div className={`sticky bottom-4 z-10 flex items-center gap-3 ${hasUnsavedChanges ? 'bg-card border border-border rounded-lg p-3 shadow-lg' : ''}`}>
          <button
            onClick={handleSave}
            disabled={saving}
            className="flex items-center gap-2 px-6 py-2.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Save Settings
          </button>
          {hasUnsavedChanges && <span className="text-xs text-warning">Unsaved changes</span>}
        </div>
    )
  }

  const renderChangePassword = () => (
    <div className="bg-card border border-border rounded-xl p-6">
      <form onSubmit={handleChangePassword}>
        <h3 className="text-lg font-semibold text-foreground mb-4 flex items-center gap-2">
          <Key className="w-5 h-5" /> Change Password
        </h3>
        <div className="space-y-3">
          <div>
            <label htmlFor="current-password" className="block text-sm font-medium text-foreground mb-1">Current Password</label>
            <input id="current-password" type="password" value={pwForm.current_password} onChange={e => setPwForm({...pwForm, current_password: e.target.value})} required
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </div>
          <div>
            <label htmlFor="new-password" className="block text-sm font-medium text-foreground mb-1">New Password</label>
            <input id="new-password" type="password" value={pwForm.new_password} onChange={e => setPwForm({...pwForm, new_password: e.target.value})} required minLength={12}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </div>
          <div>
            <label htmlFor="confirm-new-password" className="block text-sm font-medium text-foreground mb-1">Confirm New Password</label>
            <input id="confirm-new-password" type="password" value={pwForm.confirm_password} onChange={e => setPwForm({...pwForm, confirm_password: e.target.value})} required minLength={12}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          </div>
          <button type="submit" disabled={changingPw}
            className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
            {changingPw ? <Loader2 className="w-4 h-4 animate-spin" /> : <Key className="w-4 h-4" />}
            Change Password
          </button>
          {pwMsg && (
            <p className={`text-sm ${pwMsg.ok ? 'text-success' : 'text-destructive'}`}>{pwMsg.message}</p>
          )}
        </div>
      </form>
    </div>
  )

  const renderProfile = () => (
    <div className="bg-card border border-border rounded-xl p-6">
      <h3 className="text-lg font-semibold text-foreground mb-4">My Profile</h3>
      <div className="space-y-4">
        <div>
          <label htmlFor="profile-display-name" className="block text-sm font-medium text-foreground mb-1">Display Name</label>
          {!isAdmin && <p className="text-xs text-muted-foreground mb-1.5">An administrator sets display names.</p>}
          <input id="profile-display-name" type="text" value={profile.display_name} readOnly={!isAdmin}
            onChange={e => setProfile({ ...profile, display_name: e.target.value })}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring read-only:opacity-70" />
        </div>
        <div>
          <label htmlFor="profile-email" className="block text-sm font-medium text-foreground mb-1">Email</label>
          <input id="profile-email" type="email" value={profile.email}
            onChange={e => setProfile({ ...profile, email: e.target.value })}
            aria-describedby="profile-email-hint"
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
          <EmailStatus user={currentUser} />
        </div>
        {emailChanging && (
          <div>
            <label htmlFor="profile-current-password" className="block text-sm font-medium text-foreground mb-1">
              Current password
            </label>
            <input id="profile-current-password" type="password" autoComplete="current-password"
              value={profilePassword} onChange={e => setProfilePassword(e.target.value)}
              aria-describedby="profile-current-password-hint"
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            <p id="profile-current-password-hint" className="text-xs text-muted-foreground mt-1.5">
              Needed to change your email address: sign-in codes and reset links go to it.
            </p>
          </div>
        )}
        <button onClick={handleSaveProfile} disabled={savingProfile}
          className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium disabled:opacity-50">
          {savingProfile ? 'Saving...' : 'Save Profile'}
        </button>
      </div>
    </div>
  )

  const renderOrganization = () => (
      <div className="bg-card border border-border rounded-xl p-6">
        <h3 className="text-lg font-semibold text-foreground mb-4">Organization</h3>
        <div className="space-y-4">
          {field('Organization Name', 'org_name', 'text', 'Displayed on reports and exports')}

          <div>
            <label htmlFor="setting-display_timezone" className="block text-sm font-medium text-foreground mb-1">Time Zone</label>
            <p className="text-xs text-muted-foreground mb-1.5">All flight times display in this zone. Stored data stays in UTC.</p>
            <select
              id="setting-display_timezone"
              ref={el => { inputRefs.current['display_timezone'] = el }}
              key={`display_timezone-${settings.display_timezone === undefined ? 'loading' : 'loaded'}`}
              defaultValue={settings.display_timezone || 'America/Chicago'}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              disabled={!isAdmin || !settingsLoaded}
              onInput={() => setHasUnsavedChanges(true)}
            >
              {TIMEZONES.map(tz => <option key={tz} value={tz}>{tz}</option>)}
            </select>
          </div>

          <div>
            <label htmlFor="setting-idle_lock_minutes" className="block text-sm font-medium text-foreground mb-1">Idle lock</label>
            <p className="text-xs text-muted-foreground mb-1.5">
              A browser signs out after this long with no input, for every role. Applies to each browser at its next refresh or reload. Sessions still end after 12 hours.
            </p>
            <select
              id="setting-idle_lock_minutes"
              ref={el => { inputRefs.current['idle_lock_minutes'] = el }}
              key={`idle_lock_minutes-${settings.idle_lock_minutes === undefined ? 'loading' : 'loaded'}`}
              defaultValue={IDLE_LOCK_MINUTES.map(String).includes(settings.idle_lock_minutes) ? settings.idle_lock_minutes : '30'}
              className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              disabled={!isAdmin || !settingsLoaded}
              onInput={() => setHasUnsavedChanges(true)}
            >
              {IDLE_LOCK_MINUTES.map(m => <option key={m} value={String(m)}>{idleLockLabel(m)}</option>)}
            </select>
          </div>

          {/* Logo Upload */}
          <div>
            <p className="block text-sm font-medium text-foreground mb-1">Organization Logo</p>
            <p className="text-xs text-muted-foreground mb-2">Used on reports and exports</p>
            <div className="flex items-center gap-4">
              {logoUrl ? (
                <img src={logoUrl} alt="Org logo" className="w-16 h-16 object-contain rounded-lg border border-border bg-secondary p-1" />
              ) : (
                <div className="w-16 h-16 rounded-lg border border-border border-dashed bg-secondary/50 flex items-center justify-center">
                  <ImageIcon className="w-6 h-6 text-muted-foreground" />
                </div>
              )}
              {isAdmin && (
                <label className="flex items-center gap-2 px-4 py-2 bg-secondary border border-border rounded-lg text-sm cursor-pointer hover:bg-accent/30 transition-colors">
                  {uploadingLogo ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                  <span className="text-muted-foreground">{uploadingLogo ? 'Uploading...' : 'Upload Logo'}</span>
                  <input type="file" accept="image/*" className="hidden" disabled={uploadingLogo} onChange={async (e) => {
                    const file = e.target.files[0]
                    if (!file) return
                    setUploadingLogo(true)
                    try {
                      const formData = new FormData()
                      formData.append('file', file)
                      const result = await api.upload('/settings/logo', formData)
                      setLogoUrl(result.logo_url + '?t=' + Date.now())
                    } catch (err) { toast.error(err.message) }
                    finally { setUploadingLogo(false) }
                    e.target.value = ''
                  }} />
                </label>
              )}
            </div>
          </div>
        </div>
      </div>
  )

  const renderHealthWarnings = () => isAdmin && healthWarnings.length > 0 && (
      <section aria-labelledby="server-warnings-heading" className="bg-card border border-border rounded-xl p-6">
        <h3 id="server-warnings-heading" className="text-lg font-semibold text-foreground mb-2 flex items-center gap-2">
          <AlertTriangle className="w-5 h-5 text-warning" aria-hidden="true" /> Server Warnings
        </h3>
        <ul className="list-disc pl-5 text-sm text-foreground space-y-1 break-words">
          {healthWarnings.map(w => <li key={w}>{w}</li>)}
        </ul>
      </section>
  )

  const renderApiDocs = () => isAdmin && apiDocs && (
      <div className="bg-card border border-border rounded-xl p-6">
        <h3 className="text-lg font-semibold text-foreground mb-2">API Documentation</h3>
        <p className="text-sm text-muted-foreground mb-3">Browse the interactive API documentation powered by Swagger UI.</p>
        <a href="/docs" target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-2 text-primary hover:underline text-sm">
          <ExternalLink className="w-4 h-4" /> Open API Documentation (Swagger UI)
        </a>
      </div>
  )

  const renderSidebarConfig = () => {
    if (!isAdmin || sidebarItems.length === 0) return null

    const applyOrder = (items) => { items.forEach((it, i) => { it.order = i }); setSidebarItems(items) }
    const toggleVisible = (idx) => {
      const items = [...sidebarItems]
      items[idx] = { ...items[idx], visible: !items[idx].visible }
      setSidebarItems(items)
    }
    const swap = (i, j) => {
      if (j < 0 || j >= sidebarItems.length) return
      const items = [...sidebarItems]
      ;[items[i], items[j]] = [items[j], items[i]]
      applyOrder(items)
    }
    const moveTo = (from, to) => {
      const items = [...sidebarItems]
      const [moved] = items.splice(from, 1)
      items.splice(to, 0, moved)
      applyOrder(items)
    }
    // Nearest item in the same group, searching up (-1) or down (+1). Groups
    // may be non-contiguous in the flat list if a groups-off reorder ran, so we
    // scan rather than assume adjacency.
    const groupNeighbor = (idx, dir) => {
      let j = idx + dir
      while (j >= 0 && j < sidebarItems.length && sidebarItems[j].group !== sidebarItems[idx].group) j += dir
      return (j >= 0 && j < sidebarItems.length) ? j : -1
    }

    const row = (item, idx, { upDisabled, downDisabled, onUp, onDown, onDropRow }) => (
      <div
        key={item.to}
        draggable
        onDragStart={() => setDraggedIdx(idx)}
        onDragOver={(e) => e.preventDefault()}
        onDrop={() => { onDropRow(); setDraggedIdx(null) }}
        onDragEnd={() => setDraggedIdx(null)}
        className={`flex items-center gap-3 px-3 py-2 rounded-lg hover:bg-muted/30 ${draggedIdx === idx ? 'opacity-50' : ''}`}
      >
        <GripVertical className="w-4 h-4 text-muted-foreground cursor-grab shrink-0" />
        <div className="flex flex-col gap-0.5">
          <button aria-label={`Move ${item.label} up`} onClick={onUp} disabled={upDisabled} className="min-h-6 min-w-6 inline-flex items-center justify-center p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30">
            <ChevronUp className="w-3.5 h-3.5" />
          </button>
          <button aria-label={`Move ${item.label} down`} onClick={onDown} disabled={downDisabled} className="min-h-6 min-w-6 inline-flex items-center justify-center p-0.5 text-muted-foreground hover:text-foreground disabled:opacity-30">
            <ChevronDown className="w-3.5 h-3.5" />
          </button>
        </div>
        <label className="flex items-center gap-3 flex-1 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={item.visible}
            onChange={() => toggleVisible(idx)}
            className="w-4 h-4 rounded border-border text-primary focus:ring-ring"
          />
          <span className={`text-sm ${item.visible ? 'text-foreground' : 'text-muted-foreground line-through'}`}>
            {item.label}
          </span>
          <span className="text-xs text-muted-foreground ml-auto">{item.to}</span>
        </label>
      </div>
    )

    // Flat list (groups off): reorder across the whole list.
    const flatList = (
      <div className="space-y-1">
        {sidebarItems.map((item, idx) => row(item, idx, {
          upDisabled: idx === 0,
          downDisabled: idx === sidebarItems.length - 1,
          onUp: () => swap(idx, idx - 1),
          onDown: () => swap(idx, idx + 1),
          onDropRow: () => { if (draggedIdx !== null && draggedIdx !== idx) moveTo(draggedIdx, idx) },
        }))}
      </div>
    )

    // Grouped list (groups on): matches how the sidebar renders. Items reorder
    // only within their own group, since the sidebar sorts by order within each
    // group and ignores cross-group order when headers are shown.
    const groupedList = (
      <div className="space-y-3">
        {GROUP_ORDER.map(group => {
          const entries = sidebarItems.map((it, i) => ({ it, i })).filter(e => e.it.group === group)
          if (entries.length === 0) return null
          return (
            <div key={group}>
              <div className="px-1 pb-1 text-xs uppercase tracking-wider text-muted-foreground font-semibold">{group}</div>
              <div className="space-y-1">
                {entries.map((e, pos) => row(e.it, e.i, {
                  upDisabled: pos === 0,
                  downDisabled: pos === entries.length - 1,
                  onUp: () => swap(e.i, groupNeighbor(e.i, -1)),
                  onDown: () => swap(e.i, groupNeighbor(e.i, 1)),
                  onDropRow: () => {
                    if (draggedIdx !== null && draggedIdx !== e.i && sidebarItems[draggedIdx]?.group === group) moveTo(draggedIdx, e.i)
                  },
                }))}
              </div>
            </div>
          )
        })}
      </div>
    )

    return (
        <div className="bg-card border border-border rounded-xl p-6">
          <h3 className="text-lg font-semibold text-foreground mb-1">Sidebar Configuration</h3>
          <p className="text-sm text-muted-foreground mb-4">
            Toggle visibility and reorder sidebar navigation items.
            {showSidebarGroups ? ' With group headers on, items reorder within their group (matching the sidebar).' : ''}
          </p>
          <label className="flex items-center gap-3 px-3 py-2 mb-3 bg-muted/30 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={showSidebarGroups}
              onChange={() => setShowSidebarGroups(v => !v)}
              className="w-4 h-4 rounded border-border text-primary focus:ring-ring"
            />
            <span className="text-sm text-foreground flex-1">Show group headers (Overview, Flight Ops, etc.)</span>
            <span className="text-xs text-muted-foreground">{showSidebarGroups ? 'On' : 'Off'}</span>
          </label>
          {showSidebarGroups ? groupedList : flatList}
          <button
            onClick={async () => {
              setSavingSidebar(true)
              try {
                const config = sidebarItems.map((item, i) => ({ to: item.to, label: item.label, visible: item.visible, order: i }))
                await api.put('/settings/bulk', [
                  { key: 'sidebar_config', value: JSON.stringify(config) },
                  { key: 'sidebar_show_groups', value: showSidebarGroups ? 'true' : 'false' },
                ])
                toast.success('Sidebar configuration saved')
              } catch (err) {
                toast.error(err.message)
              } finally {
                setSavingSidebar(false)
              }
            }}
            disabled={savingSidebar}
            className="mt-4 flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
          >
            {savingSidebar ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            Save Sidebar Config
          </button>
        </div>
    )
  }

  const renderEditUserModal = () => {
    if (!editUser) return null
    return (
        <Modal open onClose={() => setEditUser(null)} title={`Edit User: ${editUser.username}`} className="max-w-md">
            <div className="space-y-3">
              <div>
                <label htmlFor="display-name-1" className="block text-sm font-medium text-foreground mb-1">Display Name</label>
                <input id="display-name-1" type="text" value={editUserForm.display_name} onChange={e => setEditUserForm({...editUserForm, display_name: e.target.value})}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
              </div>
              <div>
                <label htmlFor="email-1" className="block text-sm font-medium text-foreground mb-1">Email</label>
                <input id="email-1" type="email" value={editUserForm.email} onChange={e => setEditUserForm({...editUserForm, email: e.target.value})}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
                {editUser.email && !editUser.email_confirmed_at && (
                  <div className="mt-1.5">
                    <p className="text-xs text-muted-foreground">
                      Not confirmed yet. The first sign-in code entered, or a confirmation link, confirms it.
                    </p>
                    <button type="button" onClick={() => handleSendUserConfirmLink(editUser)}
                      className="mt-1 text-xs text-primary underline-offset-2 hover:underline">
                      Send a confirmation link
                    </button>
                  </div>
                )}
              </div>
              <div>
                <label htmlFor="role-1" className="block text-sm font-medium text-foreground mb-1">Role</label>
                <select id="role-1" value={editUserForm.role} onChange={e => setEditUserForm({...editUserForm, role: e.target.value})}
                  disabled={editUser.id === currentUser?.id}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm disabled:opacity-50">
                  <option value="admin">Admin</option>
                  <option value="supervisor">Supervisor</option>
                  <option value="pilot">Pilot</option>
                  <option value="viewer">Viewer</option>
                </select>
              </div>
              <div>
                <label htmlFor="link-to-pilot-1" className="block text-sm font-medium text-foreground mb-1">Link to Pilot</label>
                <select id="link-to-pilot-1" value={editUserForm.pilot_id} onChange={e => setEditUserForm({...editUserForm, pilot_id: e.target.value})}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                  <option value="">-- No pilot linked --</option>
                  {sortPilotsActiveFirst(pilots).map(p => (
                    <option key={p.id} value={p.id}>{p.full_name}{p.badge_number ? ` (Badge: ${p.badge_number})` : ''}</option>
                  ))}
                </select>
              </div>
              {editUser.id !== currentUser?.id && (
                <div className="pt-1">
                  <button type="button" onClick={() => handleEndUserSessions(editUser)}
                    className="px-3 py-1.5 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    Sign out of all devices
                  </button>
                  <p className="text-xs text-muted-foreground mt-1">Ends this user's sign-ins everywhere, for example after a lost phone.</p>
                </div>
              )}
              <div className="flex gap-2 pt-2">
                <button onClick={handleSaveEditUser} disabled={savingEditUser}
                  className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2">
                  {savingEditUser ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Save'}
                </button>
                <button onClick={() => setEditUser(null)}
                  className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm hover:opacity-90">
                  Cancel
                </button>
              </div>
            </div>
        </Modal>
    )
  }

  return (
    <div className="space-y-6">
      {/* Tab Navigation */}
      <div className="flex gap-1 border-b border-border">
        {TABS.map(tab => (
          <button
            key={tab.id}
            onClick={() => setRequestedTab(tab.id)}
            className={`px-4 py-2.5 text-sm font-medium transition-colors border-b-2 -mb-px ${
              activeTab === tab.id
                ? 'border-primary text-primary'
                : 'border-transparent text-muted-foreground hover:text-foreground hover:border-border'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Integrations Tab */}
      {activeTab === 'integrations' && isAdmin && (
        <React.Suspense fallback={<div className="flex items-center justify-center h-32"><div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>}>
          <IntegrationsContent />
        </React.Suspense>
      )}

      {/* API Tokens Tab */}
      {activeTab === 'api-tokens' && isAdmin && (
        <React.Suspense fallback={<div className="flex items-center justify-center h-32"><div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>}>
          <ApiTokensSection />
        </React.Suspense>
      )}

      {/* Users Tab */}
      {renderUsersTab()}

      {/* General Tab */}
      {activeTab === 'general' && (
      <div className="space-y-6 max-w-2xl">
      {renderHealthWarnings()}
      {renderProfile()}
      {renderChangePassword()}
      <SignedInDevicesCard key={devicesVersion} />
      {isAdmin && <EmailReadinessCard refreshKey={readinessVersion} />}
      {isAdmin && <SignInSecurityCard />}
      {isAdmin && <OutsideServicesCard onSaved={values => setSettings(prev => ({ ...prev, ...values }))} />}
      <DigestPreferencesCard />
      {renderOrganization()}
      {renderCertLabels()}
      {renderWeatherThresholds()}
      {renderPurposes()}
      {renderDroneLocations()}
      {renderDefaultLocation()}
      {renderBackupExport()}
      {renderAutomatedBackups()}
      {renderSaveButton()}
      {renderApiDocs()}
      {renderSidebarConfig()}
      {isAdmin && appVersion && <p className="text-xs text-muted-foreground">Drone Unit Manager {appVersion}</p>}

      </div>
      )}

      {renderEditUserModal()}

      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
