import { useLayoutEffect } from 'react'

const FOCUSABLE = 'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'

// The open traps, newest last. Only the newest handles Tab, so a dialog
// opened over another (search over the photo viewer) keeps focus.
const openTraps = []

/**
 * Keep keyboard focus inside a dialog while it is open: Tab and Shift+Tab
 * wrap around inside `ref`, focus outside it moves in (to the first control,
 * unless something inside already has it), and on close focus goes back to
 * where it was before. A layout effect, so a caller that focuses a control
 * in its own layout effect calls this hook first and the opener is recorded
 * before that focus moves. With dialogs stacked, only the newest one traps.
 * @param {React.RefObject<HTMLElement>} ref - The dialog element.
 * @param {boolean} active - Whether the dialog is open.
 */
export function useFocusTrap(ref, active) {
  useLayoutEffect(() => {
    if (!active) return undefined
    const before = document.activeElement
    const entry = {}
    openTraps.push(entry)
    // Sorted into document order: not every DOM returns a selector list's
    // matches in that order.
    const focusable = () => (ref.current
      ? Array.from(ref.current.querySelectorAll(FOCUSABLE))
        .filter(el => !el.hidden && el.tabIndex >= 0)
        .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))
      : [])

    const onKey = (e) => {
      if (e.key !== 'Tab' || !ref.current || openTraps.at(-1) !== entry) return
      const items = focusable()
      if (items.length === 0) {
        e.preventDefault()
        return
      }
      const first = items[0]
      const last = items.at(-1)
      if (!ref.current.contains(document.activeElement)) {
        e.preventDefault()
        ;(e.shiftKey ? last : first).focus()
      } else if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', onKey)
    if (ref.current && !ref.current.contains(document.activeElement)) focusable()[0]?.focus()
    return () => {
      document.removeEventListener('keydown', onKey)
      openTraps.splice(openTraps.indexOf(entry), 1)
      if (before && typeof before.focus === 'function' && document.contains(before)) before.focus()
    }
  }, [ref, active])
}
