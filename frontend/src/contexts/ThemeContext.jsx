/**
 * Theme context for managing application color themes.
 * Persists the selected theme in localStorage and syncs with the user's backend profile.
 */
import { createContext, useContext, useState, useEffect, useMemo, useCallback } from 'react'
import { api } from '@/api/client'

const ThemeContext = createContext(null)

/** @type {Array<{id: string, name: string}>} Available application themes. */
export const THEMES = [
  { id: 'sandstone', name: 'Sandstone' },
  { id: 'white-sandstone', name: 'White Sandstone' },
  { id: 'carbon-amber', name: 'Carbon Amber' },
]

// What a new install shows before anyone picks their own. A per-viewer
// choice in localStorage overrides it; this is only the starting point.
export const DEFAULT_THEME = 'sandstone'

/** A known theme id, or the default for anything else (a removed theme). */
export function knownTheme(id) {
  return THEMES.some(t => t.id === id) ? id : DEFAULT_THEME
}

/**
 * Provides theme state and setter to the component tree.
 * Applies the theme as a data attribute on the document root element.
 * @param {Object} props
 * @param {React.ReactNode} props.children - Child components.
 * @returns {JSX.Element}
 */
export function ThemeProvider({ children }) {
  const [currentTheme, setCurrentTheme] = useState(() => {
    return knownTheme(localStorage.getItem('theme'))
  })

  useEffect(() => {
    document.documentElement.dataset.theme = currentTheme
    localStorage.setItem('theme', currentTheme)
  }, [currentTheme])

  /**
   * Update the active theme locally and persist to the backend.
   * @param {string} newTheme - Theme ID to activate.
   */
  const setTheme = useCallback(async (newTheme) => {
    setCurrentTheme(knownTheme(newTheme))
    try {
      await api.patch('/auth/me', { theme: knownTheme(newTheme) })
    } catch {
      // User might not be logged in yet
    }
  }, [])

  /** Show the signed-in user's saved theme, without saving it again. */
  const applySavedTheme = useCallback((saved) => {
    if (saved) setCurrentTheme(knownTheme(saved))
  }, [])

  const contextValue = useMemo(() => ({ theme: currentTheme, setTheme, applySavedTheme }),
    [currentTheme, setTheme, applySavedTheme])

  return (
    <ThemeContext.Provider value={contextValue}>
      {children}
    </ThemeContext.Provider>
  )
}

/**
 * Hook to access the current theme and theme setter.
 * Must be used within a ThemeProvider.
 * @returns {{ theme: string, setTheme: Function, applySavedTheme: Function }}
 */
export function useTheme() {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used within ThemeProvider')
  return ctx
}
