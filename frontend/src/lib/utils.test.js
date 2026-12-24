import { describe, it, expect, afterEach, vi } from 'vitest'
import { changedFields,
  showPickerSafely,
  cn,
  inSequence,
  formatDuration,
  formatDistance,
  roundCoord,
  formatHours,
  metersToFeet,
  mpsToMph,
  formatDate,
  daysUntil,
  formatDateTime,
  normalizeDateValue,
  setDisplayTimezone,
  formatTime,
  utcIsoToZonedInput,
  zonedInputToUtcIso,
  fieldToUtcIso,
  TIMEZONES,
  todayLocal,
  localDateOf,
  addDays,
  addMonths,
  certDisplayStatus,
} from '@/lib/utils'

describe('cn', () => {
  it('merges multiple class strings', () => {
    expect(cn('px-2', 'py-1')).toBe('px-2 py-1')
  })

  it('resolves conflicting tailwind classes to the last one', () => {
    expect(cn('px-2', 'px-4')).toBe('px-4')
  })

  it('applies conditional classes from objects', () => {
    expect(cn('base', { active: true, hidden: false })).toBe('base active')
  })
})

describe('roundCoord', () => {
  it('strips float noise to 7 decimals', () => {
    expect(roundCoord(45.123456799999997)).toBe(45.1234568)
    expect(roundCoord(-100.98765430000001)).toBe(-100.9876543)
  })
  it('keeps null and undefined as null', () => {
    expect(roundCoord(null)).toBeNull()
    expect(roundCoord(undefined)).toBeNull()
  })
})

describe('formatDistance', () => {
  it('returns em-dash for null/undefined', () => {
    expect(formatDistance(null)).toBe('—')
    expect(formatDistance(undefined)).toBe('—')
  })

  it('shows whole metres under 999.5 m', () => {
    expect(formatDistance(0)).toBe('0 m')
    expect(formatDistance(640.4)).toBe('640 m')
  })

  it('shows kilometres with one decimal from 999.5 m', () => {
    expect(formatDistance(999.6)).toBe('1.0 km')
    expect(formatDistance(1234)).toBe('1.2 km')
    expect(formatDistance(7900)).toBe('7.9 km')
  })
})

describe('formatDuration', () => {
  it('formats hours and minutes when over an hour', () => {
    expect(formatDuration(2 * 3600 + 15 * 60)).toBe('2h 15m')
  })

  it('formats minutes and seconds when under an hour', () => {
    expect(formatDuration(5 * 60 + 30)).toBe('5m 30s')
  })

  it('returns em-dash for zero', () => {
    expect(formatDuration(0)).toBe('—')
  })

  it('returns em-dash for null/undefined', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(undefined)).toBe('—')
  })
})

describe('formatHours', () => {
  it('converts seconds to one-decimal hours', () => {
    expect(formatHours(9000)).toBe('2.5')
  })

  it('returns "0.0" for zero/falsy', () => {
    expect(formatHours(0)).toBe('0.0')
    expect(formatHours(null)).toBe('0.0')
    expect(formatHours(undefined)).toBe('0.0')
  })
})

describe('metersToFeet', () => {
  it('converts 1 meter to 3 feet (rounded)', () => {
    expect(metersToFeet(1)).toBe(3)
  })

  it('converts 100 meters rounded to nearest integer', () => {
    expect(metersToFeet(100)).toBe(328)
  })

  it('returns 0 for zero meters', () => {
    expect(metersToFeet(0)).toBe(0)
  })

  it('returns null for null/undefined', () => {
    expect(metersToFeet(null)).toBeNull()
    expect(metersToFeet(undefined)).toBeNull()
  })
})

describe('mpsToMph', () => {
  it('converts 10 m/s to mph rounded to one decimal', () => {
    expect(mpsToMph(10)).toBe(22.4)
  })

  it('returns 0 for zero', () => {
    expect(mpsToMph(0)).toBe(0)
  })

  it('returns null for null/undefined', () => {
    expect(mpsToMph(null)).toBeNull()
    expect(mpsToMph(undefined)).toBeNull()
  })
})

describe('formatDate', () => {
  it('formats a date-only ISO string without timezone shift', () => {
    expect(formatDate('2026-03-26')).toBe('Mar 26, 2026')
  })

  it('formats a full datetime ISO string', () => {
    expect(formatDate('2026-03-26T15:45:00')).toBe('Mar 26, 2026')
  })

  it('returns em-dash for null/empty', () => {
    expect(formatDate(null)).toBe('—')
    expect(formatDate('')).toBe('—')
    expect(formatDate(undefined)).toBe('—')
  })

  it('returns em-dash for an invalid date string', () => {
    expect(formatDate('not-a-date')).toBe('—')
  })
})

describe('daysUntil', () => {
  function isoOffsetFromToday(days) {
    const d = new Date()
    d.setHours(0, 0, 0, 0)
    d.setDate(d.getDate() + days)
    const yr = d.getFullYear()
    const mo = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    return `${yr}-${mo}-${day}`
  }

  it('returns 0 for today', () => {
    expect(daysUntil(isoOffsetFromToday(0))).toBe(0)
  })

  it('returns positive for a future date', () => {
    expect(daysUntil(isoOffsetFromToday(5))).toBe(5)
  })

  it('returns negative for a past date', () => {
    expect(daysUntil(isoOffsetFromToday(-3))).toBe(-3)
  })

  it('returns null for null/empty', () => {
    expect(daysUntil(null)).toBeNull()
    expect(daysUntil('')).toBeNull()
  })

  it('returns null for an invalid date string', () => {
    expect(daysUntil('not-a-date')).toBeNull()
  })
})

describe('formatDateTime', () => {
  it('formats a datetime ISO string with date and time', () => {
    expect(formatDateTime('2026-03-26T15:45:00')).toBe('Mar 26, 2026, 3:45 PM')
  })

  it('returns em-dash for null/empty', () => {
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('')).toBe('—')
  })

  it('returns em-dash for an invalid date string', () => {
    expect(formatDateTime('not-a-date')).toBe('—')
  })
})

describe('normalizeDateValue', () => {
  it('fixes 00xx years below 50 to 20xx', () => {
    expect(normalizeDateValue('0026-12-12')).toBe('2026-12-12')
  })

  it('fixes 00xx years 50 and above to 19xx', () => {
    expect(normalizeDateValue('0099-01-01')).toBe('1999-01-01')
  })

  it('leaves a normal four-digit year unchanged', () => {
    expect(normalizeDateValue('2026-12-12')).toBe('2026-12-12')
  })

  it('returns falsy input unchanged', () => {
    expect(normalizeDateValue('')).toBe('')
    expect(normalizeDateValue(null)).toBeNull()
    expect(normalizeDateValue(undefined)).toBeUndefined()
  })
})

describe('timezone-aware formatting (America/Chicago)', () => {
  afterEach(() => setDisplayTimezone(null))

  it('formatDateTime converts a UTC Z instant to the configured zone', () => {
    setDisplayTimezone('America/Chicago')
    // 16:26 UTC on 2026-06-24 is 11:26 CDT (UTC-5).
    expect(formatDateTime('2026-06-24T16:26:00Z')).toBe('Jun 24, 2026, 11:26 AM')
  })

  it('formatTime converts a UTC Z instant to the configured zone', () => {
    setDisplayTimezone('America/Chicago')
    expect(formatTime('2026-06-24T16:26:00Z')).toBe('11:26 AM')
    expect(formatTime(null)).toBe('—')
  })

  it('utcIsoToZonedInput yields a datetime-local wall value in the zone', () => {
    expect(utcIsoToZonedInput('2026-06-24T16:26:00Z', 'America/Chicago')).toBe('2026-06-24T11:26')
  })

  it('zonedInputToUtcIso uses the offset in force after a daylight-saving change', () => {
    // 03:30 on the spring change day in New York is EDT (UTC-4), not EST.
    expect(zonedInputToUtcIso('2026-03-08T03:30', 'America/New_York')).toBe('2026-03-08T07:30:00Z')
    // In autumn, 23:30 the evening before the change is still EDT.
    expect(zonedInputToUtcIso('2026-10-31T23:30', 'America/New_York')).toBe('2026-11-01T03:30:00Z')
    expect(zonedInputToUtcIso('2026-11-01T12:00', 'America/New_York')).toBe('2026-11-01T17:00:00Z')
  })

  it('zonedInputToUtcIso refuses a wall time the clocks skip', () => {
    expect(() => zonedInputToUtcIso('2026-03-08T02:30', 'America/Chicago')).toThrow(/does not exist in America\/Chicago/)
    // The hour after the gap still converts.
    expect(zonedInputToUtcIso('2026-03-08T03:30', 'America/Chicago')).toBe('2026-03-08T08:30:00Z')
  })

  it('fieldToUtcIso names the field when the time is skipped', () => {
    setDisplayTimezone('America/Chicago')
    expect(() => fieldToUtcIso('2026-03-08T02:30', 'Landing Time'))
      .toThrow('Landing Time: 2026-03-08 02:30 does not exist in America/Chicago (the clocks skip it). Pick another time.')
    expect(fieldToUtcIso('2026-03-08T03:30', 'Landing Time')).toBe('2026-03-08T08:30:00Z')
    expect(fieldToUtcIso('', 'Landing Time')).toBeNull()
  })

  it('zonedInputToUtcIso round-trips a zoned wall value back to UTC Z', () => {
    expect(zonedInputToUtcIso('2026-06-24T11:26', 'America/Chicago')).toBe('2026-06-24T16:26:00Z')
  })

  it('exposes America/Chicago in the TIMEZONES list', () => {
    expect(TIMEZONES).toContain('America/Chicago')
  })
})

describe('invalid configured timezone falls back to browser-local', () => {
  afterEach(() => setDisplayTimezone(null))

  it('formatDateTime does not throw and returns a non-empty string', () => {
    setDisplayTimezone('Not/AZone')
    expect(() => formatDateTime('2026-06-24T16:26:00Z')).not.toThrow()
    expect(formatDateTime('2026-06-24T16:26:00Z')).not.toBe('')
  })

  it('formatTime does not throw and returns a non-empty string', () => {
    setDisplayTimezone('Not/AZone')
    expect(() => formatTime('2026-06-24T16:26:00Z')).not.toThrow()
    expect(formatTime('2026-06-24T16:26:00Z')).not.toBe('')
  })

  it('utcIsoToZonedInput does not throw and returns a wall value', () => {
    setDisplayTimezone('Not/AZone')
    expect(() => utcIsoToZonedInput('2026-06-24T16:26:00Z')).not.toThrow()
    expect(utcIsoToZonedInput('2026-06-24T16:26:00Z')).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
  })

  it('zonedInputToUtcIso does not throw and returns a valid UTC Z instant', () => {
    setDisplayTimezone('Not/AZone')
    expect(() => zonedInputToUtcIso('2026-06-24T11:26')).not.toThrow()
    expect(zonedInputToUtcIso('2026-06-24T11:26')).toMatch(/Z$/)
  })
})

describe('calendar dates', () => {
  afterEach(() => {
    setDisplayTimezone(null)
    vi.useRealTimers()
  })

  it('takes today from the unit timezone, not UTC', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-01-01T03:30:00Z'))  // 21:30 Dec 31 in Chicago
    setDisplayTimezone('America/Chicago')
    expect(todayLocal()).toBe('2025-12-31')
    setDisplayTimezone('UTC')
    expect(todayLocal()).toBe('2026-01-01')
  })

  it('reads a date-only value as that calendar day', () => {
    setDisplayTimezone('America/Chicago')
    expect(localDateOf('2026-01-01')).toBe('2026-01-01')
    expect(localDateOf('2026-01-01T03:30:00Z')).toBe('2025-12-31')
    expect(localDateOf('nonsense')).toBeNull()
    expect(localDateOf(null)).toBeNull()
  })

  it('adds days and months without drifting across DST or month ends', () => {
    expect(addDays('2026-03-07', 1)).toBe('2026-03-08')
    expect(addDays('2026-01-01', -1)).toBe('2025-12-31')
    expect(addMonths('2026-01-10', 6)).toBe('2026-07-10')
    expect(addMonths('2026-01-31', 1)).toBe('2026-02-28')
    expect(addMonths('2028-02-29', 12)).toBe('2029-02-28')
  })

  it('counts a date due today as 0 at any hour', () => {
    vi.useFakeTimers()
    setDisplayTimezone('America/Chicago')
    vi.setSystemTime(new Date('2026-06-10T04:59:00Z'))  // 23:59 June 9 local
    expect(daysUntil('2026-06-09')).toBe(0)
    expect(daysUntil('2026-06-08')).toBe(-1)
    vi.setSystemTime(new Date('2026-06-10T05:01:00Z'))  // 00:01 June 10 local
    expect(daysUntil('2026-06-10')).toBe(0)
  })
})

describe('inSequence', () => {
  it('runs each call after the previous one has finished, in order', async () => {
    const log = []
    await inSequence([30, 0, 10], (ms, i) => new Promise(resolve => setTimeout(() => { log.push(i); resolve() }, ms)))
    expect(log).toEqual([0, 1, 2])
  })

  it('stops at the first failure', async () => {
    const seen = []
    await expect(inSequence([1, 2, 3], async n => { seen.push(n); if (n === 2) throw new Error('boom') }))
      .rejects.toThrow('boom')
    expect(seen).toEqual([1, 2])
  })
})

describe('changedFields', () => {
  it('keeps only changed fields and compares as text', () => {
    expect(changedFields({ a: 5, b: 'x', c: true }, { a: '5', b: 'y', c: true })).toEqual({ b: 'y' })
    expect(changedFields({ a: '' }, { a: '' })).toEqual({})
  })
})

describe('certDisplayStatus', () => {
  it('shows a passed expiry as expired and one inside 90 days as expiring', () => {
    const today = todayLocal()
    expect(certDisplayStatus({ status: 'complete', expiration_date: '2020-01-01' })).toBe('expired')
    expect(certDisplayStatus({ status: 'complete', expiration_date: addDays(today, 0) })).toBe('expiring')
    expect(certDisplayStatus({ status: 'active', expiration_date: addDays(today, 90) })).toBe('expiring')
    expect(certDisplayStatus({ status: 'active', expiration_date: addDays(today, 91) })).toBe('active')
    expect(certDisplayStatus({ status: 'pending', expiration_date: null })).toBe('pending')
  })

  it('keeps the stored status of renewed and never-issued records, and not_started for a blank cell', () => {
    expect(certDisplayStatus({ status: 'renewed', expiration_date: '2020-01-01' })).toBe('renewed')
    expect(certDisplayStatus({ status: 'not_issued', expiration_date: '2020-01-01' })).toBe('not_issued')
    expect(certDisplayStatus({ id: null, status: 'not_started', expiration_date: null })).toBe('not_started')
    expect(certDisplayStatus(undefined)).toBe('not_started')
  })
})

describe('showPickerSafely', () => {
  it('swallows the error showPicker throws without a user gesture', () => {
    const el = { showPicker: () => { throw new DOMException('needs a gesture', 'NotAllowedError') } }
    expect(() => showPickerSafely(el)).not.toThrow()
  })

  it('opens the picker when allowed and ignores inputs without one', () => {
    const el = { showPicker: vi.fn() }
    showPickerSafely(el)
    expect(el.showPicker).toHaveBeenCalledOnce()
    expect(() => showPickerSafely({})).not.toThrow()
  })
})
