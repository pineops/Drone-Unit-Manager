/**
 * Admin management of long-lived API tokens (Settings > API Tokens).
 * Tokens are shown once at creation; afterwards only the prefix is visible.
 */
import { useState, useEffect, useCallback } from 'react'
import { api } from '@/api/client'
import { useToast } from '@/contexts/ToastContext'
import { Modal } from '@/components/ui/Modal'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useConfirm } from '@/hooks/useConfirm'
import { Plus, Copy, KeyRound, Loader2 } from 'lucide-react'

const VALUE_LABELS = { yes: 'Yes', no: 'No', none: 'None', own: 'Own records', all: 'All records', view: 'View', manage: 'Manage' }

const AREA_LABELS = { users: 'Users', sign_in: 'Sign-in security', settings: 'Settings', backup: 'Backups' }

const lowest = (k) => k.options[0]
const isHeld = (value) => ['yes', 'own', 'all'].includes(value)

/** The features a key holds anything in, for the list. */
function heldFeatures(token, features) {
  const held = new Set(Object.keys(token.permissions || {}))
  if (!features) return [...held].join(', ')
  return features.filter(f => f.keys.some(k => held.has(k.key))).map(f => f.feature).join(', ')
}

const fmt = (s) => (s ? new Date(s).toLocaleString() : 'Never')

/** 'revoked', 'expired' or 'active'. The API sends naive UTC timestamps, so a
 *  bare value is read as UTC before comparing with now. */
function tokenState(t) {
  if (t.revoked_at) return 'revoked'
  if (t.expires_at) {
    const iso = /(?:[zZ]|[+-]\d\d:?\d\d)$/.test(t.expires_at) ? t.expires_at : `${t.expires_at}Z`
    if (new Date(iso) <= new Date()) return 'expired'
  }
  return 'active'
}

// Own component so typing re-renders only the modal, not the whole section
// (a section re-render would recreate Modal props and steal focus).
function CreateTokenModal({ options, onCreated, onClose }) {
  const toast = useToast()
  const [form, setForm] = useState({ name: '', expiresInDays: '' })
  const [values, setValues] = useState({})
  const [sensitive, setSensitive] = useState({})
  const [saving, setSaving] = useState(false)
  const [newToken, setNewToken] = useState(null)

  const keyByName = Object.fromEntries(options.features.flatMap(f => f.keys).map(k => [k.key, k]))
  const valueOf = (k) => values[k.key] ?? lowest(k)
  // Choices up to the admin's own value: a key never holds more than its owner.
  const choicesFor = (k) => k.options.slice(0, k.options.indexOf(k.max) + 1)

  const setValue = (k, value) => {
    setValues(prev => {
      const next = { ...prev, [k.key]: value }
      // A change permission needs its view key; turning a view key off turns off what needs it.
      if (isHeld(value) && k.requires && !isHeld(next[k.requires])) next[k.requires] = 'yes'
      if (!isHeld(value)) {
        for (const other of Object.values(keyByName)) {
          if (other.requires === k.key) next[other.key] = lowest(other)
        }
      }
      return next
    })
  }

  const readEverything = () => {
    // Every view key, but not the audit log, which is asked for on its own.
    setValues(Object.fromEntries(Object.values(keyByName)
      .filter(k => k.read && k.key !== 'audit.view')
      .map(k => [k.key, k.max])))
  }

  const heldCount = Object.values(values).filter(isHeld).length
    + Object.values(sensitive).filter(v => v !== 'none').length

  const handleCreate = async (e) => {
    e.preventDefault()
    if (heldCount === 0) {
      toast.error('Give the key at least one permission')
      return
    }
    setSaving(true)
    try {
      const res = await api.post('/api-tokens', {
        name: form.name,
        permissions: Object.fromEntries(Object.entries(values).filter(([, v]) => isHeld(v))),
        sensitive: Object.fromEntries(Object.entries(sensitive).filter(([, v]) => v !== 'none')),
        expires_in_days: form.expiresInDays ? Number(form.expiresInDays) : null,
      })
      setNewToken(res.token)
      onCreated()
    } catch (err) {
      toast.error(err.message)
    } finally {
      setSaving(false)
    }
  }

  const copyToken = async () => {
    try {
      await navigator.clipboard.writeText(newToken)
      toast.success('Token copied to clipboard')
    } catch {
      toast.error('Copy failed; select and copy it manually')
    }
  }

  return (
    <Modal open onClose={onClose} title={newToken ? 'Token Created' : 'Create API Token'} className="max-w-2xl">
      {newToken ? (
        <div className="space-y-3">
          <div className="bg-warning-bg text-warning rounded-lg p-3 text-sm">
            Copy this token now. It is shown only once and cannot be recovered later.
          </div>
          <div className="flex gap-2">
            <input aria-label="New API key" readOnly value={newToken} onFocus={e => e.target.select()}
              className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground font-mono text-xs" />
            <button onClick={copyToken} className="px-3 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90" aria-label="Copy token">
              <Copy className="w-4 h-4" />
            </button>
          </div>
          <button onClick={onClose} className="w-full py-2 bg-secondary text-secondary-foreground rounded-lg text-sm">Done</button>
        </div>
      ) : (
        <form onSubmit={handleCreate} className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="token-name" className="block text-sm font-medium text-foreground mb-1">Name</label>
              <input id="token-name" type="text" required value={form.name}
                onChange={e => { const v = e.target.value; setForm(f => ({ ...f, name: v })) }}
                placeholder="e.g. Home Assistant"
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm focus:outline-none focus:ring-2 focus:ring-ring" />
            </div>
            <div>
              <label htmlFor="token-expiry" className="block text-sm font-medium text-foreground mb-1">Expires</label>
              <select id="token-expiry" value={form.expiresInDays}
                onChange={e => { const v = e.target.value; setForm(f => ({ ...f, expiresInDays: v })) }}
                className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm">
                <option value="">Never</option>
                <option value="30">In 30 days</option>
                <option value="90">In 90 days</option>
                <option value="365">In 1 year</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-medium text-foreground">Permissions</h3>
            <div className="flex gap-2">
              <button type="button" onClick={readEverything}
                className="min-h-6 px-2 py-0.5 text-xs bg-secondary hover:bg-accent border border-border rounded-full text-foreground">Read everything</button>
              <button type="button" onClick={() => { setValues({}); setSensitive({}) }}
                className="min-h-6 px-2 py-0.5 text-xs bg-secondary hover:bg-accent border border-border rounded-full text-foreground">Clear</button>
            </div>
          </div>

          <div className="max-h-[50vh] overflow-y-auto space-y-3 pr-1">
            {options.features.map(f => (
              <fieldset key={f.feature} className="border border-border rounded-lg px-3 py-2">
                <legend className="px-1 text-sm font-medium text-foreground">{f.feature}</legend>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {f.keys.map(k => (
                    <div key={k.key} className="flex items-center justify-between gap-2">
                      <label htmlFor={`perm-${k.key}`} className="text-sm text-muted-foreground">{k.action}</label>
                      <select id={`perm-${k.key}`} value={valueOf(k)} onChange={e => setValue(k, e.target.value)}
                        className="px-2 py-1 bg-secondary border border-border rounded text-sm text-foreground">
                        {choicesFor(k).map(o => <option key={o} value={o}>{VALUE_LABELS[o] || o}</option>)}
                      </select>
                    </div>
                  ))}
                </div>
              </fieldset>
            ))}

            <fieldset className="border border-danger/40 rounded-lg px-3 py-2">
              <legend className="px-1 text-sm font-medium text-danger">Sensitive areas</legend>
              <p className="text-xs text-muted-foreground mb-2">
                Off unless you choose them. Anyone holding this key could do these things as you, so give a key
                only what its integration needs.
              </p>
              <div className="space-y-2">
                {options.sensitive.map(a => (
                  <div key={a.area} className="flex items-start justify-between gap-3">
                    <div>
                      <label htmlFor={`area-${a.area}`} className="text-sm text-foreground">{AREA_LABELS[a.area] || a.area}</label>
                      <p id={`area-${a.area}-hint`} className="text-xs text-muted-foreground">{a.description}</p>
                    </div>
                    <select id={`area-${a.area}`} aria-describedby={`area-${a.area}-hint`}
                      value={sensitive[a.area] ?? 'none'}
                      onChange={e => { const v = e.target.value; setSensitive(prev => ({ ...prev, [a.area]: v })) }}
                      className="px-2 py-1 bg-secondary border border-border rounded text-sm text-foreground">
                      {a.levels.map(l => <option key={l} value={l}>{l === 'none' ? 'Off' : VALUE_LABELS[l]}</option>)}
                    </select>
                  </div>
                ))}
              </div>
            </fieldset>
          </div>

          <div className="flex gap-2 pt-2">
            <button type="submit" disabled={saving}
              className="flex-1 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50 flex items-center justify-center gap-2">
              {saving && <Loader2 className="w-4 h-4 animate-spin" />}{!saving && 'Create Token'}
            </button>
            <button type="button" onClick={onClose} className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm">Cancel</button>
          </div>
        </form>
      )}
    </Modal>
  )
}

export default function ApiTokensSection() {
  const toast = useToast()
  const [confirmProps, requestConfirm] = useConfirm()
  const [tokens, setTokens] = useState([])
  const [loading, setLoading] = useState(true)
  const [createOpen, setCreateOpen] = useState(false)
  const [options, setOptions] = useState(null)

  const load = useCallback(() => {
    api.get('/api-tokens')
      .then(t => setTokens(Array.isArray(t) ? t : []))
      .catch(err => toast.error(err.message))
      .finally(() => setLoading(false))
  }, [toast])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    api.get('/api-tokens/options').then(setOptions).catch(err => toast.error(err.message))
  }, [toast])

  const handleRevoke = (t) => {
    requestConfirm({
      title: 'Revoke API Token',
      message: `Revoke "${t.name}"? Anything using it will immediately lose access. This cannot be undone.`,
      onConfirm: async () => {
        try { await api.delete(`/api-tokens/${t.id}`); load() } catch (err) { toast.error(err.message) }
      }
    })
  }

  if (loading) return <div className="flex items-center justify-center h-32"><div className="w-6 h-6 border-2 border-primary border-t-transparent rounded-full animate-spin" /></div>

  return (
    <div className="bg-card border border-border rounded-xl p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <KeyRound className="w-5 h-5 text-primary" />
          <h2 className="font-semibold text-foreground">API Tokens</h2>
        </div>
        <button onClick={() => setCreateOpen(true)} disabled={!options} className="flex items-center gap-2 px-3 py-1.5 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50">
          <Plus className="w-4 h-4" /> Create Token
        </button>
      </div>
      <p className="text-sm text-muted-foreground">
        Long-lived tokens for external integrations such as Home Assistant. Tokens last until revoked unless you set an expiry (30 days, 90 days or 1 year).
        Each token has its own permissions, chosen from the same list as the roles, and never more than yours.
        Users, sign-in security, settings and backups are off unless you choose them, and no token can manage tokens.
      </p>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              <th className="text-left px-3 py-2 font-medium text-muted-foreground">Name</th>
              <th className="text-left px-3 py-2 font-medium text-muted-foreground">Token</th>
              <th className="text-left px-3 py-2 font-medium text-muted-foreground">Permissions</th>
              <th className="text-left px-3 py-2 font-medium text-muted-foreground hidden md:table-cell">Sensitive areas</th>
              <th className="text-left px-3 py-2 font-medium text-muted-foreground hidden md:table-cell">Last Used</th>
              <th className="text-left px-3 py-2 font-medium text-muted-foreground">Status</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {tokens.map(t => (
              <tr key={t.id} className="border-b border-border/50">
                <td className="px-3 py-2 text-foreground font-medium">{t.name}</td>
                <td className="px-3 py-2 text-muted-foreground font-mono text-xs">{t.token_prefix}...</td>
                <td className="px-3 py-2 text-foreground">{heldFeatures(t, options?.features) || 'None'}</td>
                <td className="px-3 py-2 text-muted-foreground hidden md:table-cell">
                  {Object.entries(t.sensitive || {}).map(([a, v]) => `${AREA_LABELS[a] || a} (${VALUE_LABELS[v] || v})`).join(', ') || 'None'}
                </td>
                <td className="px-3 py-2 text-muted-foreground hidden md:table-cell">{fmt(t.last_used_at)}</td>
                <td className="px-3 py-2">
                  {tokenState(t) === 'active'
                    ? <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-medium bg-success-bg text-success">active</span>
                    : <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-medium bg-danger-bg text-danger">{tokenState(t)}</span>}
                  {t.expires_at && !t.revoked_at && (
                    <div className="text-xs text-muted-foreground mt-0.5">until {fmt(t.expires_at)}</div>
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  {!t.revoked_at && (
                    <button onClick={() => handleRevoke(t)} className="text-sm text-muted-foreground hover:text-destructive">Revoke</button>
                  )}
                </td>
              </tr>
            ))}
            {tokens.length === 0 && (
              <tr><td colSpan={7} className="px-3 py-8 text-center text-muted-foreground">No API tokens yet</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {createOpen && options && (
        <CreateTokenModal options={options} onCreated={load} onClose={() => setCreateOpen(false)} />
      )}
      <ConfirmDialog {...confirmProps} />
    </div>
  )
}
