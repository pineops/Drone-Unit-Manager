import { readFileSync } from 'node:fs'
import path from 'node:path'
import { mailCount, waitForCode } from './mail.js'

const API = 'http://localhost:8000/api'
// What start-backend.mjs sets PUBLIC_ORIGIN to. A change made with the session
// cookie must name it, as the browser does for the app's own pages.
const APP_ORIGIN = 'http://localhost:5173'
// The session cookie's name on a plain-http origin: its base and the port.
const SESSION_COOKIE = 'dum_session_5173'
// The cookie that ties an emailed code to the browser that entered the password.
const SIGN_IN_COOKIE = 'dum_signin_5173'

// Prefer getAdminToken() over apiLogin() in specs: the suite shares a per-IP
// 5-logins/60s rate limit; only global-setup and auth.spec should spend real logins.
// Reads the admin session cookie straight from the storageState global-setup
// wrote; no HTTP.
function tokenFromState(name) {
  const file = path.resolve(process.cwd(), `e2e/.auth/${name}.json`)
  const state = JSON.parse(readFileSync(file, 'utf8'))
  const cookie = (state.cookies ?? []).find(c => c.name === SESSION_COOKIE)
  if (cookie) return cookie.value
  throw new Error(`tokenFromState: no ${SESSION_COOKIE} cookie in ${file}`)
}

/** The session cookie a sign-in response set. */
function sessionFromResponse(res) {
  const header = res.headersArray().find(h => h.name.toLowerCase() === 'set-cookie' &&
    h.value.startsWith(`${SESSION_COOKIE}=`))
  if (!header) throw new Error(`no ${SESSION_COOKIE} cookie in the sign-in response`)
  return header.value.split(';')[0].slice(SESSION_COOKIE.length + 1)
}

export function getAdminToken() {
  return tokenFromState('admin')
}

// The pilot-role login global-setup saved, read the same way.
export function getPilotToken() {
  return tokenFromState('pilot')
}

/** Every e2e account's address: the mail sink takes any. */
export function e2eEmail(username) {
  return `${username}@example.com`
}

/** The cookie a response set, by name. */
function cookieFromResponse(res, name) {
  const header = res.headersArray().find(h => h.name.toLowerCase() === 'set-cookie' && h.value.startsWith(`${name}=`))
  return header ? header.value.split(';')[0].slice(name.length + 1) : null
}

/** Sign in over the API as the sign-in page does: the password, then the
 *  emailed code read from the mail sink. Returns the session cookie value. */
export async function apiLogin(request, username, password) {
  const before = mailCount(e2eEmail(username))
  const res = await request.post(`${API}/auth/login`, { data: { username, password } })
  if (!res.ok()) throw new Error(`login failed: ${res.status()} ${await res.text()}`)
  if ((await res.json()).status !== 'code_sent') return sessionFromResponse(res)
  const code = await waitForCode(e2eEmail(username), before)
  const challenge = cookieFromResponse(res, SIGN_IN_COOKIE)
  const done = await request.post(`${API}/auth/login/code`, {
    headers: { Cookie: `${SIGN_IN_COOKIE}=${challenge}` }, data: { code },
  })
  if (!done.ok()) throw new Error(`sign-in code failed: ${done.status()} ${await done.text()}`)
  return sessionFromResponse(done)
}

/** Calls the API as the session `token` names, from the app's own origin. */
export function api(request, token) {
  const headers = { Cookie: `${SESSION_COOKIE}=${token}`, Origin: APP_ORIGIN }
  return {
    get: (p) => request.get(`${API}${p}`, { headers }),
    post: (p, data) => request.post(`${API}${p}`, { headers, data }),
    patch: (p, data) => request.patch(`${API}${p}`, { headers, data }),
    put: (p, data) => request.put(`${API}${p}`, { headers, data }),
    del: (p) => request.delete(`${API}${p}`, { headers }),
  }
}

async function created(res, label) {
  if (!res.ok()) throw new Error(`${label}: ${res.status()} ${await res.text()}`)
  return res.json()
}

// --- Convenience creators (fields verified against the real backend schemas) ---

// POST /api/auth/users (admin only). role one of viewer|pilot|supervisor|admin.
export async function createUser(request, token, fields) {
  // Every login needs an address for its sign-in code.
  const data = { email: e2eEmail(fields.username), ...fields }
  return created(await api(request, token).post('/auth/users', data), 'createUser')
}

// POST /api/vehicles (supervisor+). Required: serial_number, manufacturer, model.
export async function createVehicle(request, token, fields) {
  return created(await api(request, token).post('/vehicles', fields), 'createVehicle')
}

// POST /api/pilots. Required: first_name, last_name.
export async function createPilotRecord(request, token, fields) {
  return created(await api(request, token).post('/pilots', fields), 'createPilotRecord')
}

// POST /api/flights. All fields optional; pass pilot_id + vehicle_id to link.
export async function createFlight(request, token, fields) {
  return created(await api(request, token).post('/flights', fields), 'createFlight')
}

// POST /api/certification-types (supervisor+). Required: name.
export async function createCertType(request, token, fields) {
  return created(await api(request, token).post('/certification-types', fields), 'createCertType')
}

// POST /api/pilot-certifications (supervisor+). Required: pilot_id, certification_type_id.
export async function createPilotCertification(request, token, fields) {
  return created(await api(request, token).post('/pilot-certifications', fields), 'createPilotCertification')
}
