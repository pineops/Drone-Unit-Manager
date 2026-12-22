import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '@/api/client'
import { useAuth, IDLE_NOTICE_KEY } from '@/contexts/AuthContext'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'

const INPUT_CLASS = 'w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground focus:outline-none focus:ring-2 focus:ring-ring'
const BUTTON_CLASS = 'w-full py-2.5 bg-primary text-primary-foreground rounded-lg font-medium hover:opacity-90 transition-opacity disabled:opacity-50'
const LINK_BUTTON_CLASS = 'text-sm text-primary underline-offset-2 hover:underline disabled:opacity-50'
const CODE_SENT = 'We emailed a 6-digit code to the address on your account. It works for 10 minutes, in this browser.'

/** Read and clear the one-shot "signed out for inactivity" flag. */
function takeIdleNotice() {
  const idle = sessionStorage.getItem(IDLE_NOTICE_KEY) === '1'
  sessionStorage.removeItem(IDLE_NOTICE_KEY)
  return idle
}

/** Sign in: the password, then the emailed code when the server asks for one. */
export default function LoginPage() {
  const [step, setStep] = useState('password')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [trustDevice, setTrustDevice] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [idleNotice] = useState(takeIdleNotice)
  const [info, setInfo] = useState(null)
  const [loading, setLoading] = useState(false)
  const { login, verifyCode, resendCode } = useAuth()
  const navigate = useNavigate()
  const codeRef = useRef(null)
  const usernameRef = useRef(null)
  const firstRender = useRef(true)

  useEffect(() => {
    api.get('/auth/sign-in-info').then(setInfo).catch(() => setInfo(null))
  }, [])

  // Move focus with the step, so a keyboard or screen reader user lands on
  // the field that is now asked for. Not on the first render: the page keeps
  // the browser's normal starting point.
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return }
    if (step === 'code') codeRef.current?.focus()
    else usernameRef.current?.focus()
  }, [step])

  const run = async (action) => {
    setError('')
    setLoading(true)
    try {
      await action()
    } catch (err) {
      setError(err.message || 'Sign-in failed. Try again.')
    } finally {
      setLoading(false)
    }
  }

  const handlePassword = (e) => {
    e.preventDefault()
    run(async () => {
      const signedIn = await login(username, password)
      if (signedIn) { navigate('/'); return }
      setPassword('')
      setCode('')
      setStatus(CODE_SENT)
      setStep('code')
    })
  }

  const handleCode = (e) => {
    e.preventDefault()
    run(async () => {
      await verifyCode(code, trustDevice)
      navigate('/')
    })
  }

  const handleResend = () => run(async () => {
    await resendCode()
    setCode('')
    setStatus('A new code is on its way. Only the newest code works.')
    codeRef.current?.focus()
  })

  const startOver = () => {
    setError('')
    setStatus('')
    setCode('')
    setStep('password')
  }

  const trustDays = info?.trusted_device_days ?? 0
  const errorId = error ? 'login-error' : undefined

  return (
    <div className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-primary/15 mb-4">
            <QuadcopterIcon className="w-8 h-8 text-primary" />
          </div>
          <h1 className="text-2xl font-bold text-foreground">Drone Unit Manager</h1>
          <p className="text-muted-foreground mt-1">
            {step === 'password' ? 'Sign in to your account' : 'Enter your sign-in code'}
          </p>
        </div>

        <div className="bg-card border border-border rounded-xl p-6 shadow-lg">
          {idleNotice && !error && step === 'password' && (
            <output className="block bg-secondary border border-border text-foreground text-sm rounded-lg p-3 mb-4">
              You were signed out after 30 minutes of inactivity.
            </output>
          )}
          {step === 'code' && (
            <output className="block bg-secondary border border-border text-foreground text-sm rounded-lg p-3 mb-4">
              {status}
            </output>
          )}
          {error && (
            <div id="login-error" role="alert"
              className="bg-destructive/10 border border-destructive/30 text-destructive text-sm rounded-lg p-3 mb-4">
              {error}
            </div>
          )}

          {step === 'password' ? (
            <form onSubmit={handlePassword}>
              <div className="mb-4">
                <label htmlFor="username" className="block text-sm font-medium text-foreground mb-1.5">Username</label>
                <input id="username" ref={usernameRef}
                  type="text"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  aria-describedby={errorId}
                  className={INPUT_CLASS}
                  placeholder="Enter username"
                  required
                />
              </div>

              <div className="mb-6">
                <label htmlFor="password" className="block text-sm font-medium text-foreground mb-1.5">Password</label>
                <input id="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-describedby={errorId}
                  className={INPUT_CLASS}
                  placeholder="••••••••"
                  required
                />
                <p className="text-xs text-muted-foreground mt-2">Username and password are case-sensitive.</p>
              </div>

              <button type="submit" disabled={loading} className={BUTTON_CLASS}>
                {loading ? 'Signing in...' : 'Sign In'}
              </button>

              <p className="mt-4 text-center">
                <Link to="/forgot-password" className="text-sm text-primary underline-offset-2 hover:underline">
                  Forgot your password?
                </Link>
              </p>
            </form>
          ) : (
            <form onSubmit={handleCode}>
              <div className="mb-4">
                <label htmlFor="code" className="block text-sm font-medium text-foreground mb-1.5">Sign-in code</label>
                <input id="code" ref={codeRef}
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={20}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  aria-describedby={['code-hint', errorId].filter(Boolean).join(' ')}
                  aria-invalid={error ? true : undefined}
                  className={`${INPUT_CLASS} tracking-widest`}
                  required
                />
                <p id="code-hint" className="text-xs text-muted-foreground mt-2">
                  The 6 digits from the email. You can paste them.
                </p>
              </div>

              {trustDays > 0 && (
                <div className="mb-6 flex items-start gap-2">
                  <input id="trust-device" type="checkbox" checked={trustDevice}
                    onChange={(e) => setTrustDevice(e.target.checked)}
                    className="mt-1 h-4 w-4" />
                  <label htmlFor="trust-device" className="text-sm text-foreground">
                    Trust this device for {trustDays} {trustDays === 1 ? 'day' : 'days'}. Leave this off on a shared
                    computer.
                  </label>
                </div>
              )}

              <button type="submit" disabled={loading} className={BUTTON_CLASS}>
                {loading ? 'Checking...' : 'Verify Code'}
              </button>

              <div className="mt-4 flex items-center justify-between">
                <button type="button" onClick={handleResend} disabled={loading} className={LINK_BUTTON_CLASS}>
                  Send a new code
                </button>
                <button type="button" onClick={startOver} disabled={loading} className={LINK_BUTTON_CLASS}>
                  Start over
                </button>
              </div>
            </form>
          )}

          {info?.dormant_notice && step === 'password' && (
            <p className="text-xs text-muted-foreground mt-4">{info.dormant_notice}</p>
          )}
        </div>
      </div>
    </div>
  )
}
