/**
 * Top navigation bar displaying the current page title and a theme selector dropdown.
 */
import { useTheme, THEMES } from '@/contexts/ThemeContext'
import { Palette, Search } from 'lucide-react'
import { useState, useRef, useEffect } from 'react'

/** Cross-platform shortcut hint (⌘K on Mac, Ctrl K elsewhere). */
const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const openPalette = () => globalThis.dispatchEvent(new CustomEvent('open-command-palette'))

/**
 * Sticky top bar with page title and theme picker dropdown.
 * Closes the dropdown when clicking outside via a mousedown listener.
 * @param {Object} props
 * @param {string} props.title - Page title to display.
 */
export function TopBar({ title }) {
  const { theme, setTheme } = useTheme()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const triggerRef = useRef(null)

  const currentName = THEMES.find(t => t.id === theme)?.name

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      // Escape from inside the open menu gives focus back to its button, so a
      // keyboard user is not left on a control that just disappeared.
      const fromMenu = ref.current?.contains(document.activeElement) && document.activeElement !== triggerRef.current
      setOpen(false)
      if (fromMenu) triggerRef.current?.focus()
    }
    document.addEventListener('mousedown', handler)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', handler)
      document.removeEventListener('keydown', onKey)
    }
  }, [])

  return (
    <header className="h-16 border-b border-border bg-sidebar flex items-center justify-between gap-4 px-6">
      <h1 className="text-lg font-semibold text-foreground shrink-0">{title}</h1>

      <button
        onClick={openPalette}
        className="group flex items-center gap-2 flex-1 max-w-md px-3 py-1.5 rounded-lg bg-secondary/60 border border-border text-sm text-muted-foreground hover:bg-secondary hover:text-foreground transition-colors"
        aria-label="Open search"
      >
        <Search className="w-4 h-4" aria-hidden="true" />
        <span className="flex-1 text-left truncate">Search pilots, vehicles, flights…</span>
        <kbd className="hidden sm:inline text-[10px] border border-border rounded px-1.5 py-0.5 bg-background/50">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
      </button>

      <div className="relative shrink-0" ref={ref}>
        <button
          ref={triggerRef}
          type="button"
          onClick={() => setOpen(!open)}
          aria-haspopup="true"
          aria-expanded={open}
          aria-controls="theme-menu"
          aria-label={`Theme: ${currentName}`}
          className="flex items-center gap-2 px-3 py-1.5 min-h-[24px] rounded-lg text-sm text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
        >
          <Palette className="w-4 h-4" aria-hidden="true" />
          <span className="hidden sm:inline">{currentName}</span>
        </button>

        {open && (
          <ul id="theme-menu" aria-label="Themes" className="absolute right-0 top-full mt-1 w-44 bg-popover border border-border rounded-lg shadow-lg py-1 z-50">
            {THEMES.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => { setTheme(t.id); setOpen(false); triggerRef.current?.focus() }}
                  aria-pressed={theme === t.id}
                  className={`w-full text-left px-3 py-2 text-sm transition-colors ${
                    theme === t.id
                      ? 'text-foreground font-semibold bg-accent'
                      : 'text-popover-foreground hover:bg-accent'
                  }`}
                >
                  {t.name}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </header>
  )
}
