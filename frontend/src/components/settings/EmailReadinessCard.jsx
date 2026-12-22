import { useEffect, useState } from 'react'
import { MailWarning } from 'lucide-react'
import { api } from '@/api/client'

/**
 * Settings > General card, admins only: active users with no email address.
 * Sign-in codes will be sent by email, so these accounts need one first.
 */
export default function EmailReadinessCard() {
  const [missing, setMissing] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.get('/auth/users')
      .then(rows => setMissing((Array.isArray(rows) ? rows : []).filter(u => u.is_active && !u.email?.trim())))
      .catch(err => setError(`Could not check user email addresses: ${err.message}`))
  }, [])

  if (missing === null && !error) return null

  return (
    <section aria-labelledby="email-readiness-heading" className="bg-card border border-border rounded-xl p-6">
      <h3 id="email-readiness-heading" className="text-lg font-semibold text-foreground mb-1 flex items-center gap-2">
        <MailWarning className="w-5 h-5" aria-hidden="true" /> Email Readiness
      </h3>
      <p className="text-sm text-muted-foreground mb-3">
        A coming update sends sign-in codes by email. Every active user needs an email address before then.
      </p>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {missing?.length === 0 && (
        <p className="text-sm text-foreground">Every active user has an email address.</p>
      )}
      {missing?.length > 0 && (
        <>
          <p className="text-sm text-foreground mb-2">
            {missing.length === 1 ? '1 active user has' : `${missing.length} active users have`} no email address.
            Add one on the <strong>Users</strong> tab.
          </p>
          <ul className="list-disc pl-5 text-sm text-foreground space-y-0.5">
            {missing.map(u => <li key={u.id}>{u.display_name} ({u.username})</li>)}
          </ul>
        </>
      )}
    </section>
  )
}
