// Ported from pineops/signal90 src/ui/shell/SignedInOn.tsx at a4c206d.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Laptop, Loader2 } from 'lucide-react'
import { api } from '@/api/client'
import { useAuth } from '@/contexts/AuthContext'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useConfirm } from '@/hooks/useConfirm'
import { formatDateTime } from '@/lib/utils'

const buttonClass = 'px-3 py-1.5 rounded-lg text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50'

/** "1 other device" or "3 other devices". */
function otherDevices(count) {
  return `${count} other ${count === 1 ? 'device' : 'devices'}`
}

/**
 * Settings > General card listing where the user is signed in, this browser
 * first, with a way to sign out of any one of them or of every other one.
 */
export default function SignedInDevicesCard() {
  const { logout } = useAuth()
  const [confirmProps, requestConfirm] = useConfirm()
  const [sessions, setSessions] = useState(null)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(null)
  const headingRef = useRef(null)

  const load = useCallback(() => api.get('/auth/sessions')
    .then(rows => { setSessions(Array.isArray(rows) ? rows : []); setError('') })
    .catch(err => setError(`Could not load signed-in devices: ${err.message}`)), [])

  useEffect(() => { load() }, [load])

  // The row (and its button) is gone once a device is signed out, so focus
  // moves to the card heading rather than to the top of the page.
  const afterChange = (message) => {
    setStatus(message)
    headingRef.current?.focus()
    return load()
  }

  const signOut = async (session) => {
    setBusy(session.id); setError(''); setStatus('')
    if (session.current) {
      // Signed out here only once the server has ended the session.
      try {
        await logout()
      } catch (err) {
        setError(`Could not sign out of this device: ${err.message}. You are still signed in; try again.`)
        setBusy(null)
      }
      return
    }
    try {
      await api.delete(`/auth/sessions/${session.id}`)
      await afterChange(`Signed out of ${session.label}.`)
    } catch (err) {
      setError(`Could not sign out of ${session.label}: ${err.message}`)
    } finally { setBusy(null) }
  }

  const signOutOthers = async () => {
    setBusy('others'); setError(''); setStatus('')
    try {
      const result = await api.post('/auth/sessions/end-others')
      await afterChange(`Signed out ${otherDevices(result?.sessions_ended ?? 0)}.`)
    } catch (err) {
      setError(`Could not sign out the other devices: ${err.message}`)
    } finally { setBusy(null) }
  }

  const others = sessions ? sessions.filter(s => !s.current).length : 0

  return (
    <section aria-labelledby="signed-in-devices-heading" className="bg-card border border-border rounded-xl p-6">
      <h3 id="signed-in-devices-heading" ref={headingRef} tabIndex={-1}
        className="text-lg font-semibold text-foreground mb-1 flex items-center gap-2 focus:outline-none">
        <Laptop className="w-5 h-5" aria-hidden="true" /> Signed-in Devices
      </h3>
      <p className="text-sm text-muted-foreground mb-4">
        Where you are signed in now. Sign out of a device you do not recognize, then change your password.
      </p>

      {sessions === null && !error && (
        <p className="text-sm text-muted-foreground flex items-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> Loading signed-in devices
        </p>
      )}

      {sessions && (
        <ul className="divide-y divide-border border border-border rounded-lg mb-4">
          {sessions.map(s => (
            <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
              <div className="min-w-0">
                <p className="text-sm font-medium text-foreground flex flex-wrap items-center gap-2">
                  <span className="break-words">{s.label}</span>
                  {s.current && (
                    <span className="px-2 py-0.5 rounded-full bg-primary/15 text-primary text-xs font-medium">This device</span>
                  )}
                </p>
                <p className="text-xs text-muted-foreground">
                  Signed in {formatDateTime(s.created_at)}. Last used {formatDateTime(s.last_seen_at)}.
                </p>
              </div>
              <button type="button" onClick={() => signOut(s)} disabled={busy !== null}
                aria-label={s.current ? 'Sign out of this device' : `Sign out of ${s.label}, signed in ${formatDateTime(s.created_at)}`}
                className={`${buttonClass} bg-secondary text-secondary-foreground hover:opacity-90`}>
                {busy === s.id ? 'Signing out...' : 'Sign out'}
              </button>
            </li>
          ))}
        </ul>
      )}

      {sessions && (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" disabled={others === 0 || busy !== null}
            aria-describedby={others === 0 ? 'no-other-devices' : undefined}
            onClick={() => requestConfirm({
              title: 'Sign out other devices',
              message: `This signs you out of ${otherDevices(others)}. This device stays signed in.`,
              confirmLabel: 'Sign out other devices',
              onConfirm: signOutOthers,
            })}
            className={`${buttonClass} bg-destructive text-destructive-foreground hover:opacity-90`}>
            {busy === 'others' ? 'Signing out...' : 'Sign out other devices'}
          </button>
          {others === 0 && (
            <span id="no-other-devices" className="text-sm text-muted-foreground">No other devices are signed in.</span>
          )}
        </div>
      )}

      <output aria-live="polite" className="block text-sm text-foreground mt-3">{status}</output>
      {error && <p role="alert" className="text-sm text-destructive mt-3">{error}</p>}

      <ConfirmDialog {...confirmProps} />
    </section>
  )
}
