import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import { AuthCard, AuthError, AuthStatus, BUTTON_CLASS, INPUT_CLASS, useLinkToken } from '@/components/auth/AuthCard'

/** Choose a new password from an emailed reset link. */
export default function ResetPasswordPage() {
  const token = useLinkToken()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [done, setDone] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (password !== confirm) {
      setError('The two passwords do not match.')
      return
    }
    setError('')
    setLoading(true)
    try {
      const result = await api.post('/auth/reset-password', { token, new_password: password })
      setDone(result.message)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const describedBy = ['new-password-hint', error ? 'reset-error' : null].filter(Boolean).join(' ')

  return (
    <AuthCard title="Choose a new password">
      {done && <AuthStatus>{done}</AuthStatus>}
      <AuthError id="reset-error" message={token ? error : 'This link is not complete. Open the link from the email again.'} />
      {!done && token && (
        <form onSubmit={handleSubmit}>
          <div className="mb-4">
            <label htmlFor="new-password" className="block text-sm font-medium text-foreground mb-1.5">New password</label>
            <input id="new-password" type="password" autoComplete="new-password" value={password}
              onChange={(e) => setPassword(e.target.value)} aria-describedby={describedBy}
              className={INPUT_CLASS} required />
            <p id="new-password-hint" className="text-xs text-muted-foreground mt-2">
              At least 12 characters, with an uppercase letter and a number.
            </p>
          </div>
          <div className="mb-6">
            <label htmlFor="confirm-password" className="block text-sm font-medium text-foreground mb-1.5">
              New password again
            </label>
            <input id="confirm-password" type="password" autoComplete="new-password" value={confirm}
              onChange={(e) => setConfirm(e.target.value)} className={INPUT_CLASS} required />
          </div>
          <button type="submit" disabled={loading} className={BUTTON_CLASS}>
            {loading ? 'Saving...' : 'Set Password'}
          </button>
        </form>
      )}
      <p className="mt-4 text-center">
        <Link to="/login" className="text-sm text-primary underline-offset-2 hover:underline">
          {done ? 'Sign in' : 'Back to sign in'}
        </Link>
      </p>
    </AuthCard>
  )
}
