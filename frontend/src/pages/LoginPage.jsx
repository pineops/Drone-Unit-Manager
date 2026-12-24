import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '@/api/client'
import { useAuth, IDLE_NOTICE_KEY } from '@/contexts/AuthContext'
import {
  AuthCard, AuthError, AuthStatus, BUTTON_CLASS, INPUT_CLASS, LABEL_CLASS, LINK_CLASS,
} from '@/components/auth/AuthCard'

const LINK_BUTTON_CLASS = `${LINK_CLASS} disabled:opacity-50`
const CODE_SENT = 'We emailed a 6-digit code to the address on your account. It works for 10 minutes, in this browser.'
const IDLE_TEXT = 'You were signed out after 30 minutes of inactivity.'
const ERROR_ID = 'login-error'
const STATUS_ID = 'login-status'

/** Read and clear the one-shot "signed out for inactivity" flag. */
function takeIdleNotice() {
  const idle = sessionStorage.getItem(IDLE_NOTICE_KEY) === '1'
  sessionStorage.removeItem(IDLE_NOTICE_KEY)
  return idle
}

function PasswordStep({ username, setUsername, password, setPassword, error, loading, onSubmit, usernameRef }) {
  const errorId = error ? ERROR_ID : undefined
  return (
    <form onSubmit={onSubmit}>
      <div className="mb-4">
        <label htmlFor="username" className={LABEL_CLASS}>Username or email</label>
        <input id="username" ref={usernameRef} type="text" autoComplete="username" value={username}
          onChange={(e) => setUsername(e.target.value)} aria-describedby={errorId}
          className={INPUT_CLASS} placeholder="Enter username or email" required />
      </div>
      <div className="mb-6">
        <label htmlFor="password" className={LABEL_CLASS}>Password</label>
        <input id="password" type="password" autoComplete="current-password" value={password}
          onChange={(e) => setPassword(e.target.value)} aria-describedby={errorId}
          className={INPUT_CLASS} placeholder="••••••••" required />
        <p className="text-xs text-muted-foreground mt-2">Username and password are case-sensitive; an email address is not.</p>
      </div>
      <button type="submit" disabled={loading} className={BUTTON_CLASS}>
        {loading ? 'Signing in...' : 'Sign In'}
      </button>
      <p className="mt-4 text-center">
        <Link to="/forgot-password" className={LINK_CLASS}>Forgot your password?</Link>
      </p>
    </form>
  )
}

function CodeStep({ code, setCode, trustDevice, setTrustDevice, trustDays, error, loading, onSubmit, onResend,
  onStartOver, codeRef }) {
  return (
    <form onSubmit={onSubmit}>
      <div className="mb-4">
        <label htmlFor="code" className={LABEL_CLASS}>Sign-in code</label>
        <input id="code" ref={codeRef} type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={20}
          value={code} onChange={(e) => setCode(e.target.value)}
          aria-describedby={[STATUS_ID, 'code-hint', error ? ERROR_ID : null].filter(Boolean).join(' ')}
          aria-invalid={error ? true : undefined}
          className={`${INPUT_CLASS} tracking-widest`} required />
        <p id="code-hint" className="text-xs text-muted-foreground mt-2">
          The 6 digits from the email. You can paste them.
        </p>
      </div>
      {trustDays > 0 && (
        <div className="mb-6 flex items-start gap-3 min-h-6">
          <input id="trust-device" type="checkbox" checked={trustDevice}
            onChange={(e) => setTrustDevice(e.target.checked)} className="mt-0.5 h-5 w-5 shrink-0" />
          <label htmlFor="trust-device" className="text-sm text-foreground">
            Trust this device for {trustDays} {trustDays === 1 ? 'day' : 'days'}. Leave this off on a shared computer.
          </label>
        </div>
      )}
      <button type="submit" disabled={loading} className={BUTTON_CLASS}>
        {loading ? 'Checking...' : 'Verify Code'}
      </button>
      <div className="mt-4 flex items-center justify-between">
        <button type="button" onClick={onResend} disabled={loading} className={LINK_BUTTON_CLASS}>
          Send a new code
        </button>
        <button type="button" onClick={onStartOver} disabled={loading} className={LINK_BUTTON_CLASS}>
          Start over
        </button>
      </div>
    </form>
  )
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
    void run(async () => {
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
    void run(async () => {
      await verifyCode(code, trustDevice)
      navigate('/')
    })
  }

  const handleResend = () => void run(async () => {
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

  // One status line for both steps, always in the page so it is announced.
  let statusText = ''
  if (step === 'code') statusText = status
  else if (idleNotice && !error) statusText = IDLE_TEXT

  return (
    <AuthCard title={step === 'password' ? 'Sign in to your account' : 'Enter your sign-in code'}>
      <AuthStatus id={STATUS_ID}>{statusText}</AuthStatus>
      <AuthError id={ERROR_ID} message={error} />
      {step === 'password' ? (
        <PasswordStep username={username} setUsername={setUsername} password={password} setPassword={setPassword}
          error={error} loading={loading} onSubmit={handlePassword} usernameRef={usernameRef} />
      ) : (
        <CodeStep code={code} setCode={setCode} trustDevice={trustDevice} setTrustDevice={setTrustDevice}
          trustDays={info?.trusted_device_days ?? 0} error={error} loading={loading} onSubmit={handleCode}
          onResend={handleResend} onStartOver={startOver} codeRef={codeRef} />
      )}
      {info?.dormant_notice && step === 'password' && (
        <p className="text-xs text-muted-foreground mt-4">{info.dormant_notice}</p>
      )}
    </AuthCard>
  )
}
