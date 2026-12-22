import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import { AuthCard, AuthError, AuthStatus, BUTTON_CLASS, INPUT_CLASS } from '@/components/auth/AuthCard'

/** Ask for a reset link by username or email address. The answer is the same
 *  whether or not an account matched. */
export default function ForgotPasswordPage() {
  const [identifier, setIdentifier] = useState('')
  const [answer, setAnswer] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const result = await api.post('/auth/forgot-password', { identifier })
      setAnswer(result.message)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthCard title="Reset your password">
      {answer && <AuthStatus>{answer}</AuthStatus>}
      <AuthError id="forgot-error" message={error} />
      {!answer && (
        <form onSubmit={handleSubmit}>
          <p className="text-sm text-muted-foreground mb-4">
            Enter your username or the email address on your account. If it matches, a reset link goes to that
            address. The link works once, within 1 hour.
          </p>
          <div className="mb-6">
            <label htmlFor="identifier" className="block text-sm font-medium text-foreground mb-1.5">
              Username or email address
            </label>
            <input id="identifier" type="text" autoComplete="username" value={identifier}
              onChange={(e) => setIdentifier(e.target.value)} maxLength={320}
              aria-describedby={error ? 'forgot-error' : undefined}
              className={INPUT_CLASS} required />
          </div>
          <button type="submit" disabled={loading} className={BUTTON_CLASS}>
            {loading ? 'Sending...' : 'Send Reset Link'}
          </button>
        </form>
      )}
      <p className="mt-4 text-sm text-muted-foreground">
        No email address on your account? Ask an administrator to reset your password.
      </p>
      <p className="mt-4 text-center">
        <Link to="/login" className="text-sm text-primary underline-offset-2 hover:underline">Back to sign in</Link>
      </p>
    </AuthCard>
  )
}
