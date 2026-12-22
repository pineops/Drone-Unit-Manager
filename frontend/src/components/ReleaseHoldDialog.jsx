import { useId, useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'

const REASON_MAX = 500

/**
 * Asks an admin why a legal hold is being released. The reason is required and
 * goes on the audit log with the release.
 * @param {Object} props
 * @param {string} props.itemName - The photo or document being released.
 * @param {Function} props.onSubmit - Called with the trimmed reason; may throw to show an error.
 * @param {Function} props.onClose - Called when dismissed or after a release.
 */
export function ReleaseHoldDialog({ itemName, onSubmit, onClose }) {
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const reasonId = useId()
  const errorId = useId()

  const submit = async (e) => {
    e.preventDefault()
    const trimmed = reason.trim()
    if (!trimmed) {
      setError('Enter a reason for releasing the hold.')
      return
    }
    setSaving(true)
    setError('')
    try {
      await onSubmit(trimmed)
      onClose()
    } catch (err) {
      setError(err.message || 'Could not release the legal hold')
      setSaving(false)
    }
  }

  // Not while the release is being sent: its answer closes this dialog, and
  // would otherwise close the next one opened in its place.
  const dismiss = () => { if (!saving) onClose() }

  return (
    <Modal open onClose={dismiss} title="Release legal hold" className="max-w-md">
      <form onSubmit={submit} className="space-y-3" noValidate>
        <p className="text-sm text-foreground">
          Releasing the hold on {itemName} lets it be edited, deleted and purged again.
          The reason is kept in the audit log.
        </p>
        <div>
          <label htmlFor={reasonId} className="block text-sm font-medium text-foreground mb-1">Reason (required)</label>
          <textarea id={reasonId} value={reason} maxLength={REASON_MAX} required aria-required="true"
            aria-invalid={error ? 'true' : undefined} aria-describedby={error ? errorId : undefined}
            onChange={e => setReason(e.target.value)}
            className="w-full px-3 py-2 bg-secondary border border-border rounded-lg text-foreground text-sm h-20 resize-none focus:outline-none focus:ring-2 focus:ring-ring" />
        </div>
        {error && <p id={errorId} role="alert" className="text-sm text-danger">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={dismiss} disabled={saving}>Cancel</Button>
          <Button type="submit" disabled={saving}>Release hold</Button>
        </div>
      </form>
    </Modal>
  )
}
