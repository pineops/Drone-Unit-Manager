/**
 * Centralized API client for all backend communication.
 * Sends the HttpOnly session cookie with every request (page scripts never see
 * it), returns to sign-in when the session has ended, and sanitizes errors.
 */

/** @type {string} Base URL prefix for all API requests. */
const API_BASE = '/api'

/** @type {number} Per-request timeout in milliseconds. Without it, a hung
 *  backend would leave every spinner stuck forever. */
const DEFAULT_TIMEOUT_MS = 30000

/** Content types openFile() may show inline from a blob: URL. */
const INLINE_SAFE_TYPES = new Set([
  'application/pdf', 'image/jpeg', 'image/png', 'image/gif', 'image/webp', 'image/bmp', 'image/tiff',
])

/** Same-origin requests carry the session cookie; it is never sent elsewhere. */
const CREDENTIALS = 'same-origin'

/** Requests whose 401 means something other than an ended session: a wrong
 *  password or a turned-off account at sign-in and its later steps, and
 *  signing out of a session that already ended. */
const NO_REDIRECT_ON_401 = new Set([
  '/auth/login', '/auth/logout', '/auth/login/code', '/auth/login/resend', '/auth/sign-in-link',
  '/auth/forgot-password', '/auth/reset-password', '/auth/email-change/confirm',
])

/** localStorage key that says this browser is signed in. Not a credential: the
 *  session is the HttpOnly cookie. Each sign-in writes a new value, so other
 *  tabs can tell a sign-in from a sign-out, and its removal signs every tab out. */
export const SIGNED_IN_KEY = 'signedIn'

/** Module-level guard so several concurrent 401s trigger only one logout +
 *  redirect, instead of each clobbering location.href and stacking toasts. */
let sessionExpired = false

/** Forget the signed-in user and return to sign-in exactly once per session. */
function handleUnauthorized() {
  if (sessionExpired) return
  sessionExpired = true
  localStorage.removeItem(SIGNED_IN_KEY)
  localStorage.removeItem('user')
  globalThis.location.href = '/login'
}

/** Re-arm the once-per-session logout guard after a successful (re-)login, so a
 *  future 401 in the same tab can again return to sign-in. */
export function resetSessionExpired() {
  sessionExpired = false
}

/** Combine AbortSignals into one that aborts as soon as any input does, so a
 *  caller's signal (e.g. a superseded list load) races the request timeout. */
function anySignal(signals) {
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.any === 'function') {
    return AbortSignal.any(signals)
  }
  const controller = new AbortController()
  const onAbort = (event) => {
    controller.abort(event?.target?.reason)
    for (const s of signals) s.removeEventListener('abort', onAbort)
  }
  for (const s of signals) {
    if (s.aborted) { controller.abort(s.reason); break }
    s.addEventListener('abort', onAbort)
  }
  return controller.signal
}

/** Parse a download filename from a Content-Disposition header. Prefers the
 *  RFC 5987 `filename*=charset''value` form (decoded), falling back to the
 *  legacy quoted/bare `filename=`. Returns `fallback` when neither is present.
 *  @param {string|null} disposition - The Content-Disposition header value.
 *  @param {string} fallback - Default name when nothing parseable is found.
 *  @returns {string} */
function parseFilename(disposition, fallback) {
  if (!disposition) return fallback
  // RFC 5987 extended form: filename*=UTF-8''my%20file.csv (stop at ';').
  const extended = /filename\*=\s*([^;]+)/i.exec(disposition)
  if (extended) {
    const raw = extended[1].trim().replace(/^["']|["']$/g, '')
    const parts = raw.split("''")
    const encoded = parts.length > 1 ? parts.slice(1).join("''") : raw
    try {
      return decodeURIComponent(encoded)
    } catch {
      return encoded
    }
  }
  // Legacy form: filename="my file.csv" or filename=my_file.csv (stop at ';').
  const legacy = /filename=\s*"?([^";]+)"?/i.exec(disposition)
  if (legacy) return legacy[1].trim()
  return fallback
}

/** Read a response body chunk by chunk, reporting the bytes received so far.
 *  @param {Response} res - The response to read.
 *  @param {(bytes: number) => void} onProgress - Called after each chunk.
 *  @returns {Promise<Blob>} The whole body, typed as the response was. */
async function readWithProgress(res, onProgress) {
  const reader = res.body.getReader()
  const chunks = []
  let received = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    chunks.push(value)
    received += value.length
    onProgress(received)
  }
  return new Blob(chunks, { type: res.headers.get('Content-Type') || '' })
}

/** Build a request AbortSignal that fires when the caller's signal aborts or the
 *  timeout elapses (whichever first). Pass timeoutMs 0/falsy to skip the timeout.
 *  @returns {{signal: AbortSignal|undefined, timeoutId: ReturnType<typeof setTimeout>|null}} */
function buildTimedSignal(callerSignal, timeoutMs) {
  if (!timeoutMs) {
    return { signal: callerSignal, timeoutId: null }
  }
  const timeoutController = new AbortController()
  const timeoutId = setTimeout(
    () => timeoutController.abort(new DOMException('Request timed out', 'TimeoutError')),
    timeoutMs,
  )
  const signal = callerSignal ? anySignal([callerSignal, timeoutController.signal]) : timeoutController.signal
  return { signal, timeoutId }
}

/** An Error carrying the HTTP status, so callers can tell a refusal from a failure. */
function httpError(message, status) {
  const error = new Error(message)
  error.status = status
  return error
}

// Where a FastAPI validation error points, before the field itself.
const LOC_ROOTS = new Set(['body', 'query', 'path', 'header', 'cookie', 'form'])

/** One FastAPI validation error as text that names its field, e.g.
 *  "Duration seconds: Input should be greater than or equal to 0". An error on
 *  the whole body (a model validator) has no field and keeps only its message.
 *  @param {Object} e - An item of a 422 detail list. @returns {string} */
function validationMessage(e) {
  const msg = String(e.msg || e.message || JSON.stringify(e)).replace(/^Value error, /, '')
  const field = [...(e.loc || [])].reverse().find(p => typeof p === 'string' && !LOC_ROOTS.has(p))
  if (!field) return msg
  const label = field.replaceAll('_', ' ')
  return `${label.charAt(0).toUpperCase()}${label.slice(1)}: ${msg}`
}

/** An error response's detail as one line of text, or null when it has none. */
export function detailText(detail) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map(validationMessage).join('; ')
  return null
}

/** Parse a non-OK response body and throw a sanitized Error. Hides SQL errors,
 *  tracebacks, and internal paths. Always throws.
 *  @param {Response} res @returns {Promise<never>} */
async function throwSanitizedError(res) {
  const error = await res.json().catch(() => ({ detail: res.statusText }))
  const sanitized = detailText(error.detail) ?? 'An error occurred. Please try again.'
  // Don't expose SQL errors, tracebacks, or internal paths
  if (sanitized.includes('SQL') || sanitized.includes('Traceback') || sanitized.includes('/app/')) {
    throw httpError('An unexpected error occurred. Please try again.', res.status)
  }
  throw httpError(sanitized, res.status)
}

/**
 * Core fetch wrapper that sends the session cookie and handles common error cases.
 * On 401 responses, returns to sign-in.
 * Sanitizes error messages to prevent leaking internal server details.
 * @param {string} path - API endpoint path (appended to API_BASE).
 * @param {RequestInit} [options={}] - Fetch options (method, body, headers, etc.).
 * @returns {Promise<Object>} Parsed JSON response body.
 * @throws {Error} On non-OK responses with a sanitized error message.
 */
async function request(path, options = {}) {
  const { signal: callerSignal, timeout, ...rest } = options
  const headers = {
    'Content-Type': 'application/json',
    ...options.headers,
  }

  // Abort the request if it outlives the timeout, while still honoring a
  // caller-provided signal (whichever fires first wins). Pass timeout: 0 to
  // disable for long-running operations (provider sync, telemetry pull).
  const timeoutMs = timeout === undefined ? DEFAULT_TIMEOUT_MS : timeout
  const { signal, timeoutId } = buildTimedSignal(callerSignal, timeoutMs)

  let res
  try {
    res = await fetch(`${API_BASE}${path}`, { ...rest, headers, signal, credentials: CREDENTIALS })
  } catch (err) {
    if (err?.name === 'TimeoutError') {
      throw new Error('The request timed out. Please try again.')
    }
    throw err
  } finally {
    if (timeoutId) clearTimeout(timeoutId)
  }

  // Automatic session expiry: return to sign-in on 401 (once). A 401 from the
  // login request itself is a bad-credentials error, not an expired session, so
  // let it fall through to the sanitization path below and surface the real
  // detail for LoginPage to render inline.
  if (res.status === 401 && !NO_REDIRECT_ON_401.has(path)) {
    handleUnauthorized()
    throw httpError('Session expired. Please log in again.', 401)
  }

  if (!res.ok) {
    await throwSanitizedError(res)
  }

  // 204 No Content and other empty bodies have nothing to parse.
  if (res.status === 204) return null
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

/**
 * Run a fetch with the same timeout/AbortController behavior request() uses,
 * honoring a caller-provided signal (whichever fires first wins). On 401 it
 * returns to sign-in via handleUnauthorized(). Used by the
 * blob-download and upload helpers so they get parity with request().
 * @param {string} url - Fully qualified URL to fetch.
 * @param {RequestInit} init - Fetch init (method, headers, body).
 * @param {{timeout?: number, signal?: AbortSignal}} [options={}] - timeout in
 *   ms (default DEFAULT_TIMEOUT_MS, 0 disables) and an optional caller signal.
 * @returns {Promise<Response>} The raw Response (caller checks res.ok).
 */
async function fetchWithTimeout(url, init, options = {}) {
  const { signal: callerSignal, timeout } = options
  const timeoutMs = timeout === undefined ? DEFAULT_TIMEOUT_MS : timeout
  let signal = callerSignal
  let timeoutId = null
  if (timeoutMs) {
    const timeoutController = new AbortController()
    timeoutId = setTimeout(
      () => timeoutController.abort(new DOMException('Request timed out', 'TimeoutError')),
      timeoutMs,
    )
    signal = callerSignal ? anySignal([callerSignal, timeoutController.signal]) : timeoutController.signal
  }

  let res
  try {
    res = await fetch(url, { ...init, signal, credentials: CREDENTIALS })
  } catch (err) {
    if (err?.name === 'TimeoutError') {
      throw new Error('The request timed out. Please try again.')
    }
    throw err
  } finally {
    if (timeoutId) clearTimeout(timeoutId)
  }

  if (res.status === 401) {
    handleUnauthorized()
    throw httpError('Session expired. Please log in again.', 401)
  }
  return res
}

/**
 * GET a section of a page the user may be refused. Skips the request when the
 * permission is already off, and gives the fallback on a 403, so the section
 * shows its empty state and the rest of the page still works. Any other failure
 * rejects, so it is not mistaken for having nothing to show.
 * @param {boolean} allowed - The result of the matching can() check.
 * @param {string} path - GET endpoint.
 * @param {*} fallback - Value to resolve with when skipped or refused.
 * @param {RequestInit} [options] - Extra fetch options (e.g. { signal }).
 * @returns {Promise<*>}
 */
export function getIfAllowed(allowed, path, fallback, options) {
  if (!allowed) return Promise.resolve(fallback)
  return request(path, options).catch((err) => {
    if (err.status === 403) return fallback
    throw err
  })
}

/**
 * GET a secondary section of a page that must not take the page down with it.
 * Like getIfAllowed, but any failure gives the fallback, so the section shows
 * its empty state. A page's primary record stays a plain api.get.
 * @param {boolean} allowed - The result of the matching can() check.
 * @param {string} path - GET endpoint.
 * @param {*} fallback - Value to resolve with when skipped or failed.
 * @param {RequestInit} [options] - Extra fetch options (e.g. { signal }).
 * @returns {Promise<*>}
 */
export function getSection(allowed, path, fallback, options) {
  return getIfAllowed(allowed, path, fallback, options).catch(() => fallback)
}

/**
 * API client with convenience methods for each HTTP verb.
 * All methods send the session cookie and handle errors.
 */
export const api = {
  /** @param {string} path - GET endpoint. @param {RequestInit} [options] - Extra fetch options (e.g. { signal }). @returns {Promise<Object>} */
  get: (path, options) => request(path, options),
  /** @param {string} path - POST endpoint. @param {Object} data - Request body. @param {RequestInit} [options] - Extra fetch options (e.g. { signal }). @returns {Promise<Object>} */
  post: (path, data, options) => request(path, { method: 'POST', body: JSON.stringify(data), ...options }),
  /** @param {string} path - PATCH endpoint. @param {Object} data - Partial update body. @param {RequestInit} [options] - Extra fetch options. @returns {Promise<Object>} */
  patch: (path, data, options) => request(path, { method: 'PATCH', body: JSON.stringify(data), ...options }),
  /** @param {string} path - PUT endpoint. @param {Object} data - Full replacement body. @param {RequestInit} [options] - Extra fetch options. @returns {Promise<Object>} */
  put: (path, data, options) => request(path, { method: 'PUT', body: JSON.stringify(data), ...options }),
  /** @param {string} path - DELETE endpoint. @param {RequestInit} [options] - Extra fetch options. @returns {Promise<Object>} */
  delete: (path, options) => request(path, { method: 'DELETE', ...options }),

  /**
   * POST a JSON body and trigger a file download from the response blob.
   * Extracts the filename from the Content-Disposition header if available.
   * @param {string} path - API endpoint path.
   * @param {Object} body - JSON request body.
   * @param {{timeout?: number, signal?: AbortSignal}} [options={}] - timeout in
   *   ms (default 30s, 0 disables) and an optional caller AbortSignal.
   * @returns {Promise<void>}
   */
  downloadPost: async (path, body, options = {}) => {
    const res = await fetchWithTimeout(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }, options)
    if (!res.ok) throw new Error('Download failed')
    const blob = await res.blob()
    const filename = parseFilename(res.headers.get('Content-Disposition'), 'report.pdf')
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  /**
   * GET a file and trigger a browser download from the response blob.
   * Extracts the filename from Content-Disposition, defaulting to "export.csv".
   * @param {string} path - API endpoint path.
   * @param {{timeout?: number, signal?: AbortSignal, onProgress?: (bytes: number) => void}} [options={}] -
   *   timeout in ms (default 30s, 0 disables), an optional caller AbortSignal,
   *   and an optional callback told the bytes received so far as they arrive.
   * @returns {Promise<void>}
   */
  download: async (path, options = {}) => {
    const { onProgress, ...fetchOptions } = options
    const res = await fetchWithTimeout(`${API_BASE}${path}`, {}, fetchOptions)
    if (!res.ok) throw new Error('Download failed')
    const blob = onProgress && res.body ? await readWithProgress(res, onProgress) : await res.blob()
    const filename = parseFilename(res.headers.get('Content-Disposition'), 'export.csv')
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  /**
   * Fetch a stored file and show it: PDFs and raster images open in a new tab,
   * anything else downloads. A blob: URL document runs on this origin under
   * the app's CSP, so only types that cannot run script are opened.
   * @param {string} path - API endpoint path serving the file.
   * @param {{timeout?: number, signal?: AbortSignal}} [options={}]
   * @returns {Promise<void>}
   */
  openFile: async (path, options = {}) => {
    const res = await fetchWithTimeout(`${API_BASE}${path}`, {}, options)
    if (!res.ok) throw new Error('Could not open file')
    const type = (res.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase()
    const data = await res.blob()
    if (INLINE_SAFE_TYPES.has(type)) {
      const url = URL.createObjectURL(new Blob([data], { type }))
      globalThis.open(url, '_blank')
      setTimeout(() => URL.revokeObjectURL(url), 60000)
      return
    }
    const url = URL.createObjectURL(new Blob([data], { type: 'application/octet-stream' }))
    const a = document.createElement('a')
    a.href = url
    a.download = parseFilename(res.headers.get('Content-Disposition'), 'download')
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
  /**
   * GET a stored file as a Blob with the session cookie, for files shown from a
   * blob: URL (a decoded preview, or a load whose failure must be reported).
   * @param {string} path - API endpoint path serving the file.
   * @param {{timeout?: number, signal?: AbortSignal}} [options={}]
   * @returns {Promise<Blob>}
   */
  blob: async (path, options = {}) => {
    const res = await fetchWithTimeout(`${API_BASE}${path}`, {}, options)
    if (!res.ok) throw httpError('Could not load file', res.status)
    return res.blob()
  },
  /**
   * Upload a file via multipart/form-data POST.
   * Does not set Content-Type header (browser sets boundary automatically).
   * @param {string} path - API endpoint path.
   * @param {FormData} formData - Form data containing the file and metadata.
   * @param {Object} [extraHeaders={}] - Additional request headers.
   * @param {{timeout?: number, signal?: AbortSignal}} [options={}] - timeout in
   *   ms (default 30s, 0 disables for large import/backup uploads) and an
   *   optional caller AbortSignal.
   * @returns {Promise<Object>} Parsed JSON response body.
   */
  upload: async (path, formData, extraHeaders = {}, options = {}) => {
    const res = await fetchWithTimeout(`${API_BASE}${path}`, {
      method: 'POST',
      headers: extraHeaders,
      body: formData,
    }, options)
    if (!res.ok) {
      const data = await res.json().catch(() => ({}))
      const msg = detailText(data.detail) ?? 'Upload failed'
      if (msg.includes('SQL') || msg.includes('Traceback') || msg.includes('/app/')) {
        throw new Error('An unexpected error occurred')
      }
      const error = new Error(msg)
      error.status = res.status
      error.data = data
      throw error
    }
    return res.json()
  },
}
