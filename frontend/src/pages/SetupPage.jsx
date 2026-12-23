import { useState, useRef } from 'react'
import { api, SIGNED_IN_KEY } from '@/api/client'
import { Shield, ArrowRight, Upload, Loader2, Image as ImageIcon, Mail, Plug, FileUp, CheckCircle2, AlertTriangle } from 'lucide-react'
import { QuadcopterIcon } from '@/components/icons/QuadcopterIcon'
import { TIMEZONES, inSequence } from '@/lib/utils'

// Recovery-only pieces are their own components so their render guards live here
// rather than adding branches to the main SetupPage function.
function RecoveryBanner({ recovery }) {
  if (!recovery) return null
  return (
    <div className="bg-amber-500/10 border border-amber-500/40 rounded-xl p-4 mb-4 text-sm text-foreground">
      <p className="font-semibold flex items-center gap-2">
        <AlertTriangle className="w-4 h-4 text-warning" /> Restored backup detected
      </p>
      <p className="mt-1 text-muted-foreground">
        Your data is back, but this backup was made before passwords were included. Enter the{' '}
        <span className="font-medium text-foreground">username of an administrator from the restored data</span>, a
        new password, and the install token to regain access. Organization and name fields are ignored in this step.
      </p>
      <p className="mt-1 text-muted-foreground">
        Not in this backup, so set again after you sign in: reset the other users' passwords (Settings, Users), and
        re-enter API tokens, the SMTP password and the Skydio token.
      </p>
    </div>
  )
}

// Creating or reclaiming the first admin requires the install token. The token
// is only readable with host access, so reaching the setup page is not enough
// to take over an install.
function InstallTokenField({ value, onChange }) {
  return (
    <div>
      <label htmlFor="setup-install-token" className="block text-sm font-medium mb-1">Install Token</label>
      <input id="setup-install-token"
        type="text"
        autoComplete="off"
        spellCheck="false"
        value={value}
        onChange={e => onChange(e.target.value.trim())}
        placeholder="64-character token"
        className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
      />
      <p className="text-xs text-muted-foreground mt-1">
        Read <code className="text-foreground">install_token.txt</code> from the container's data directory (<code className="text-foreground">/app/data</code>). It is also printed in <code className="text-foreground">docker logs</code> when first generated.
      </p>
    </div>
  )
}

export default function SetupPage({ recovery = false }) {
  // In recovery mode the organization step is irrelevant (the restore already
  // has that data and the backend ignores it), and the username/password fields
  // the banner refers to live on step 2, so start there.
  const [step, setStep] = useState(recovery ? 2 : 1)
  const [form, setForm] = useState({
    display_name: '',
    org_name: '',
    email: '',
    username: '',
    password: '',
    password_confirm: '',
    timezone: 'America/Chicago',
  })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [showRestore, setShowRestore] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [restoreFile, setRestoreFile] = useState(null)
  const [restoreResult, setRestoreResult] = useState(null)
  // Held items the restore would remove or change; set when the server asks
  // for the typed confirmation.
  const [heldItems, setHeldItems] = useState(null)
  const [confirmHolds, setConfirmHolds] = useState('')
  const [installToken, setInstallToken] = useState('')
  const [backupSecretKey, setBackupSecretKey] = useState('')
  const fileRef = useRef(null)

  // Step 3 (optional setup) state
  const [logoFile, setLogoFile] = useState(null)
  const [logoSaved, setLogoSaved] = useState(false)
  const [savingLogo, setSavingLogo] = useState(false)
  const logoFileRef = useRef(null)

  const [skydioForm, setSkydioForm] = useState({ skydio_api_token: '', skydio_token_id: '' })
  const [skydioSaved, setSkydioSaved] = useState(false)
  const [savingSkydio, setSavingSkydio] = useState(false)

  const [smtpForm, setSmtpForm] = useState({
    smtp_enabled: 'false', smtp_host: '', smtp_port: '587',
    smtp_username: '', smtp_password: '',
    smtp_from_address: '', smtp_from_name: '', smtp_tls: 'true',
  })
  const [smtpSaved, setSmtpSaved] = useState(false)
  const [savingSmtp, setSavingSmtp] = useState(false)

  const [importFiles, setImportFiles] = useState([])
  const [importing, setImporting] = useState(false)
  const [importResult, setImportResult] = useState(null)
  const importFileRef = useRef(null)

  const handleSubmit = async () => {
    setError('')
    // Both creating the first admin and reactivating one after a restore are
    // gated on the install token (host access).
    if (!installToken) {
      setError('Install token is required. Read install_token.txt from the container data directory (/app/data), or the container logs.')
      return
    }
    if (form.password !== form.password_confirm) {
      setError('Passwords do not match')
      return
    }
    if (form.password.length < 12) {
      setError('Password must be at least 12 characters')
      return
    }
    if (!/[A-Z]/.test(form.password)) {
      setError('Password must contain at least one uppercase letter')
      return
    }
    if (!/\d/.test(form.password)) {
      setError('Password must contain at least one number')
      return
    }

    setLoading(true)
    try {
      await api.post('/auth/setup', form, { headers: { 'X-Install-Token': installToken } })
      // Setup signs the new admin in by cookie; mark this browser signed in.
      localStorage.setItem(SIGNED_IN_KEY, String(Date.now()))
      // A reclaimed install already has its logo, settings and data, so go
      // straight into the app. A fresh install moves to optional setup (logo,
      // Skydio, SMTP, initial import).
      if (recovery) globalThis.location.href = '/'
      else setStep(3)
    } catch (err) {
      setError(err.message || 'Setup failed')
    } finally {
      setLoading(false)
    }
  }

  const handleSaveLogo = async () => {
    if (!logoFile) return
    setSavingLogo(true); setError('')
    try {
      const fd = new FormData()
      fd.append('file', logoFile)
      await api.upload('/settings/logo', fd)
      setLogoSaved(true)
    } catch (err) {
      setError(err.message || 'Logo upload failed')
    } finally { setSavingLogo(false) }
  }

  const handleSaveSkydio = async () => {
    if (!skydioForm.skydio_api_token && !skydioForm.skydio_token_id) {
      setError('Enter API token and token ID')
      return
    }
    setSavingSkydio(true); setError('')
    try {
      const payload = [
        { key: 'skydio_api_token', value: skydioForm.skydio_api_token },
        { key: 'skydio_token_id', value: skydioForm.skydio_token_id },
      ]
      await api.put('/settings/bulk', payload)
      setSkydioSaved(true)
    } catch (err) {
      setError(err.message || 'Skydio save failed')
    } finally { setSavingSkydio(false) }
  }

  const handleSaveSmtp = async () => {
    if (smtpForm.smtp_enabled === 'true' && (!smtpForm.smtp_host || !smtpForm.smtp_from_address)) {
      setError('SMTP host and From address are required when enabling email')
      return
    }
    setSavingSmtp(true); setError('')
    try {
      const payload = Object.entries(smtpForm).map(([key, value]) => ({ key, value: String(value) }))
      await api.put('/settings/bulk', payload)
      setSmtpSaved(true)
    } catch (err) {
      setError(err.message || 'SMTP save failed')
    } finally { setSavingSmtp(false) }
  }

  const handleImportLogs = async () => {
    if (importFiles.length === 0) return
    setImporting(true); setError('')
    const results = []
    try {
      // One at a time: each import holds the sync lock.
      await inSequence(importFiles, async (f) => {
        const fd = new FormData()
        fd.append('file', f)
        try {
          const res = await api.upload('/export/flights/import/log', fd)
          results.push({ filename: f.name, ok: true, ...res })
        } catch (err) {
          results.push({ filename: f.name, ok: false, error: err.message })
        }
      })
      setImportResult(results)
    } finally { setImporting(false) }
  }

  // Recovery mode reactivates an existing admin after a redacted-backup restore;
  // it reuses the fresh-install wizard with different copy, so pick the strings
  // once rather than branching inside the JSX.
  const copy = recovery
    ? { subtitle: 'Backup restored. Reactivate an administrator to sign in.',
        heading: 'Reactivate Administrator', placeholder: 'Existing administrator username',
        submitIdle: 'Reactivate & Sign In', submitBusy: 'Reactivating...' }
    : { subtitle: "Welcome! Let's set up your account.",
        heading: 'Create Admin Account', placeholder: 'Choose a username',
        submitIdle: 'Create Account & Start', submitBusy: 'Creating...' }
  const submitLabel = loading ? copy.submitBusy : copy.submitIdle

  return (
    <main className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="w-full max-w-lg">
        {/* Header */}
        <div className="text-center mb-8">
          <div className="w-16 h-16 bg-primary/15 rounded-2xl flex items-center justify-center mx-auto mb-4">
            <QuadcopterIcon className="w-8 h-8 text-primary" />
          </div>
          <h1 className="text-3xl font-bold text-foreground">Drone Unit Manager</h1>
          <p className="text-muted-foreground mt-2">
            {copy.subtitle}
          </p>
        </div>

        <RecoveryBanner recovery={recovery} />

        <div className="bg-card border border-border rounded-xl p-6 space-y-4">
          {step === 1 && (
            <>
              <h2 className="text-lg font-semibold flex items-center gap-2">
                <Shield className="w-5 h-5 text-primary" /> Organization
              </h2>
              <div>
                <label htmlFor="organization-name" className="block text-sm font-medium mb-1">Organization Name</label>
                <input id="organization-name"
                  type="text"
                  value={form.org_name}
                  onChange={e => setForm({...form, org_name: e.target.value})}
                  placeholder="e.g., Sheriff's Office"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
              </div>
              <div>
                <label htmlFor="timezone" className="block text-sm font-medium mb-1">Time Zone</label>
                <select id="timezone"
                  value={form.timezone}
                  onChange={e => setForm({...form, timezone: e.target.value})}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                >
                  {TIMEZONES.map(tz => <option key={tz} value={tz}>{tz}</option>)}
                </select>
                <p className="text-xs text-muted-foreground mt-1">All flight times display in this zone. Stored data stays in UTC.</p>
              </div>
              <div>
                <label htmlFor="your-name" className="block text-sm font-medium mb-1">Your Name</label>
                <input id="your-name"
                  type="text"
                  value={form.display_name}
                  onChange={e => setForm({...form, display_name: e.target.value})}
                  placeholder="e.g., John Doe"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
              </div>
              <div>
                <label htmlFor="email" className="block text-sm font-medium mb-1">Email Address</label>
                <input id="email"
                  type="email"
                  value={form.email}
                  onChange={e => setForm({...form, email: e.target.value})}
                  required
                  aria-describedby="setup-email-hint"
                  placeholder="e.g., jdoe@agency.example.gov"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
                <p id="setup-email-hint" className="text-xs text-muted-foreground mt-1">Required. Sign-in codes are sent here, so you need it to sign in again. Also used for email digests and pilot profile matching.</p>
              </div>
              <button
                onClick={() => setStep(2)}
                disabled={!form.display_name || !form.email.trim()}
                className="w-full py-2.5 bg-primary text-primary-foreground rounded-lg font-medium disabled:opacity-50 flex items-center justify-center gap-2"
              >
                Continue <ArrowRight className="w-4 h-4" />
              </button>
            </>
          )}

          {step === 3 && (
            <>
              <div>
                <h2 className="text-lg font-semibold flex items-center gap-2">
                  <CheckCircle2 className="w-5 h-5 text-success" /> Account created
                </h2>
                <p className="text-sm text-muted-foreground mt-1">
                  Optional setup below — each section is independent. Skip whatever you'll configure later. Everything here can also be changed in Settings after you start using the app.
                </p>
              </div>

              {/* Organization logo */}
              <div className="border-t border-border pt-3">
                <h3 className="text-sm font-semibold text-foreground flex items-center gap-2 mb-2">
                  <ImageIcon className="w-4 h-4 text-primary" /> Organization Logo
                  {logoSaved && <span className="text-xs text-success ml-1">saved</span>}
                </h3>
                <p className="text-xs text-muted-foreground mb-2">Appears on PDF report headers and on the login screen. PNG, JPG, or SVG.</p>
                <input ref={logoFileRef} type="file" accept="image/*" className="hidden" onChange={e => { setLogoFile(e.target.files[0] || null); setLogoSaved(false) }} />
                <div className="flex gap-2">
                  <button type="button" onClick={() => logoFileRef.current?.click()} className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm hover:bg-accent text-left truncate">
                    {logoFile ? logoFile.name : 'Choose file...'}
                  </button>
                  <button type="button" onClick={handleSaveLogo} disabled={!logoFile || savingLogo || logoSaved}
                    className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium disabled:opacity-50">
                    {savingLogo ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Upload'}
                  </button>
                </div>
              </div>

              {/* Skydio integration */}
              <div className="border-t border-border pt-3">
                <h3 className="text-sm font-semibold text-foreground flex items-center gap-2 mb-2">
                  <Plug className="w-4 h-4 text-primary" /> Skydio Integration
                  {skydioSaved && <span className="text-xs text-success ml-1">saved</span>}
                </h3>
                <p className="text-xs text-muted-foreground mb-2">Auto-sync flights, fleet, and accessories from Skydio Cloud. Generate a token at <span className="font-mono text-foreground">skydio.com → Account → API Tokens</span>.</p>
                <input aria-label="Skydio token ID" type="text" value={skydioForm.skydio_token_id}
                  onChange={e => { setSkydioForm({ ...skydioForm, skydio_token_id: e.target.value }); setSkydioSaved(false) }}
                  placeholder="Token ID"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm mb-2" />
                <input aria-label="Skydio API token" type="password" value={skydioForm.skydio_api_token}
                  onChange={e => { setSkydioForm({ ...skydioForm, skydio_api_token: e.target.value }); setSkydioSaved(false) }}
                  placeholder="API Token (kept private)"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm mb-2 font-mono text-xs" />
                <button type="button" onClick={handleSaveSkydio} disabled={savingSkydio || skydioSaved}
                  className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium disabled:opacity-50">
                  {savingSkydio ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Save Skydio'}
                </button>
              </div>

              {/* SMTP / email */}
              <div className="border-t border-border pt-3">
                <h3 className="text-sm font-semibold text-foreground flex items-center gap-2 mb-2">
                  <Mail className="w-4 h-4 text-primary" /> Email (SMTP)
                  {smtpSaved && <span className="text-xs text-success ml-1">saved</span>}
                </h3>
                <p className="text-xs text-muted-foreground mb-2">Enable to send daily digests and notifications. Works with Gmail, Microsoft 365, or any SMTP relay.</p>
                <label className="flex items-center gap-2 mb-2 cursor-pointer">
                  <input type="checkbox" checked={smtpForm.smtp_enabled === 'true'}
                    onChange={() => { setSmtpForm({ ...smtpForm, smtp_enabled: smtpForm.smtp_enabled === 'true' ? 'false' : 'true' }); setSmtpSaved(false) }}
                    className="w-4 h-4" />
                  <span className="text-sm text-foreground">Enable email sending</span>
                </label>
                {smtpForm.smtp_enabled === 'true' && (
                  <div className="space-y-2">
                    <div className="grid grid-cols-3 gap-2">
                      <input aria-label="SMTP host" type="text" placeholder="Host (smtp.gmail.com)" value={smtpForm.smtp_host}
                        onChange={e => { setSmtpForm({ ...smtpForm, smtp_host: e.target.value }); setSmtpSaved(false) }}
                        className="col-span-2 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                      <input aria-label="SMTP port" type="number" placeholder="Port" value={smtpForm.smtp_port}
                        onChange={e => { setSmtpForm({ ...smtpForm, smtp_port: e.target.value }); setSmtpSaved(false) }}
                        className="px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                    </div>
                    <input aria-label="SMTP username" type="text" placeholder="Username" value={smtpForm.smtp_username}
                      onChange={e => { setSmtpForm({ ...smtpForm, smtp_username: e.target.value }); setSmtpSaved(false) }}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                    <input aria-label="SMTP password" type="password" placeholder="Password / App Password" value={smtpForm.smtp_password}
                      onChange={e => { setSmtpForm({ ...smtpForm, smtp_password: e.target.value }); setSmtpSaved(false) }}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                    <input aria-label="From address" type="text" placeholder="From address (alerts@agency.example.gov)" value={smtpForm.smtp_from_address}
                      onChange={e => { setSmtpForm({ ...smtpForm, smtp_from_address: e.target.value }); setSmtpSaved(false) }}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                    <input aria-label="From name" type="text" placeholder="From name (DUM Notifications)" value={smtpForm.smtp_from_name}
                      onChange={e => { setSmtpForm({ ...smtpForm, smtp_from_name: e.target.value }); setSmtpSaved(false) }}
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm" />
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={smtpForm.smtp_tls === 'true'}
                        onChange={() => { setSmtpForm({ ...smtpForm, smtp_tls: smtpForm.smtp_tls === 'true' ? 'false' : 'true' }); setSmtpSaved(false) }}
                        className="w-4 h-4" />
                      <span className="text-sm text-foreground">Use TLS / STARTTLS</span>
                    </label>
                  </div>
                )}
                <button type="button" onClick={handleSaveSmtp} disabled={savingSmtp || smtpSaved}
                  className="mt-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium disabled:opacity-50">
                  {savingSmtp ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Save Email Settings'}
                </button>
              </div>

              {/* Initial flight log import */}
              <div className="border-t border-border pt-3">
                <h3 className="text-sm font-semibold text-foreground flex items-center gap-2 mb-2">
                  <FileUp className="w-4 h-4 text-primary" /> Initial Flight Log Import
                </h3>
                <p className="text-xs text-muted-foreground mb-2">Upload existing logs (DJI .txt, Litchi CSV, Airdata CSV/JSON/ZIP, Parrot GUTMA JSON, Skydio CSV/XLSX). Format is auto-detected. You can also do this later from Settings → Integrations.</p>
                <input ref={importFileRef} type="file" multiple className="hidden"
                  onChange={e => { setImportFiles(Array.from(e.target.files || [])); setImportResult(null) }} />
                <div className="flex gap-2">
                  <button type="button" onClick={() => importFileRef.current?.click()}
                    className="flex-1 px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm hover:bg-accent text-left truncate">
                    {importFiles.length > 0 ? `${importFiles.length} file(s) selected` : 'Choose files...'}
                  </button>
                  <button type="button" onClick={handleImportLogs} disabled={importFiles.length === 0 || importing}
                    className="px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium disabled:opacity-50">
                    {importing ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Import'}
                  </button>
                </div>
                {importResult && (
                  <div className="mt-2 text-xs space-y-0.5">
                    {importResult.map((r, idx) => (
                      <p key={`${idx}-${r.filename}`} className={r.ok ? 'text-success' : 'text-danger'}>
                        {r.ok ? '✓' : '✗'} {r.filename}{r.ok && r.points_imported ? ` — ${r.points_imported} points` : ''}{r.error ? ` — ${r.error}` : ''}
                      </p>
                    ))}
                  </div>
                )}
              </div>

              {error && (
                <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-3 text-sm">{error}</div>
              )}

              <button
                onClick={() => { globalThis.location.href = '/' }}
                className="w-full py-2.5 bg-primary text-primary-foreground rounded-lg font-medium flex items-center justify-center gap-2"
              >
                Go to Dashboard <ArrowRight className="w-4 h-4" />
              </button>
            </>
          )}

          {step === 2 && (
            <>
              <h2 className="text-lg font-semibold flex items-center gap-2">
                <Shield className="w-5 h-5 text-primary" /> {copy.heading}
              </h2>
              <div>
                <label htmlFor="username" className="block text-sm font-medium mb-1">Username</label>
                <input id="username"
                  type="text"
                  value={form.username}
                  onChange={e => setForm({...form, username: e.target.value})}
                  placeholder={copy.placeholder}
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
              </div>
              <div>
                <label htmlFor="password" className="block text-sm font-medium mb-1">Password</label>
                <input id="password"
                  type="password"
                  value={form.password}
                  onChange={e => setForm({...form, password: e.target.value})}
                  placeholder="Min 12 chars, 1 uppercase, 1 number"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
              </div>
              <div>
                <label htmlFor="confirm-password" className="block text-sm font-medium mb-1">Confirm Password</label>
                <input id="confirm-password"
                  type="password"
                  value={form.password_confirm}
                  onChange={e => setForm({...form, password_confirm: e.target.value})}
                  placeholder="Confirm your password"
                  className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground"
                />
              </div>
              <InstallTokenField value={installToken} onChange={setInstallToken} />
              {error && (
                <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-3 text-sm">{error}</div>
              )}
              <div className="flex gap-2">
                {!recovery && (
                  <button onClick={() => setStep(1)} className="px-4 py-2.5 bg-secondary text-foreground rounded-lg">Back</button>
                )}
                <button
                  onClick={handleSubmit}
                  disabled={loading || !form.username || !form.password || !installToken}
                  className="flex-1 py-2.5 bg-primary text-primary-foreground rounded-lg font-medium disabled:opacity-50"
                >
                  {submitLabel}
                </button>
              </div>
            </>
          )}
        </div>

        {/* Restore from Backup */}
        <div className="mt-4">
          <button
            onClick={() => setShowRestore(!showRestore)}
            className="w-full text-center text-sm text-muted-foreground hover:text-foreground transition-colors"
          >
            {showRestore ? 'Hide restore option' : 'Restore from a backup instead?'}
          </button>
          {showRestore && (
            <div className="bg-card border border-border rounded-xl p-6 mt-3 space-y-4">
              <h3 className="text-base font-semibold text-foreground">Restore from Backup</h3>
              <p className="text-sm text-muted-foreground">
                Upload a backup file exported from another Drone Unit Manager instance. This will restore all data, settings, and uploaded files. Before anything is replaced, a snapshot of this install's data is saved under /app/data/backups/restore-snapshots.
              </p>
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="w-full border-2 border-dashed border-border rounded-xl p-6 text-center cursor-pointer hover:border-primary/50 transition-colors bg-transparent"
              >
                <Upload className="w-8 h-8 mx-auto text-muted-foreground/50 mb-2" />
                <p className="text-sm text-muted-foreground">
                  {restoreFile ? restoreFile.name : 'Click to select a backup file (.zip.age)'}
                </p>
              </button>
              <input ref={fileRef} type="file" accept=".age" className="hidden" onChange={e => { setRestoreFile(e.target.files[0]); setHeldItems(null); setConfirmHolds('') }} />
              {restoreFile && !restoreResult && (
                <>
                  <div>
                    <label htmlFor="install-token" className="block text-sm font-medium mb-1">Install Token</label>
                    <input
                      id="install-token"
                      type="text"
                      autoComplete="off"
                      spellCheck="false"
                      value={installToken}
                      onChange={e => setInstallToken(e.target.value.trim())}
                      placeholder="64-character token from container logs"
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
                    />
                    <p className="text-xs text-muted-foreground mt-1">
                      Required for a fresh-install restore. Read <code className="text-foreground">install_token.txt</code> from the container's data directory (<code className="text-foreground">/app/data</code>), or run <code className="text-foreground">docker logs &lt;container&gt;</code> and look for "install token" (printed at first startup).
                    </p>
                  </div>
                  <div>
                    <label htmlFor="backup-secret-key" className="block text-sm font-medium mb-1">Backup secret key</label>
                    <input
                      id="backup-secret-key"
                      type="password"
                      autoComplete="off"
                      spellCheck="false"
                      value={backupSecretKey}
                      onChange={e => setBackupSecretKey(e.target.value.trim())}
                      placeholder="AGE-SECRET-KEY-1..."
                      aria-describedby="backup-secret-key-help"
                      className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
                    />
                    <p id="backup-secret-key-help" className="text-xs text-muted-foreground mt-1">
                      The secret key made with the backup public key. It is used for this restore only and never stored. An unencrypted .zip from before version 4 must be encrypted first (see docs/upgrading.md).
                    </p>
                  </div>
                  {heldItems && (
                    <div className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-3 text-sm space-y-2">
                      <p className="font-medium text-warning">This restore would remove or change items under legal hold</p>
                      <ul className="list-disc pl-5 text-foreground">
                        {heldItems.map(h => <li key={`${h.type}-${h.id}`}>{h.type} {h.id}: {h.title}</li>)}
                      </ul>
                      <label htmlFor="confirm-holds" className="block text-xs text-muted-foreground">
                        Type <code className="text-foreground">RESTORE HELD ITEMS</code> to restore anyway.
                      </label>
                      <input
                        id="confirm-holds"
                        type="text"
                        autoComplete="off"
                        value={confirmHolds}
                        onChange={e => setConfirmHolds(e.target.value)}
                        className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
                      />
                    </div>
                  )}
                  <button
                    onClick={async () => {
                      if (!installToken) {
                        setError('Install token is required. Check the container logs.')
                        return
                      }
                      setRestoring(true)
                      setError('')
                      try {
                        const fd = new FormData()
                        fd.append('file', restoreFile)
                        if (backupSecretKey) fd.append('backup_secret_key', backupSecretKey)
                        if (heldItems) fd.append('confirm_holds', confirmHolds)
                        const result = await api.upload('/backup/import', fd, { 'X-Install-Token': installToken }, { timeout: 0 })
                        setRestoreResult(result)
                        setBackupSecretKey('')
                        setTimeout(() => { globalThis.location.href = '/login' }, 3000)
                      } catch (err) {
                        if (err.status === 409 && err.data?.held_items) {
                          setHeldItems(err.data.held_items)
                          setError('')
                        } else {
                          setError(err.message || 'Restore failed')
                        }
                      } finally {
                        setRestoring(false)
                      }
                    }}
                    disabled={restoring || !installToken || (heldItems && confirmHolds !== 'RESTORE HELD ITEMS')}
                    className="w-full py-2.5 bg-emerald-700 text-white rounded-lg font-medium disabled:opacity-50 flex items-center justify-center gap-2"
                  >
                    {restoring ? <><Loader2 className="w-4 h-4 animate-spin" /> Restoring...</> : 'Restore Backup'}
                  </button>
                </>
              )}
              {restoreResult && (
                <div className="bg-emerald-500/10 border border-emerald-500/30 text-success rounded-lg p-4 text-sm space-y-1">
                  <p className="font-medium">Restore complete!</p>
                  <p>Restored {restoreResult.rows_imported} rows across {restoreResult.tables_imported} tables.</p>
                  {restoreResult.files_restored > 0 && <p>{restoreResult.files_restored} files restored.</p>}
                  {restoreResult.telemetry_imported && <p>Telemetry data restored.</p>}
                  <p className="text-success mt-2">Redirecting to login...</p>
                </div>
              )}
              {error && !restoreResult && (
                <div className="bg-red-500/10 border border-red-500/30 text-danger rounded-lg p-3 text-sm">{error}</div>
              )}
            </div>
          )}
        </div>

        <p className="text-center text-xs text-muted-foreground mt-4">
          This account will have full administrator access.
        </p>
      </div>
    </main>
  )
}
