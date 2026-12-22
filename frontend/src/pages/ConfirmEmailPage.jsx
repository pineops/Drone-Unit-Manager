import { Link } from 'react-router-dom'
import { api } from '@/api/client'
import {
  AuthCard, AuthError, AuthStatus, BUTTON_CLASS, LINK_CLASS, LINK_INCOMPLETE, useAuthSubmit, useLinkToken,
} from '@/components/auth/AuthCard'

/** The server's answer, and whether opening the link signed other devices out. */
function confirmedText({ message, sessions_ended: ended }) {
  if (!ended) return message
  return `${message} ${ended === 1 ? 'One other device was' : `${ended} other devices were`} signed out.`
}

/** Confirm an email address from its link. A button, not on load, so a mail
 *  scanner that opens links cannot confirm an address by itself. */
export default function ConfirmEmailPage() {
  const token = useLinkToken()
  const { error, loading, done, submit, statusRef } = useAuthSubmit(
    async () => confirmedText(await api.post('/auth/email-change/confirm', { token })))

  return (
    <AuthCard title="Confirm your email address">
      <AuthStatus ref={statusRef}>{done}</AuthStatus>
      <AuthError id="confirm-error" message={token ? error : LINK_INCOMPLETE} />
      {!done && token && (
        <button type="button" onClick={() => submit()} disabled={loading} className={BUTTON_CLASS}>
          {loading ? 'Confirming...' : 'Confirm This Address'}
        </button>
      )}
      <p className="mt-4 text-center">
        <Link to="/" className={LINK_CLASS}>Go to the app</Link>
      </p>
    </AuthCard>
  )
}
