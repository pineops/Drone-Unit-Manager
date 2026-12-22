import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '@/contexts/AuthContext'
import { AuthCard, AuthError, BUTTON_CLASS, LINK_CLASS, useAuthSubmit, useLinkToken } from '@/components/auth/AuthCard'

/** Sign in with a one-time link an administrator made on the server's command
 *  line, for when email is not working. A button, not on load, so opening the
 *  link in a preview does not use it up. */
export default function SignInLinkPage() {
  const token = useLinkToken()
  const { signInWithLink } = useAuth()
  const navigate = useNavigate()
  const { error, loading, submit } = useAuthSubmit(async () => {
    await signInWithLink(token)
    navigate('/')
  })

  return (
    <AuthCard title="Sign in with a one-time link">
      <AuthError id="link-error" message={token ? error : 'This link is not complete. Copy the whole link from the server.'} />
      {token && (
        <>
          <p className="text-sm text-muted-foreground mb-4">
            This link was made on the server for an administrator. It works once, within 15 minutes, and skips
            the emailed code. Fix email in Settings once you are in.
          </p>
          <button type="button" onClick={() => submit()} disabled={loading} className={BUTTON_CLASS}>
            {loading ? 'Signing in...' : 'Sign In'}
          </button>
        </>
      )}
      <p className="mt-4 text-center">
        <Link to="/login" className={LINK_CLASS}>Back to sign in</Link>
      </p>
    </AuthCard>
  )
}
