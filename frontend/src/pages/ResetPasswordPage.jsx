import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import {
  AuthCard, AuthError, AuthStatus, BUTTON_CLASS, INPUT_CLASS, LABEL_CLASS, LINK_CLASS, LINK_INCOMPLETE,
  useAuthSubmit, useLinkToken,
} from '@/components/auth/AuthCard'

/** Choose a new password from an emailed reset link. */
export default function ResetPasswordPage() {
  const token = useLinkToken()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const { error, setError, loading, done, submit, statusRef } = useAuthSubmit(
    async () => (await api.post('/auth/reset-password', { token, new_password: password })).message)

  const handleSubmit = (e) => {
    e.preventDefault()
    if (password !== confirm) {
      setError('The two passwords do not match.')
      return
    }
    submit()
  }

  const describedBy = ['new-password-hint', error ? 'reset-error' : null].filter(Boolean).join(' ')

  return (
    <AuthCard title="Choose a new password">
      <AuthStatus ref={statusRef}>{done}</AuthStatus>
      <AuthError id="reset-error" message={token ? error : LINK_INCOMPLETE} />
      {!done && token && (
        <form onSubmit={handleSubmit}>
          <div className="mb-4">
            <label htmlFor="new-password" className={LABEL_CLASS}>New password</label>
            <input id="new-password" type="password" autoComplete="new-password" value={password}
              onChange={(e) => setPassword(e.target.value)} aria-describedby={describedBy}
              className={INPUT_CLASS} required />
            <p id="new-password-hint" className="text-xs text-muted-foreground mt-2">
              At least 12 characters, with an uppercase letter and a number.
            </p>
          </div>
          <div className="mb-6">
            <label htmlFor="confirm-password" className={LABEL_CLASS}>New password again</label>
            <input id="confirm-password" type="password" autoComplete="new-password" value={confirm}
              onChange={(e) => setConfirm(e.target.value)} className={INPUT_CLASS} required />
          </div>
          <button type="submit" disabled={loading} className={BUTTON_CLASS}>
            {loading ? 'Saving...' : 'Set Password'}
          </button>
        </form>
      )}
      <p className="mt-4 text-center">
        <Link to="/login" className={LINK_CLASS}>{done ? 'Sign in' : 'Back to sign in'}</Link>
      </p>
    </AuthCard>
  )
}
