import { useCallback, useEffect, useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import { api } from '@/api/client'
import { formatDateTime } from '@/lib/utils'

const INPUT_CLASS = 'w-28 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring'
const BUTTON_CLASS = 'px-3 py-1.5 rounded-lg text-sm font-medium bg-primary text-primary-foreground disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring'
const SMALL_BUTTON_CLASS = 'px-2 py-1 rounded text-xs font-medium bg-secondary text-foreground hover:opacity-90 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring'
const KEYS = ['sign_in_code_pilot', 'sign_in_code_viewer', 'trusted_device_days', 'dormant_lock_days']
const DEFAULTS = { sign_in_code_pilot: 'true', sign_in_code_viewer: 'true', trusted_device_days: '30', dormant_lock_days: '90' }

/** Who needs the emailed code, how long a device stays trusted, and when an
 *  unused account locks. Admins and supervisors always need the code. */
function SignInRules() {
  const [values, setValues] = useState(null)
  const [message, setMessage] = useState({ ok: true, text: '' })
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    api.get('/settings').then(rows => {
      const map = { ...DEFAULTS }
      for (const row of rows) if (KEYS.includes(row.key) && row.value !== '') map[row.key] = row.value
      setValues(map)
    }).catch(err => setMessage({ ok: false, text: `Could not load the sign-in settings: ${err.message}` }))
  }, [])

  if (!values) return message.text ? <p role="alert" className="text-sm text-destructive">{message.text}</p> : null

  const set = (key, value) => setValues(v => ({ ...v, [key]: value }))
  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setMessage({ ok: true, text: '' })
    try {
      await api.put('/settings/bulk', KEYS.map(key => ({ key, value: String(values[key]).trim() })))
      setMessage({ ok: true, text: 'Sign-in settings saved.' })
    } catch (err) {
      setMessage({ ok: false, text: err.message })
    } finally { setSaving(false) }
  }

  return (
    <form onSubmit={save} className="space-y-4">
      <fieldset>
        <legend className="text-sm font-medium text-foreground mb-1">Emailed sign-in code</legend>
        <p className="text-xs text-muted-foreground mb-2">
          Administrators and supervisors always enter a code. An account with many wrong passwords needs one whatever
          its role.
        </p>
        {['pilot', 'viewer'].map(role => (
          <div key={role} className="flex items-center gap-3 min-h-6 py-1">
            <input id={`code-${role}`} type="checkbox" className="h-5 w-5 shrink-0"
              checked={values[`sign_in_code_${role}`] !== 'false'}
              onChange={e => set(`sign_in_code_${role}`, e.target.checked ? 'true' : 'false')} />
            <label htmlFor={`code-${role}`} className="text-sm text-foreground py-0.5">
              {role === 'pilot' ? 'Pilots' : 'Viewers'} enter a code
            </label>
          </div>
        ))}
      </fieldset>
      <div>
        <label htmlFor="trusted-device-days" className="block text-sm font-medium text-foreground mb-1">
          Trust a device for (days)
        </label>
        <input id="trusted-device-days" type="number" min="0" max="365" inputMode="numeric" className={INPUT_CLASS}
          value={values.trusted_device_days} onChange={e => set('trusted_device_days', e.target.value)}
          aria-describedby="trusted-device-days-hint" />
        <p id="trusted-device-days-hint" className="text-xs text-muted-foreground mt-1">
          A trusted device skips the code. 0 turns the choice off.
        </p>
      </div>
      <div>
        <label htmlFor="dormant-lock-days" className="block text-sm font-medium text-foreground mb-1">
          Lock accounts not used for (days)
        </label>
        <input id="dormant-lock-days" type="number" min="0" max="3650" inputMode="numeric" className={INPUT_CLASS}
          value={values.dormant_lock_days} onChange={e => set('dormant_lock_days', e.target.value)}
          aria-describedby="dormant-lock-days-hint" />
        <p id="dormant-lock-days-hint" className="text-xs text-muted-foreground mt-1">
          A locked account needs a password reset. 0 turns the lock off.
        </p>
      </div>
      <button type="submit" disabled={saving} className={BUTTON_CLASS}>{saving ? 'Saving...' : 'Save Sign-in Settings'}</button>
      {message.text && (
        <p role={message.ok ? 'status' : 'alert'} className={`text-sm ${message.ok ? 'text-emerald-400' : 'text-destructive'}`}>
          {message.text}
        </p>
      )}
    </form>
  )
}

/** Addresses blocked after many failed passwords, with a way to lift one. */
function BlockedAddresses() {
  const [blocks, setBlocks] = useState(null)
  const [message, setMessage] = useState({ ok: true, text: '' })
  const load = useCallback(() => api.get('/auth/ip-blocks')
    .then(rows => setBlocks(Array.isArray(rows) ? rows : []))
    .catch(err => setMessage({ ok: false, text: `Could not load blocked addresses: ${err.message}` })), [])
  useEffect(() => { load() }, [load])

  const lift = async (block) => {
    try {
      await api.post(`/auth/ip-blocks/${block.id}/lift`)
      setMessage({ ok: true, text: `Lifted the block on ${block.address}.` })
      load()
    } catch (err) { setMessage({ ok: false, text: err.message }) }
  }

  return (
    <div>
      <h4 className="text-sm font-medium text-foreground mb-1">Blocked addresses</h4>
      <p className="text-xs text-muted-foreground mb-2">
        An address with 15 wrong passwords in 15 minutes is blocked: 15 minutes, then 1 hour, then 24 hours.
      </p>
      {blocks?.length === 0 && <p className="text-sm text-foreground">No address is blocked.</p>}
      {blocks?.length > 0 && (
        <ul className="space-y-1">
          {blocks.map(b => (
            <li key={b.id} className="flex items-center justify-between gap-2 text-sm text-foreground">
              <span>{b.address}, until {formatDateTime(b.blocked_until)}</span>
              <button type="button" className={SMALL_BUTTON_CLASS} onClick={() => lift(b)}
                aria-label={`Lift the block on ${b.address}`}>Lift</button>
            </li>
          ))}
        </ul>
      )}
      {message.text && (
        <p role={message.ok ? 'status' : 'alert'} className={`text-sm mt-1 ${message.ok ? 'text-emerald-400' : 'text-destructive'}`}>
          {message.text}
        </p>
      )}
    </div>
  )
}

/** Office addresses the block never counts or blocks. */
function TrustedAddresses() {
  const [rows, setRows] = useState(null)
  const [address, setAddress] = useState('')
  const [label, setLabel] = useState('')
  const [message, setMessage] = useState({ ok: true, text: '' })
  const load = useCallback(() => api.get('/auth/trusted-addresses')
    .then(r => setRows(Array.isArray(r) ? r : []))
    .catch(err => setMessage({ ok: false, text: `Could not load trusted addresses: ${err.message}` })), [])
  useEffect(() => { load() }, [load])

  const add = async (e) => {
    e.preventDefault()
    try {
      const row = await api.post('/auth/trusted-addresses', { address, label })
      setMessage({ ok: true, text: `${row.network} (${row.label}) is trusted.` })
      setAddress(''); setLabel('')
      load()
    } catch (err) { setMessage({ ok: false, text: err.message }) }
  }
  const remove = async (row) => {
    try {
      await api.delete(`/auth/trusted-addresses/${row.id}`)
      setMessage({ ok: true, text: `${row.network} is no longer trusted.` })
      load()
    } catch (err) { setMessage({ ok: false, text: err.message }) }
  }

  return (
    <div>
      <h4 className="text-sm font-medium text-foreground mb-1">Trusted addresses</h4>
      <p className="text-xs text-muted-foreground mb-2">
        For an office where many people share one public address. Private and local addresses are never blocked.
      </p>
      {rows?.length > 0 && (
        <ul className="space-y-1 mb-2">
          {rows.map(r => (
            <li key={r.id} className="flex items-center justify-between gap-2 text-sm text-foreground">
              <span>{r.label}: {r.network}</span>
              <button type="button" className={SMALL_BUTTON_CLASS} onClick={() => remove(r)}
                aria-label={`Stop trusting ${r.label}`}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add} className="flex flex-wrap items-end gap-2">
        <div>
          <label htmlFor="trusted-address" className="block text-xs text-muted-foreground mb-1">Address or range</label>
          <input id="trusted-address" value={address} onChange={e => setAddress(e.target.value)} required
            maxLength={64} placeholder="203.0.113.0/24"
            className="w-44 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
        </div>
        <div>
          <label htmlFor="trusted-label" className="block text-xs text-muted-foreground mb-1">Name</label>
          <input id="trusted-label" value={label} onChange={e => setLabel(e.target.value)} required maxLength={80}
            placeholder="Main office"
            className="w-40 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
        </div>
        <button type="submit" className={BUTTON_CLASS}>Trust Address</button>
      </form>
      {message.text && (
        <p role={message.ok ? 'status' : 'alert'} className={`text-sm mt-1 ${message.ok ? 'text-emerald-400' : 'text-destructive'}`}>
          {message.text}
        </p>
      )}
    </div>
  )
}

/** Settings > General card, admins only. */
export default function SignInSecurityCard() {
  return (
    <section aria-labelledby="sign-in-security-heading" className="bg-card border border-border rounded-xl p-6 space-y-6">
      <h3 id="sign-in-security-heading" className="text-lg font-semibold text-foreground flex items-center gap-2">
        <ShieldCheck className="w-5 h-5" aria-hidden="true" /> Sign-in Security
      </h3>
      <SignInRules />
      <BlockedAddresses />
      <TrustedAddresses />
    </section>
  )
}
