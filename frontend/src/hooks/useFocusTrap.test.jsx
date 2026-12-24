import { describe, it, expect } from 'vitest'
import { useRef, useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useFocusTrap } from './useFocusTrap'

function Dialog({ onClose }) {
  const ref = useRef(null)
  useFocusTrap(ref, true)
  return (
    <div ref={ref} role="dialog" aria-modal="true" aria-label="Test">
      <button type="button" tabIndex={-1}>Backdrop</button>
      <button type="button">First</button>
      <button type="button" onClick={onClose}>Last</button>
    </div>
  )
}

function Page() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <button type="button">Behind</button>
      {open && <Dialog onClose={() => setOpen(false)} />}
    </>
  )
}

describe('useFocusTrap', () => {
  it('moves focus in, keeps Tab inside, and gives focus back on close', async () => {
    const user = userEvent.setup()
    render(<Page />)
    const opener = screen.getByRole('button', { name: 'Open' })
    await user.click(opener)
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()

    await user.tab()
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'First' })).toHaveFocus()
    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus()

    await user.keyboard('{Enter}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  it('lets only the newest of two stacked dialogs trap Tab', async () => {
    function Named({ name }) {
      const ref = useRef(null)
      useFocusTrap(ref, true)
      return (
        <div ref={ref} role="dialog" aria-label={name}>
          <button type="button">{name} one</button>
          <button type="button">{name} two</button>
        </div>
      )
    }
    function Stacked() {
      const [top, setTop] = useState(false)
      return (
        <>
          <Named name="Under" />
          <button type="button" onClick={() => setTop(true)}>Open top</button>
          {top && <Named name="Top" />}
        </>
      )
    }
    const user = userEvent.setup()
    render(<Stacked />)
    await user.click(screen.getByRole('button', { name: 'Open top' }))
    expect(screen.getByRole('button', { name: 'Top one' })).toHaveFocus()

    await user.tab()
    expect(screen.getByRole('button', { name: 'Top two' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Top one' })).toHaveFocus()
    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Top two' })).toHaveFocus()
  })
})
