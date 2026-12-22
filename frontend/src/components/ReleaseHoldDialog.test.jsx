import { describe, it, expect, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import { renderWithProviders } from '@/test/render'
import { ReleaseHoldDialog } from './ReleaseHoldDialog'

describe('ReleaseHoldDialog', () => {
  it('cannot be dismissed while the release is being sent', async () => {
    let release
    const onSubmit = vi.fn(() => new Promise(resolve => { release = resolve }))
    const onClose = vi.fn()
    const { user } = renderWithProviders(
      <ReleaseHoldDialog itemName="Scene photo" onSubmit={onSubmit} onClose={onClose} />)
    await user.type(screen.getByLabelText('Reason (required)'), 'Case closed')
    await user.click(screen.getByRole('button', { name: 'Release hold' }))

    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled()
    await user.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()

    release()
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  it('can be dismissed again after a release fails', async () => {
    const onSubmit = vi.fn(() => Promise.reject(new Error('Server error')))
    const onClose = vi.fn()
    const { user } = renderWithProviders(
      <ReleaseHoldDialog itemName="Scene photo" onSubmit={onSubmit} onClose={onClose} />)
    await user.type(screen.getByLabelText('Reason (required)'), 'Case closed')
    await user.click(screen.getByRole('button', { name: 'Release hold' }))
    expect(await screen.findByText('Server error')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
