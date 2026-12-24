import { useEffect, useRef, useState } from 'react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'

export const INPUT_CLASS = 'w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring'
export const BUTTON_CLASS = 'w-full py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity disabled:opacity-50'
export const LINK_CLASS = 'text-sm text-primary underline-offset-2 hover:underline'
export const LABEL_CLASS = 'block text-sm font-medium text-foreground mb-1.5'
export const LINK_INCOMPLETE = 'This link is not complete. Open the link from the email again.'

/** The signed-out page frame the sign-in screens share: the app name, a
 *  heading for this step, and a card. */
export function AuthCard({ title, children }) {
  return (
    <main className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-primary/15 mb-4">
            <QuadcopterIcon className="w-8 h-8 text-primary" aria-hidden="true" />
          </div>
          <p className="text-2xl font-bold text-foreground">Drone Unit Manager</p>
          <h1 className="text-muted-foreground mt-1">{title}</h1>
        </div>
        <div className="bg-card border border-border rounded-xl p-6 shadow-lg">{children}</div>
      </div>
    </main>
  )
}

/** An error in words, announced when it appears. */
export function AuthError({ id, message }) {
  if (!message) return null
  return (
    <div id={id} role="alert"
      className="bg-destructive/10 border border-destructive/30 text-destructive text-sm rounded-lg p-3 mb-4">
      {message}
    </div>
  )
}

/** A status line, announced politely when its text changes. Always in the
 *  page, so a screen reader is already listening when the text arrives; empty
 *  until then. Focusable from script, so focus can move to it when the form it
 *  answers goes away. */
export function AuthStatus({ id, ref, children }) {
  return (
    <output id={id} ref={ref} tabIndex={-1}
      className={children ? 'block bg-secondary border border-border text-foreground text-sm rounded-lg p-3 mb-4 focus:outline-none focus:ring-2 focus:ring-ring' : undefined}>
      {children}
    </output>
  )
}

/** Run a form's request: tracks the error and the waiting state, and keeps
 *  the answer the request returns. When an answer arrives, focus moves to the
 *  status line holding it (the form it answers is gone by then). */
export function useAuthSubmit(request) {
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [done, setDone] = useState('')
  const statusRef = useRef(null)

  useEffect(() => {
    if (done) statusRef.current?.focus()
  }, [done])

  const submit = async (...args) => {
    setError('')
    setLoading(true)
    try {
      const answer = await request(...args)
      if (answer) setDone(answer)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return { error, setError, loading, done, submit, statusRef }
}

/** Read the one-time token from the address once, then drop it from the
 *  address bar and history, so it is not left on screen, in the history list,
 *  or sent on as a referrer. Links carry it after "#", which the browser never
 *  sends to the server, so it reaches no access log. */
export function useLinkToken() {
  const [token] = useState(() => {
    const value = new URLSearchParams(window.location.hash.slice(1)).get('token') || ''
    if (value) {
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
    }
    return value
  })
  return token
}
