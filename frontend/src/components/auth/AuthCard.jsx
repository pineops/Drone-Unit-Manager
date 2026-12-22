import { useState } from 'react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'

export const INPUT_CLASS = 'w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring'
export const BUTTON_CLASS = 'w-full py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity disabled:opacity-50'

/** The signed-out page frame the sign-in screens share: the app name, a
 *  heading for this step, and a card. */
export function AuthCard({ title, children }) {
  return (
    <div className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-primary/15 mb-4">
            <QuadcopterIcon className="w-8 h-8 text-primary" />
          </div>
          <p className="text-2xl font-bold text-foreground">Drone Unit Manager</p>
          <h1 className="text-muted-foreground mt-1">{title}</h1>
        </div>
        <div className="bg-card border border-border rounded-xl p-6 shadow-lg">{children}</div>
      </div>
    </div>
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

/** A status line, announced politely when it changes. */
export function AuthStatus({ children }) {
  return (
    <output className="block bg-secondary border border-border text-foreground text-sm rounded-lg p-3 mb-4">
      {children}
    </output>
  )
}

/** Read the one-time token from the address once, then drop it from the
 *  address bar and history, so it is not left on screen, in the history list,
 *  or sent on as a referrer. */
export function useLinkToken() {
  const [token] = useState(() => {
    const value = new URLSearchParams(window.location.search).get('token') || ''
    if (value) window.history.replaceState(window.history.state, '', window.location.pathname)
    return value
  })
  return token
}
