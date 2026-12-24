/**
 * General-purpose utility functions for class merging, unit conversion, and date formatting.
 */
import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

// Program-wide display timezone (IANA name). null = use the browser's local zone.
let _displayTimezone = null

/** Set the program-wide display timezone (IANA name), e.g. 'America/Chicago'. */
export function setDisplayTimezone(tz) { _displayTimezone = tz || null }

/** Get the configured display timezone, or undefined to fall back to browser-local. */
export function getDisplayTimezone() { return _displayTimezone || undefined }

/**
 * Run `fn` with `tz`; if an invalid IANA zone name makes it throw (RangeError),
 * retry with no timezone (browser-local) instead of crashing.
 * @param {string|undefined} tz - IANA zone to try first.
 * @param {(tz: string|undefined) => T} fn - Callback that receives a timeZone value.
 * @returns {T} The callback's result, from the zoned attempt or the local fallback.
 */
function withZoneFallback(tz, fn) {
  try {
    return fn(tz)
  } catch {
    return fn(undefined)
  }
}

/** Curated IANA timezones offered in the setup and settings dropdowns. */
export const TIMEZONES = [
  'America/New_York', 'America/Chicago', 'America/Denver', 'America/Phoenix',
  'America/Los_Angeles', 'America/Anchorage', 'Pacific/Honolulu',
  'UTC', 'Europe/London', 'Europe/Paris', 'Australia/Sydney',
]

/**
 * Merge Tailwind CSS class names with conflict resolution.
 * Combines clsx conditional logic with tailwind-merge deduplication.
 * @param {...(string|Object|Array)} inputs - Class values, objects, or arrays.
 * @returns {string} Merged class string.
 */
export function cn(...inputs) {
  return twMerge(clsx(inputs))
}

/**
 * Format a duration in seconds to a human-readable string.
 * @param {number} seconds - Duration in seconds.
 * @returns {string} Formatted string like "2h 15m" or "5m 30s", or em-dash if falsy.
 */
export function formatDuration(seconds) {
  if (!seconds) return '—'
  const hrs = Math.floor(seconds / 3600)
  const mins = Math.floor((seconds % 3600) / 60)
  const secs = seconds % 60
  if (hrs > 0) return `${hrs}h ${mins}m`
  return `${mins}m ${secs}s`
}

/**
 * Format a distance in metres: whole metres under 999.5 m, otherwise kilometres.
 * @param {number|null|undefined} meters - Distance in metres.
 * @returns {string} Like "640 m" or "1.2 km", or em-dash when missing.
 */
export function formatDistance(meters) {
  if (meters == null) return '—'
  if (meters < 999.5) return `${Math.round(meters)} m`
  return `${(meters / 1000).toFixed(1)} km`
}

/**
 * Round a latitude or longitude to 7 decimals, dropping float noise.
 * @param {number|null|undefined} value - Coordinate in degrees.
 * @returns {number|null} The rounded value, or null when missing.
 */
export function roundCoord(value) {
  if (value == null) return null
  return Math.round(value * 1e7) / 1e7
}

/**
 * Convert seconds to decimal hours with one decimal place.
 * @param {number} seconds - Duration in seconds.
 * @returns {string} Hours as a fixed-point string (e.g. "2.5").
 */
export function formatHours(seconds) {
  if (!seconds) return '0.0'
  return (seconds / 3600).toFixed(1)
}

/**
 * Convert meters to feet, rounded to the nearest integer.
 * @param {number|null} m - Distance in meters.
 * @returns {number|null} Distance in feet, or null if input is null/undefined.
 */
export function metersToFeet(m) {
  if (m == null) return null
  return Math.round(m * 3.28084)
}

/**
 * Convert meters per second to miles per hour, rounded to one decimal.
 * @param {number|null} mps - Speed in meters per second.
 * @returns {number|null} Speed in mph, or null if input is null/undefined.
 */
export function mpsToMph(mps) {
  if (mps == null) return null
  return Math.round(mps * 2.23694 * 10) / 10
}

/**
 * Format an ISO date string to a localized short date (e.g. "Mar 26, 2026").
 * Handles date-only strings by appending T00:00:00 to avoid timezone shifts.
 * @param {string} iso - ISO 8601 date or datetime string.
 * @returns {string} Formatted date or em-dash if invalid/empty.
 */
export function formatDate(iso) {
  if (!iso) return '—'
  const d = new Date(iso.includes('T') ? iso : iso + 'T00:00:00')
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

// Calendar dates are handled as 'YYYY-MM-DD' strings. `new Date('2026-01-01')`
// is UTC midnight, which is still December 31 anywhere in the Americas, and
// `toISOString().slice(0, 10)` is the UTC day, which is tomorrow every evening.

const YMD = /^\d{4}-\d{2}-\d{2}$/

/** 'YYYY-MM-DD' of an instant in the display timezone (browser-local if unset). */
function zonedYmd(d, tz = getDisplayTimezone()) {
  return withZoneFallback(tz, zone => {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit',
    }).formatToParts(d)
    const g = t => parts.find(p => p.type === t).value
    return `${g('year')}-${g('month')}-${g('day')}`
  })
}

/**
 * Today's date where the unit is, as 'YYYY-MM-DD', for date inputs and ranges.
 * @returns {string}
 */
export function todayLocal() {
  return zonedYmd(new Date())
}

/**
 * The calendar date of a value: a date-only string is already one; a datetime
 * is an instant, dated in the display timezone.
 * @param {string} value - 'YYYY-MM-DD' or an ISO 8601 datetime.
 * @returns {string|null} 'YYYY-MM-DD', or null if empty/invalid.
 */
export function localDateOf(value) {
  if (!value) return null
  if (!value.includes('T')) return YMD.test(value.slice(0, 10)) ? value.slice(0, 10) : null
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? null : zonedYmd(d)
}

function dayNumber(ymd) {
  const [y, m, d] = ymd.split('-').map(Number)
  return Date.UTC(y, m - 1, d) / 86400000
}

/**
 * A calendar date plus a number of days (negative to go back).
 * @param {string} ymd - 'YYYY-MM-DD'.
 * @param {number} days
 * @returns {string} 'YYYY-MM-DD'.
 */
export function addDays(ymd, days) {
  const [y, m, d] = ymd.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10)
}

/**
 * A calendar date plus a number of months, kept within the target month
 * (January 31 plus one month is February 28 or 29, not March).
 * @param {string} ymd - 'YYYY-MM-DD'.
 * @param {number} months
 * @returns {string} 'YYYY-MM-DD'.
 */
export function addMonths(ymd, months) {
  const [y, m, d] = ymd.split('-').map(Number)
  const lastDay = new Date(Date.UTC(y, m - 1 + months + 1, 0)).getUTCDate()
  return new Date(Date.UTC(y, m - 1 + months, Math.min(d, lastDay))).toISOString().slice(0, 10)
}

/**
 * Whole days from today (where the unit is) to a date. Plain calendar
 * arithmetic, so a date that is today is 0 at any hour.
 * @param {string} iso - ISO 8601 date or datetime string.
 * @returns {number|null} Whole-day delta (negative if past), or null if empty/invalid.
 */
export function daysUntil(iso) {
  const ymd = localDateOf(iso)
  if (!ymd) return null
  return dayNumber(ymd) - dayNumber(todayLocal())
}

/** Days ahead within which a certification counts as expiring (the compliance dashboard's window). */
export const CERT_EXPIRING_DAYS = 90

/**
 * A certification's state as the matrix shows it: 'expired' once its
 * expiration date has passed, 'expiring' within CERT_EXPIRING_DAYS, otherwise
 * its stored status. Renewed and never-issued records keep their status, as
 * the compliance dashboard leaves them out.
 * @param {{status?: string, expiration_date?: string|null}} [cert]
 * @returns {string}
 */
export function certDisplayStatus(cert) {
  const status = cert?.status || 'not_started'
  if (!cert?.expiration_date || status === 'renewed' || status === 'not_issued') return status
  const days = daysUntil(cert.expiration_date)
  if (days == null) return status
  if (days < 0) return 'expired'
  if (days <= CERT_EXPIRING_DAYS) return 'expiring'
  return status
}

/**
 * Format an ISO datetime string to a localized date and time (e.g. "Mar 26, 2026, 3:45 PM").
 * Expects a `Z`-suffixed (UTC) ISO string for flight times; a naive (offset-less)
 * datetime is parsed as browser-local and then rendered in the configured zone,
 * which double-shifts if the two differ.
 * @param {string} iso - ISO 8601 datetime string.
 * @returns {string} Formatted datetime or em-dash if invalid/empty.
 */
export function formatDateTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return withZoneFallback(getDisplayTimezone(), tz =>
    d.toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: tz }))
}

/**
 * Fix two-digit year prefixes in date input values (e.g. "0026-12-12" -> "2026-12-12").
 * Assumes years 00-49 are 2000s and 50-99 are 1900s.
 * @param {string} value - Date string from an input element.
 * @returns {string} Corrected date string, or the original value if no fix needed.
 */
export function normalizeDateValue(value) {
  if (!value) return value
  // Handle dates like "0026-12-12" → "2026-12-12"
  const match = /^00(\d{2})-/.exec(value)
  if (match) {
    const yr = Number.parseInt(match[1], 10)
    const century = yr >= 50 ? '19' : '20'
    return value.replace(/^00\d{2}/, century + match[1])
  }
  return value
}

/**
 * Format an ISO datetime to a localized time-of-day in the configured zone.
 * @param {string} iso - ISO 8601 datetime string (UTC `Z` for flight times).
 * @returns {string} e.g. "11:26 AM", or em-dash if invalid/empty.
 */
export function formatTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return withZoneFallback(getDisplayTimezone(), tz =>
    d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: tz }))
}

/**
 * Convert a UTC ISO instant to a 'YYYY-MM-DDTHH:mm' wall value in `tz`,
 * suitable for a datetime-local input.
 * @param {string} iso - UTC ISO 8601 string.
 * @param {string} [tz] - IANA zone; defaults to the configured display zone.
 * @returns {string} datetime-local value, or '' if invalid/empty.
 */
export function utcIsoToZonedInput(iso, tz = getDisplayTimezone()) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return withZoneFallback(tz, zone => {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hour12: false,
    }).formatToParts(d)
    const g = t => parts.find(p => p.type === t).value
    let hh = g('hour'); if (hh === '24') hh = '00'
    return `${g('year')}-${g('month')}-${g('day')}T${hh}:${g('minute')}`
  })
}

/**
 * Convert a 'YYYY-MM-DDTHH:mm' wall value (interpreted in `tz`) to a UTC ISO
 * instant ending in 'Z'.
 * @param {string} wall - datetime-local value.
 * @param {string} [tz] - IANA zone; defaults to the configured display zone.
 * @returns {string|null} UTC ISO string, or null if empty.
 * @throws {Error} When `wall` is a time the clocks skip in `tz` (the hour lost
 *   to a daylight-saving change); the message says so, for the form to show.
 */
export function zonedInputToUtcIso(wall, tz = getDisplayTimezone()) {
  if (!wall) return null
  const toLocal = () => {
    const d = new Date(wall)
    return Number.isNaN(d.getTime()) ? null : d.toISOString().replace('.000Z', 'Z')
  }
  if (!tz) return toLocal()
  let utc
  try {
    const [datePart, timePart] = wall.split('T')
    const [y, mo, d] = datePart.split('-').map(Number)
    const [h, mi] = timePart.split(':').map(Number)
    const asUTC = Date.UTC(y, mo - 1, d, h, mi)
    const format = new Intl.DateTimeFormat('en-US', {
      timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
    })
    // The zone's offset from UTC at the moment `at`.
    const offsetAt = (at) => {
      const parts = format.formatToParts(new Date(at))
      const gp = t => Number(parts.find(p => p.type === t).value)
      let hh = gp('hour'); if (hh === 24) hh = 0
      return Date.UTC(gp('year'), gp('month') - 1, gp('day'), hh, gp('minute'), gp('second')) - at
    }
    // The offset at the wall time read as UTC can be the other side of a
    // daylight-saving change from the moment meant; take the offset again at
    // the first guess, so the moment is the one the zone shows as `wall`.
    const first = asUTC - offsetAt(asUTC)
    utc = new Date(asUTC - offsetAt(first)).toISOString().replace('.000Z', 'Z')
  } catch {
    // Invalid IANA zone name (e.g. from a raw API write bypassing the UI dropdowns).
    return toLocal()
  }
  // A wall time the clocks skip has no moment the zone shows it at: refuse it
  // rather than save the hour before or after.
  if (utcIsoToZonedInput(utc, tz) !== wall.slice(0, 16)) {
    throw new Error(`${wall.replace('T', ' ')} does not exist in ${tz} (the clocks skip it). Pick another time.`)
  }
  return utc
}

/**
 * zonedInputToUtcIso in the display zone, for a form field: an error names the
 * field, since a form can have more than one time.
 * @param {string} wall - datetime-local value.
 * @param {string} field - The field's visible label, e.g. 'Takeoff Time'.
 * @returns {string|null} UTC ISO string, or null if empty.
 * @throws {Error} As zonedInputToUtcIso, with the field's label in front.
 */
export function fieldToUtcIso(wall, field) {
  try {
    return zonedInputToUtcIso(wall)
  } catch (err) {
    throw new Error(`${field}: ${err.message}`)
  }
}

/**
 * Run `fn` over `items` one at a time, in order: each call starts when the
 * previous one has settled. For work the server must see sequentially, such
 * as imports that hold the sync lock or uploads reported as "n of m".
 * @param {Array} items
 * @param {(item: *, index: number) => Promise<*>} fn
 * @returns {Promise<void>} Rejects with the first error `fn` throws.
 */
export function inSequence(items, fn) {
  return items.reduce((prev, item, i) => prev.then(() => fn(item, i)), Promise.resolve())
}

/** The message after saving a flight. An edit that sent a reviewed flight back to
 *  the queue says so, since the flight stops counting toward flight requirements. */
export function flightSavedMessage(before, after) {
  const sentBack = before?.review_status === 'reviewed' && after?.review_status === 'needs_review'
  return sentBack
    ? 'Flight updated. It is back for review and does not count toward flight requirements until reviewed.'
    : 'Flight updated'
}

/**
 * The fields of an edit form whose value differs from what it was seeded with.
 * Compares as text, since a select or input turns 5 into "5".
 * @param {Object} initial - The form as first seeded.
 * @param {Object} current - The form as it is now.
 * @returns {Object} Only the changed fields, with their current values.
 */
export function changedFields(initial, current) {
  return Object.fromEntries(
    Object.entries(current).filter(([key, value]) => String(value) !== String(initial[key])),
  )
}

/**
 * Settle a form's empty values before a save: on an edit, a field the user
 * emptied becomes null (a PATCH then clears it); a field that was empty to
 * begin with, and every empty field on a create, is left out.
 * @param {Object} data - The form values to send (changed in place).
 * @param {Object|null} initial - The record being edited, or null on a create.
 * @returns {Object} data
 */
export function emptiedToNull(data, initial) {
  Object.keys(data).forEach(key => {
    if (data[key] !== '') return
    const stored = initial?.[key]
    if (initial && stored != null && stored !== '') data[key] = null
    else delete data[key]
  })
  return data
}

/** Open an input's picker (a datalist or date control) on focus. Chrome throws
 *  NotAllowedError when focus did not come from a user gesture (a scripted
 *  focus), which is harmless, so it is ignored. */
export function showPickerSafely(el) {
  try {
    el?.showPicker?.()
  } catch {
    // No user gesture: leave the picker closed.
  }
}

/** Collapse whitespace, trim and lowercase a vehicle model name, as the backend does before comparing. */
export function normalizeModel(name) {
  return String(name ?? '').split(/\s+/).filter(Boolean).join(' ').toLowerCase()
}
