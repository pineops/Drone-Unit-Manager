/**
 * Authentication context providing user state, login/logout, and permission checks.
 * The session is an HttpOnly cookie the server keeps; localStorage holds only a
 * signed-in marker, and the user is restored on mount from /auth/me.
 */
import { createContext, useContext, useState, useEffect, useMemo, useCallback } from 'react'
import { api, resetSessionExpired, SIGNED_IN_KEY } from '@/api/client'
import { IDLE_LOCK_MINUTES } from '@/lib/idleLock'

const AuthContext = createContext(null)

// The server ends a session after the same idle limit without a request, and
// after 12 hours whatever limit is chosen; the lock covers a screen left
// unattended and ends the session on the server too.
const DEFAULT_IDLE_MINUTES = 30
/** The limit used when none has been read, or the read failed. */
export const IDLE_LIMIT_MS = DEFAULT_IDLE_MINUTES * 60 * 1000
// Last limit read from the server, kept so a reopened page applies it before
// any request. Shared across tabs like the activity stamp.
const IDLE_MINUTES_KEY = 'idleLockMinutes'
const IDLE_CHECK_MS = 60 * 1000
// Activity is stamped at most this often, so a moving mouse is not a stream of
// localStorage writes.
const ACTIVITY_WRITE_MS = 15 * 1000
// Shared through localStorage so activity in any open tab keeps every tab alive.
export const LAST_ACTIVITY_KEY = 'lastActivity'
/** Set when the idle lock signs someone out, so the login page can say why. */
export const IDLE_NOTICE_KEY = 'signedOutIdle'
/** Shared across tabs: the last sign-out was the idle lock, so every tab shows
 *  the notice, not only the one that locked. Cleared by a sign-in or a logout. */
export const IDLE_LOCKED_KEY = 'idleLocked'
const ACTIVITY_EVENTS = ['pointerdown', 'keydown', 'touchstart', 'wheel', 'scroll']
// Values of a permission that hold it at any level above the lowest.
const GRANTED = new Set(['yes', 'own', 'all'])
const LEVELS = new Set(['own', 'all'])
// Permissions can change while someone is signed in, so they are fetched again
// when the window regains focus, at most this often.
const USER_REFRESH_MS = 60 * 1000
// The server counts requests, not input, toward its idle limit. Input sends a
// request once the last one is this old, so the server's last use follows the
// person; the periodic check also sends one at most every KEEPALIVE_MS.
const ACTIVITY_KEEPALIVE_MS = 60 * 1000
const KEEPALIVE_MS = 5 * 60 * 1000
// Sign-in tokens were kept here before sessions moved to a cookie.
const LEGACY_TOKEN_KEY = 'token'

/** A listed number of minutes, or the default for anything else. */
function parseIdleMinutes(value) {
  const text = String(value ?? '')
  const minutes = /^\d+$/.test(text) ? Number(text) : 0
  return IDLE_LOCK_MINUTES.includes(minutes) ? minutes : DEFAULT_IDLE_MINUTES
}

function idleLimitMs() {
  return parseIdleMinutes(localStorage.getItem(IDLE_MINUTES_KEY)) * 60 * 1000
}

/** Read the limit from the server and keep it. Never throws, and any failure or
 *  unusable value means the default, so there is no state without a lock. */
function loadIdleLimit() {
  return api.get('/settings/idle_lock_minutes')
    .then(row => parseIdleMinutes(row?.value))
    .catch(() => DEFAULT_IDLE_MINUTES)
    .then(minutes => { localStorage.setItem(IDLE_MINUTES_KEY, String(minutes)) })
}

// Once another tab signs out or locks, the marker is gone and input here must
// not stamp activity, or it would revive the session for the other tabs.
function markActivity() {
  if (!localStorage.getItem(SIGNED_IN_KEY)) return
  localStorage.setItem(LAST_ACTIVITY_KEY, String(Date.now()))
}

function lastActivity() {
  return Number(localStorage.getItem(LAST_ACTIVITY_KEY))
}

function idleExpired() {
  const last = lastActivity()
  return last > 0 && Date.now() - last > idleLimitMs()
}

/** A new marker value for each sign-in. */
function newMarker() {
  return String(Date.now())
}

function clearLocalSession() {
  localStorage.removeItem(SIGNED_IN_KEY)
  localStorage.removeItem('user')
  localStorage.removeItem(LAST_ACTIVITY_KEY)
}

// Written before the marker is removed, so the other tabs read it when they
// hear the removal. Ends the session on the server as well (best effort: the
// server ends it anyway once its own idle limit passes).
function lockForInactivity() {
  sessionStorage.setItem(IDLE_NOTICE_KEY, '1')
  localStorage.setItem(IDLE_LOCKED_KEY, '1')
  clearLocalSession()
  api.post('/auth/logout').catch(() => {})
}

/** Keep the same object when nothing changed, so a focus does not reload pages
 *  whose effects depend on the permission checks. */
const replaceIfChanged = (next) => (current) => (
  JSON.stringify(current) === JSON.stringify(next) ? current : next
)

/** Fetch the signed-in user again. A failed or empty answer keeps the current
 *  user unless the session itself has ended. An answer is dropped once the
 *  signed-in marker has changed, so an older reload cannot overwrite a newer one. */
function reloadUser(isActive, setUser) {
  const token = localStorage.getItem(SIGNED_IN_KEY)
  return api.get('/auth/me')
    .then(next => {
      if (isActive() && localStorage.getItem(SIGNED_IN_KEY) === token && next?.id) setUser(replaceIfChanged(next))
    })
    .catch(err => {
      // The api client drops the marker on a 401 itself, so a missing one still counts.
      const stored = localStorage.getItem(SIGNED_IN_KEY) ?? token
      if (isActive() && stored === token && err.status === 401) {
        clearLocalSession()
        setUser(null)
      }
    })
}

/**
 * Provides authentication state and actions to the component tree.
 * On mount, restores the signed-in user from the session cookie.
 * @param {Object} props
 * @param {React.ReactNode} props.children - Child components.
 * @returns {JSX.Element}
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    localStorage.removeItem(LEGACY_TOKEN_KEY)
    const token = localStorage.getItem(SIGNED_IN_KEY)
    if (token && idleExpired()) {
      // Reopened after sitting idle past the limit: lock before any request.
      lockForInactivity()
      setLoading(false)
    } else if (token) {
      api.get('/auth/me')
        .then(me => { setUser(me); loadIdleLimit() })
        .catch(clearLocalSession)
        .finally(() => setLoading(false))
    } else {
      setLoading(false)
    }
  }, [])

  // Idle lock. Runs while someone is signed in: input stamps activity, and a
  // periodic check (plus one whenever the tab is shown again) signs out after
  // IDLE_LIMIT_MS without any. The lock ends this browser's session only; the
  // user's other devices stay signed in. While there is input, a request goes
  // to the server every KEEPALIVE_MS, so its idle limit matches this one.
  const signedIn = Boolean(user)
  useEffect(() => {
    if (!signedIn) return undefined
    markActivity()
    let active = true
    // The marker this tab signed in with. Another one means a sign-in elsewhere,
    // possibly as someone else, that this tab may have missed.
    let knownToken = localStorage.getItem(SIGNED_IN_KEY)
    let lastWrite = Date.now()
    let lastKeepalive = Date.now()
    const onActivity = () => {
      const now = Date.now()
      if (now - lastWrite > ACTIVITY_WRITE_MS) {
        lastWrite = now
        markActivity()
      }
      const token = localStorage.getItem(SIGNED_IN_KEY)
      if (token && token === knownToken && now - lastKeepalive > ACTIVITY_KEEPALIVE_MS) {
        lastKeepalive = now
        reloadUser(() => active, setUser)
      }
    }
    const check = () => {
      const token = localStorage.getItem(SIGNED_IN_KEY)
      if (!token) {
        // Signed out or locked in another tab, whose storage event may not have arrived.
        if (localStorage.getItem(IDLE_LOCKED_KEY)) sessionStorage.setItem(IDLE_NOTICE_KEY, '1')
        setUser(null)
      } else if (idleExpired()) {
        lockForInactivity()
        setUser(null)
      } else if (token !== knownToken) {
        knownToken = token
        reloadUser(() => active, setUser)
      } else if (Date.now() - lastKeepalive >= KEEPALIVE_MS && lastActivity() > lastKeepalive) {
        lastKeepalive = Date.now()
        reloadUser(() => active, setUser)
      }
    }
    ACTIVITY_EVENTS.forEach(e => globalThis.addEventListener(e, onActivity, { passive: true }))
    // Another tab signing out or locking removes the shared marker, and signing
    // in replaces it.
    const onStorage = (e) => {
      if (e.key === SIGNED_IN_KEY || e.key === null) check()
    }
    globalThis.addEventListener('storage', onStorage)
    document.addEventListener('visibilitychange', check)
    const timer = setInterval(check, IDLE_CHECK_MS)
    return () => {
      active = false
      ACTIVITY_EVENTS.forEach(e => globalThis.removeEventListener(e, onActivity))
      globalThis.removeEventListener('storage', onStorage)
      document.removeEventListener('visibilitychange', check)
      clearInterval(timer)
    }
  }, [signedIn])

  useEffect(() => {
    if (!signedIn) return undefined
    let active = true
    let lastRefresh = Date.now()
    const refresh = () => {
      const now = Date.now()
      if (now - lastRefresh < USER_REFRESH_MS || idleExpired()) return
      lastRefresh = now
      loadIdleLimit()
      reloadUser(() => active, setUser)
    }
    globalThis.addEventListener('focus', refresh)
    return () => {
      active = false
      globalThis.removeEventListener('focus', refresh)
    }
  }, [signedIn])

  /** Mark this browser signed in as `signedInUser`, once the server has set
   *  the session cookie. */
  const finishSignIn = useCallback((signedInUser) => {
    localStorage.setItem(SIGNED_IN_KEY, newMarker())
    markActivity()
    sessionStorage.removeItem(IDLE_NOTICE_KEY)
    localStorage.removeItem(IDLE_LOCKED_KEY)
    // Re-arm the once-per-session 401 logout guard so a later expiry redirects.
    resetSessionExpired()
    setUser(signedInUser)
    loadIdleLimit()
    return signedInUser
  }, [])

  /**
   * Check a username and password. The server either signs in (and sets the
   * session cookie) or emails a code and waits for verifyCode.
   * @param {string} username
   * @param {string} password
   * @returns {Promise<Object|null>} The signed-in user, or null when a code was emailed.
   */
  const login = useCallback(async (username, password) => {
    const data = await api.post('/auth/login', { username, password })
    if (data?.status === 'code_sent') return null
    return finishSignIn(data.user)
  }, [finishSignIn])

  /**
   * Finish a sign-in with the emailed code.
   * @param {string} code
   * @param {boolean} trustDevice - Skip the code on this device for the set number of days.
   * @returns {Promise<Object>} The signed-in user.
   */
  const verifyCode = useCallback(async (code, trustDevice) => {
    const data = await api.post('/auth/login/code', { code, trust_device: !!trustDevice })
    return finishSignIn(data.user)
  }, [finishSignIn])

  /** Email a new code for the sign-in waiting in this browser. */
  const resendCode = useCallback(() => api.post('/auth/login/resend'), [])

  /** Sign in with a one-time link made on the server's command line. */
  const signInWithLink = useCallback(async (token) => {
    const data = await api.post('/auth/sign-in-link', { token })
    return finishSignIn(data.user)
  }, [finishSignIn])

  /**
   * Sign out of this browser: end its session on the server and drop the
   * cookie. Other devices stay signed in. The page shows the user signed out
   * only once the server has ended the session; if the request fails, the user
   * stays signed in and the returned promise rejects, so the caller can say so
   * and the person can try again.
   * @returns {Promise<void>}
   */
  const logout = useCallback(async () => {
    await api.post('/auth/logout')
    localStorage.removeItem(IDLE_LOCKED_KEY)
    clearLocalSession()
    setUser(null)
  }, [])

  /**
   * Merge partial updates into the current user state (client-side only).
   * @param {Object} updates - Fields to merge into the user object.
   */
  const updateUser = useCallback((updates) => {
    setUser(prev => ({ ...prev, ...updates }))
  }, [])

  // The checks fail closed: no user, no map or an unknown key denies. The map
  // comes from the server on login and /auth/me.
  const permissions = user?.permissions
  const can = useCallback((key) => GRANTED.has(permissions?.[key]), [permissions])
  const level = useCallback((key) => {
    const value = permissions?.[key]
    return LEVELS.has(value) ? value : 'none'
  }, [permissions])
  const canRecord = useCallback((key, owned) => {
    const held = level(key)
    return held === 'all' || (held === 'own' && owned === true)
  }, [level])

  // Memoize the context value so consumers don't re-render on every provider
  // render. Functions are stabilized with useCallback above; the value only
  // changes when user or loading change.
  const value = useMemo(() => ({
    user,
    loading,
    login,
    verifyCode,
    resendCode,
    signInWithLink,
    logout,
    updateUser,
    isAdmin: user?.role === 'admin',
    can,
    level,
    canRecord,
  }), [user, loading, login, verifyCode, resendCode, signInWithLink, logout, updateUser, can, level, canRecord])

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  )
}

/**
 * Hook to access authentication context values.
 * Must be used within an AuthProvider.
 * @returns {{ user: Object|null, loading: boolean, login: Function, logout: Function, updateUser: Function, isAdmin: boolean, can: (key: string) => boolean, level: (key: string) => 'none'|'own'|'all', canRecord: (key: string, owned: boolean) => boolean }}
 */
export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
