import { useEffect, useState } from 'react'
import { MailWarning } from 'lucide-react'
import { api } from '@/api/client'

const BREAK_GLASS = 'docker exec -it <container> python -m app.cli admin-signin <username>'

/**
 * Settings > General card, admins only: whether sign-in codes can be emailed,
 * and which active users have no address to receive one. A new `refreshKey`
 * (SettingsPage bumps it after a profile save) checks again.
 */
export default function EmailReadinessCard({ refreshKey = 0 }) {
  const [missing, setMissing] = useState(null)
  const [unconfirmed, setUnconfirmed] = useState(0)
  const [smtp, setSmtp] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    // A newer refresh supersedes this one: its late answers are ignored.
    let current = true
    api.get('/auth/users')
      .then(rows => {
        if (!current) return
        const active = (Array.isArray(rows) ? rows : []).filter(u => u.is_active)
        setMissing(active.filter(u => !u.email?.trim()))
        setUnconfirmed(active.filter(u => u.email?.trim() && !u.email_confirmed_at).length)
        setError('')
      })
      .catch(err => { if (current) setError(`Could not check user email addresses: ${err.message}`) })
    api.get('/auth/sign-in-status')
      .then(status => { if (current) setSmtp(!!status?.smtp_configured) })
      .catch(() => { if (current) setSmtp(null) })
    return () => { current = false }
  }, [refreshKey])

  if (missing === null && !error) return null

  return (
    <section aria-labelledby="email-readiness-heading" className="bg-card border border-border rounded-xl p-6">
      <h3 id="email-readiness-heading" className="text-lg font-semibold text-foreground mb-1 flex items-center gap-2">
        <MailWarning className="w-5 h-5" aria-hidden="true" /> Email Readiness
      </h3>
      <p className="text-sm text-muted-foreground mb-3">
        Sign-in codes and password reset links are sent by email. Every active user needs an address, and the mail
        server under Email Settings must work.
      </p>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {smtp === false && (
        <div className="text-sm text-foreground mb-3">
          <p className="font-medium text-destructive">No mail server is set up, so no sign-in code can be sent.</p>
          <p className="mt-1">
            If no administrator can sign in, make a one-time sign-in link on the server and open it:
          </p>
          <code className="block mt-1 px-2 py-1 bg-secondary rounded text-xs break-all">{BREAK_GLASS}</code>
        </div>
      )}
      {smtp === true && <p className="text-sm text-foreground mb-2">A mail server is set up.</p>}
      {missing?.length === 0 && (
        <p className="text-sm text-foreground">Every active user has an email address.</p>
      )}
      {missing?.length > 0 && (
        <>
          <p className="text-sm text-foreground mb-2">
            {missing.length === 1 ? '1 active user has' : `${missing.length} active users have`} no email address
            and cannot sign in. Add one on the <strong>Users</strong> tab.
          </p>
          <ul className="list-disc pl-5 text-sm text-foreground space-y-0.5">
            {missing.map(u => <li key={u.id}>{u.display_name} ({u.username})</li>)}
          </ul>
        </>
      )}
      {unconfirmed > 0 && (
        <p className="text-sm text-muted-foreground mt-2">
          {unconfirmed === 1 ? '1 address is' : `${unconfirmed} addresses are`} not confirmed yet. Each is confirmed
          by the first sign-in code entered, or a confirmation link (Edit user on the <strong>Users</strong> tab sends
          one). Digests and reminders go only to confirmed addresses.
        </p>
      )}
    </section>
  )
}
