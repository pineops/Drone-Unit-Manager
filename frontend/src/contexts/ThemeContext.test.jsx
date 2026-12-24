import { describe, it, expect, afterEach, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { ThemeProvider, useTheme, THEMES } from '@/contexts/ThemeContext'

afterEach(() => {
  // The provider writes data-theme on the root; reset it so later suites that
  // inspect the document start clean.
  delete document.documentElement.dataset.theme
})

function renderTheme() {
  return renderHook(() => useTheme(), { wrapper: ThemeProvider })
}

describe('useTheme guard', () => {
  it('throws when called outside a ThemeProvider', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    expect(() => renderHook(() => useTheme())).toThrow(
      'useTheme must be used within ThemeProvider',
    )
    spy.mockRestore()
  })
})

describe('default theme', () => {
  it('defaults to "sandstone" when nothing is stored', () => {
    const { result } = renderTheme()
    expect(result.current.theme).toBe('sandstone')
  })

  it('initializes from localStorage when a theme is stored', () => {
    localStorage.setItem('theme', 'carbon-amber')
    const { result } = renderTheme()
    expect(result.current.theme).toBe('carbon-amber')
  })

  it('moves a removed theme stored in localStorage to sandstone', () => {
    localStorage.setItem('theme', 'glass')
    const { result } = renderTheme()
    expect(result.current.theme).toBe('sandstone')
  })

  it('applies the theme to the document root and persists it on mount', () => {
    renderTheme()
    expect(document.documentElement.dataset.theme).toBe('sandstone')
    expect(localStorage.getItem('theme')).toBe('sandstone')
  })
})

describe('setTheme', () => {
  it('updates the value, the document attribute, and localStorage', async () => {
    server.use(http.patch('/api/auth/me', () => HttpResponse.json({})))
    const { result } = renderTheme()

    await act(async () => {
      await result.current.setTheme('white-sandstone')
    })

    expect(result.current.theme).toBe('white-sandstone')
    expect(document.documentElement.dataset.theme).toBe('white-sandstone')
    expect(localStorage.getItem('theme')).toBe('white-sandstone')
  })

  it('PATCHes /api/auth/me with the new theme', async () => {
    let body = null
    server.use(http.patch('/api/auth/me', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({})
    }))
    const { result } = renderTheme()

    await act(async () => {
      await result.current.setTheme('carbon-amber')
    })

    expect(body).toEqual({ theme: 'carbon-amber' })
  })

  it('still updates the theme when the PATCH fails (not logged in)', async () => {
    // The source swallows PATCH errors so a logged-out user can still theme.
    server.use(http.patch('/api/auth/me', () => new HttpResponse(null, { status: 401 })))
    const { result } = renderTheme()

    await act(async () => {
      await result.current.setTheme('carbon-amber')
    })

    expect(result.current.theme).toBe('carbon-amber')
    expect(localStorage.getItem('theme')).toBe('carbon-amber')
  })
})


describe('applySavedTheme', () => {
  it('shows the saved theme without saving it again', async () => {
    let patched = false
    server.use(http.patch('/api/auth/me', () => { patched = true; return HttpResponse.json({}) }))
    const { result } = renderTheme()

    act(() => result.current.applySavedTheme('carbon-amber'))

    expect(result.current.theme).toBe('carbon-amber')
    expect(patched).toBe(false)
  })

  it('ignores an older profile answer that arrives after a new pick', async () => {
    server.use(http.patch('/api/auth/me', () => HttpResponse.json({})))
    const { result } = renderTheme()
    act(() => result.current.applySavedTheme('white-sandstone'))

    await act(async () => { await result.current.setTheme('carbon-amber') })
    // A profile reload sent before the pick answers after it.
    act(() => result.current.applySavedTheme('sandstone'))
    expect(result.current.theme).toBe('carbon-amber')

    // Once the profile shows the pick, later changes from elsewhere show again.
    act(() => result.current.applySavedTheme('carbon-amber'))
    act(() => result.current.applySavedTheme('white-sandstone'))
    expect(result.current.theme).toBe('white-sandstone')
  })

  it('shows the saved theme again after a pick fails to save', async () => {
    server.use(http.patch('/api/auth/me', () => new HttpResponse(null, { status: 500 })))
    const { result } = renderTheme()
    act(() => result.current.applySavedTheme('sandstone'))

    await act(async () => { await result.current.setTheme('carbon-amber') })
    // The pick never reached the profile; a change made elsewhere shows.
    act(() => result.current.applySavedTheme('white-sandstone'))

    expect(result.current.theme).toBe('white-sandstone')
  })

  it('shows the profile again after picking back the theme it already has', async () => {
    server.use(http.patch('/api/auth/me', () => HttpResponse.json({})))
    const { result } = renderTheme()
    act(() => result.current.applySavedTheme('sandstone'))

    await act(async () => { await result.current.setTheme('sandstone') })
    act(() => result.current.applySavedTheme('carbon-amber'))

    expect(result.current.theme).toBe('carbon-amber')
  })

  it('does not hold back another account\'s saved theme after a pick and sign-out', async () => {
    server.use(http.patch('/api/auth/me', () => HttpResponse.json({})))
    const { result } = renderTheme()
    act(() => result.current.applySavedTheme('sandstone', 1))
    await act(async () => { await result.current.setTheme('carbon-amber') })

    act(() => result.current.applySavedTheme(undefined, null))
    act(() => result.current.applySavedTheme('white-sandstone', 2))

    expect(result.current.theme).toBe('white-sandstone')
  })

  it('shows sandstone for a saved theme that was removed', () => {
    localStorage.setItem('theme', 'carbon-amber')
    const { result } = renderTheme()
    act(() => result.current.applySavedTheme('high-contrast'))
    expect(result.current.theme).toBe('sandstone')
  })
})

/** Read the stylesheet that defines the themes, for structural assertions. */
async function readIndexCss() {
  // Vitest runs from the frontend package root, and import.meta.url is not a
  // file URL after transform, so resolve from cwd instead.
  const { readFile } = await import('node:fs/promises')
  return readFile('src/index.css', 'utf8')
}

/** A theme's CSS block, as a lookup of its #rrggbb custom properties. */
function themeTokens(css, id) {
  // Plain string scanning rather than a built regex: in a template literal
  // "\[" collapses to "[", which silently turns the selector into a
  // character class and matches nothing.
  // "] {" so the dark custom-variant line, which also names carbon-amber, is skipped.
  const at = css.indexOf(`[data-theme="${id}"] {`)
  expect(at, `no CSS block for "${id}"`).toBeGreaterThan(-1)
  const open = css.indexOf('{', at)
  const body = css.slice(open + 1, css.indexOf('}', open))
  return (name) => {
    const line = body.split('\n').find(l => l.trim().startsWith(`--${name}:`))
    const m = line && /(#[0-9a-fA-F]{6})/.exec(line)
    return m ? m[1] : null
  }
}

/** Relative luminance of a #rrggbb colour. */
function luminance(hex) {
  const h = hex.replace('#', '')
  const [r, g, b] = [0, 2, 4].map(i => Number.parseInt(h.slice(i, i + 2), 16))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

describe('THEMES export', () => {
  it('lists the three available theme ids', () => {
    expect(THEMES.map(t => t.id)).toEqual(['sandstone', 'white-sandstone', 'carbon-amber'])
  })

  it('every registered theme has a stylesheet block behind it', async () => {
    // A theme in the picker with no CSS silently falls back to the dark
    // defaults, which looks like the picker being broken.
    const css = await readIndexCss()
    for (const { id } of THEMES) {
      const declared = css.includes(`[data-theme="${id}"]`)
      expect(declared, `no CSS block for theme "${id}"`).toBe(true)
    }
  })

  it('sets the default border color in the base layer, so border classes win', async () => {
    // Unlayered, `* { border-color }` beat every border color class:
    // border-primary and border-red-500 all drew the plain border.
    const css = await readIndexCss()
    const unlayered = css.slice(css.indexOf('/* Interactive feel */'))
    expect(unlayered.slice(0, unlayered.indexOf('}'))).not.toContain('border-color:')
    expect(css).toMatch(/@layer base \{\s*\* \{\s*border-color: var\(--border-color\);/)
  })

  it('keeps the sidebar visibly distinct from the working area', async () => {
    // The complaint that started this: nearly every theme had a sidebar within
    // a few luminance points of the background, so chrome and content read as
    // one flat surface. Under ~8 is not perceptible on a normal display.
    //
    const css = await readIndexCss()

    const tooFlat = []
    for (const { id } of THEMES) {
      const pick = themeTokens(css, id)
      const sidebar = pick('sidebar')
      const bg = pick('bg')
      if (!sidebar || !bg) continue
      const delta = Math.abs(luminance(bg) - luminance(sidebar))
      if (delta < 8) tooFlat.push(`${id} (${delta.toFixed(1)})`)
    }

    expect(tooFlat, `themes whose chrome is indistinguishable: ${tooFlat.join(', ')}`).toEqual([])
  })
})

/** WCAG relative luminance of a #rrggbb colour. */
function wcagLuminance(hex) {
  const [r, g, b] = [1, 3, 5].map(i => Number.parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** WCAG contrast ratio between two #rrggbb colours. */
function contrast(a, b) {
  const [hi, lo] = [wcagLuminance(a), wcagLuminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** `fg` laid over `bg` at `alpha`, as #rrggbb (the status chips' tinted fill). */
function tint(fg, alpha, bg) {
  const channel = (hex, i) => Number.parseInt(hex.slice(i, i + 2), 16)
  return '#' + [1, 3, 5].map(i => Math.round(alpha * channel(fg, i) + (1 - alpha) * channel(bg, i))
    .toString(16).padStart(2, '0')).join('')
}

describe('theme contrast (WCAG 2.2 AA, 4.5:1 for text)', () => {
  // [text token, surface token]: every pairing the components put text on.
  const PAIRS = [
    ['fg', 'bg'], ['card-fg', 'card'], ['popover-fg', 'popover'], ['sidebar-fg', 'sidebar'],
    ['sidebar-fg', 'sidebar-accent'], ['accent-fg', 'accent'], ['secondary-fg', 'secondary'],
    ['muted-fg', 'bg'], ['muted-fg', 'card'], ['muted-fg', 'muted'], ['muted-fg', 'sidebar'],
    ['muted-fg', 'accent'], ['primary', 'bg'], ['primary', 'card'], ['primary-fg', 'primary'],
    ['destructive', 'card'], ['destructive-fg', 'destructive'],
    ...['success', 'warning', 'info', 'danger'].flatMap(s => [[s, 'bg'], [s, 'card']]),
  ]

  for (const { id } of THEMES) {
    it(`${id} passes AA for every text pairing`, async () => {
      const pick = themeTokens(await readIndexCss(), id)
      const failing = []
      for (const [text, surface] of PAIRS) {
        const ratio = contrast(pick(text), pick(surface))
        if (ratio < 4.5) failing.push(`${text} on ${surface} ${ratio.toFixed(2)}`)
      }
      for (const status of ['success', 'warning', 'info', 'danger']) {
        // Status text on its own chip: the -bg token is the status colour at 16%.
        // 4.6, not 4.5: the browser blends the 16% fill with its own rounding,
        // and 4.52 here measured 4.497 on screen.
        const ratio = contrast(pick(status), tint(pick(status), 0.16, pick('card')))
        if (ratio < 4.6) failing.push(`${status} on its chip ${ratio.toFixed(2)}`)
      }
      // The current page in the sidebar: its label on the 10% primary tint.
      const current = tint(pick('primary'), 0.1, pick('sidebar'))
      const label = contrast(pick('sidebar-fg'), current)
      if (label < 4.5) failing.push(`sidebar-fg on the current-page tint ${label.toFixed(2)}`)
      expect(failing).toEqual([])
    })

    it(`${id} gives form fields and the current-page marker 3:1 (WCAG 1.4.11)`, async () => {
      const pick = themeTokens(await readIndexCss(), id)
      const failing = []
      for (const surface of ['bg', 'card', 'popover', 'secondary']) {
        const ratio = contrast(pick('input'), pick(surface))
        if (ratio < 3) failing.push(`field border on ${surface} ${ratio.toFixed(2)}`)
      }
      const marker = contrast(pick('primary'), tint(pick('primary'), 0.1, pick('sidebar')))
      if (marker < 3) failing.push(`current-page icon and edge ${marker.toFixed(2)}`)
      expect(failing).toEqual([])
    })
  }
})
