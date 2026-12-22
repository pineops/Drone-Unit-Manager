import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import { AuthCard, AuthError, AuthStatus, BUTTON_CLASS, useLinkToken } from '@/components/auth/AuthCard'

/** Confirm an email address from its link. A button, not on load, so a mail
 *  scanner that opens links cannot confirm an address by itself. */
export default function ConfirmEmailPage() {
  const token = useLinkToken()
  const [done, setDone] = useState('')
  const [error, setError] = useState(token ? '' : 'This link is not complete. Open the link from the email again.')
  const [loading, setLoading] = useState(false)

  const handleConfirm = async () => {
    setError('')
    setLoading(true)
    try {
      const result = await api.post('/auth/email-change/confirm', { token })
      setDone(result.message)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthCard title="Confirm your email address">
      {done && <AuthStatus>{done} Other devices signed in to this account were signed out.</AuthStatus>}
      <AuthError id="confirm-error" message={error} />
      {!done && token && (
        <button type="button" onClick={handleConfirm} disabled={loading} className={BUTTON_CLASS}>
          {loading ? 'Confirming...' : 'Confirm This Address'}
        </button>
      )}
      <p className="mt-4 text-center">
        <Link to="/" className="text-sm text-primary underline-offset-2 hover:underline">Go to the app</Link>
      </p>
    </AuthCard>
  )
}
