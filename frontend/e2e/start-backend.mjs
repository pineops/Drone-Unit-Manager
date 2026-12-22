import { existsSync, rmSync, mkdirSync, writeFileSync } from 'node:fs'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import net from 'node:net'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
const frontendDir = path.resolve(here, '..')
const repoRoot = path.resolve(frontendDir, '..')
const backendDir = path.join(repoRoot, 'backend')
const dataDir = path.join(here, '.e2e-data')

// Fresh empty DB every run.
if (existsSync(dataDir)) rmSync(dataDir, { recursive: true, force: true })
mkdirSync(dataDir, { recursive: true })

// A mail sink: a minimal SMTP server on localhost that writes each message to
// .e2e-data/mail, where the specs read sign-in codes and links
// (helpers/mail.js). global-setup points the app's mail settings at it.
const SMTP_PORT = 2525
const mailDir = path.join(dataDir, 'mail')
mkdirSync(mailDir, { recursive: true })
let mailCount = 0
const sink = net.createServer((socket) => {
  let buffer = ''
  let inData = false
  socket.write('220 localhost e2e mail sink\r\n')
  socket.on('data', (chunk) => {
    buffer += chunk.toString('utf8')
    for (;;) {
      if (inData) {
        const end = buffer.indexOf('\r\n.\r\n')
        if (end < 0) return
        mailCount += 1
        writeFileSync(path.join(mailDir, `${String(mailCount).padStart(5, '0')}.eml`), buffer.slice(0, end))
        buffer = buffer.slice(end + 5)
        inData = false
        socket.write('250 OK\r\n')
        continue
      }
      const line = buffer.indexOf('\r\n')
      if (line < 0) return
      const command = buffer.slice(0, line).toUpperCase()
      buffer = buffer.slice(line + 2)
      if (command.startsWith('DATA')) { inData = true; socket.write('354 End with <CRLF>.<CRLF>\r\n') }
      else if (command.startsWith('QUIT')) { socket.end('221 Bye\r\n'); return }
      else socket.write('250 OK\r\n')
    }
  })
  socket.on('error', () => {})
})
sink.listen(SMTP_PORT, '127.0.0.1')
// Without the sink no sign-in code arrives, so a port already in use ends the
// run here, with the reason, rather than as timeouts in every spec.
let proc = null
sink.on('error', (err) => {
  console.error(`e2e mail sink: ${err.message}`)
  proc?.kill('SIGTERM')
  process.exit(1)
})

// Resolve a Python that has the backend deps (uvicorn, fastapi, ...).
const candidates = [
  path.join(backendDir, '.venv', 'Scripts', 'python.exe'), // Windows venv
  path.join(backendDir, '.venv', 'bin', 'python'),         // POSIX venv
  path.join(backendDir, 'venv', 'Scripts', 'python.exe'),  // Windows venv (no dot)
  path.join(backendDir, 'venv', 'bin', 'python'),          // POSIX venv (no dot)
]
const python = candidates.find(existsSync) || 'python' // CI: uv pip install --system

proc = spawn(python, ['-m', 'uvicorn', 'app.main:app', '--port', '8000'], {
  cwd: backendDir,
  env: {
    ...process.env,
    PYTHONPATH: '.',
    DATA_DIR: dataDir,
    SECRET_KEY: 'e2e-secret-key-do-not-use-in-prod',
    // A fresh key per run, for the encrypted secret settings.
    SECRETS_KEY: randomBytes(32).toString('base64'),
    // The browser reaches the app through the Vite dev server, which proxies
    // /api here. Plain http, so the cookie is dum_session_5173 without Secure.
    PUBLIC_ORIGIN: 'http://localhost:5173',
    TZ: 'America/Chicago',
  },
  stdio: 'inherit',
})
proc.on('exit', (code) => { sink.close(); process.exit(code ?? 0) })
process.on('SIGTERM', () => proc.kill('SIGTERM'))
process.on('SIGINT', () => proc.kill('SIGINT'))
// Never leave the backend running after this script ends.
process.on('exit', () => { if (proc.exitCode === null) proc.kill('SIGTERM') })
