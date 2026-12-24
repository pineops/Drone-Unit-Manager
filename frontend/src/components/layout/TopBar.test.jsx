import { describe, it, expect, beforeEach, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import { TopBar } from './TopBar'

// Changing the theme PATCHes /api/auth/me; mock it so the click does not hit
// an unhandled request.
beforeEach(() => {
  server.use(http.patch('/api/auth/me', () => HttpResponse.json({ ok: true })))
})

describe('TopBar', () => {
  it('Escape from inside the theme menu gives focus back to its button', async () => {
    const { user } = renderWithProviders(<TopBar title="Dashboard" />)
    const trigger = screen.getByRole('button', { name: 'Theme: Sandstone' })
    await user.click(trigger)
    await user.tab()
    expect(screen.getByRole('list', { name: 'Themes' })).toContainElement(document.activeElement)

    await user.keyboard('{Escape}')

    expect(screen.queryByRole('list', { name: 'Themes' })).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  it('renders the page title', () => {
    renderWithProviders(<TopBar title="Fleet Management" />)
    expect(screen.getByRole('heading', { name: 'Fleet Management' })).toBeInTheDocument()
  })

  it('the search button dispatches the open-command-palette event', async () => {
    const onOpen = vi.fn()
    globalThis.addEventListener('open-command-palette', onOpen)
    try {
      const { user } = renderWithProviders(<TopBar title="Dashboard" />)
      await user.click(screen.getByRole('button', { name: 'Open search' }))
      expect(onOpen).toHaveBeenCalledTimes(1)
    } finally {
      globalThis.removeEventListener('open-command-palette', onOpen)
    }
  })

  it('opens the theme menu and switches the active theme', async () => {
    const { user } = renderWithProviders(<TopBar title="Dashboard" />)

    // Default theme is "Sandstone"; the trigger names it.
    const trigger = screen.getByRole('button', { name: 'Theme: Sandstone' })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    await user.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')

    // The three themes appear; the current one is marked pressed.
    expect(screen.getByRole('button', { name: 'Sandstone', pressed: true })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Carbon Amber' }))

    // Selecting a theme persists it and updates the document attribute.
    expect(localStorage.getItem('theme')).toBe('carbon-amber')
    expect(document.documentElement.dataset.theme).toBe('carbon-amber')
    expect(screen.getByRole('button', { name: 'Theme: Carbon Amber' })).toBeInTheDocument()
  })

  it('offers exactly the three themes and closes on Escape', async () => {
    const { user } = renderWithProviders(<TopBar title="Dashboard" />)
    await user.click(screen.getByRole('button', { name: 'Theme: Sandstone' }))
    const menu = screen.getByRole('list', { name: 'Themes' })
    expect(within(menu).getAllByRole('button').map(b => b.textContent))
      .toEqual(['Sandstone', 'White Sandstone', 'Carbon Amber'])

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('list', { name: 'Themes' })).not.toBeInTheDocument()
  })
})
