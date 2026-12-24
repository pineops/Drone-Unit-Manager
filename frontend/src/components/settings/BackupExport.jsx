import { useState, useEffect, useRef } from 'react'
import { Download, Loader2 } from 'lucide-react'
import { api } from '@/api/client'
import { useToast } from '@/contexts/ToastContext'
import { progressText } from '@/lib/backupExport'

// How often a running export is checked on, and how many checks in a row may
// fail (a network blip, a restart) before the page stops and says so.
const POLL_MS = 2000
const MAX_POLL_FAILURES = 5

const mb = (bytes) => `${(bytes / (1024 * 1024)).toFixed(1)} MB`

/**
 * Export a backup. The server builds it as a background job, which can take
 * minutes with telemetry, so the page shows its progress, survives a refresh
 * (it picks up the newest export on load), and downloads the finished file.
 * @param {Object} props
 * @param {boolean} props.hasKey - Whether a backup public key is set.
 */
export default function BackupExport({ hasKey }) {
  const toast = useToast()
  const [includeTelemetry, setIncludeTelemetry] = useState(false)
  const [job, setJob] = useState(null)
  const [starting, setStarting] = useState(false)
  const [downloadedBytes, setDownloadedBytes] = useState(null)
  const [pollFailures, setPollFailures] = useState(0)
  // Set once this page starts an export, so a slow first lookup of the newest
  // export cannot replace it.
  const startedHere = useRef(false)

  useEffect(() => {
    api.get('/backup/export-jobs/current')
      .then(res => { if (!startedHere.current) setJob(res.job) })
      .catch(() => {})
  }, [])

  const running = job?.status === 'running'
  useEffect(() => {
    if (!running) return undefined
    const timer = setTimeout(() => {
      api.get(`/backup/export-jobs/${job.id}`)
        .then(next => { setPollFailures(0); setJob(next) })
        .catch(err => {
          if (err.status === 404) {
            // The server restarted, and the export with it.
            setJob(null)
            toast.error('The export stopped when the server restarted. Start it again.')
          } else if (pollFailures + 1 >= MAX_POLL_FAILURES) {
            setJob(null)
            toast.error(`Lost track of the export: ${err.message}. Refresh the page to check on it.`)
          } else {
            setPollFailures(pollFailures + 1)
          }
        })
    }, POLL_MS)
    return () => clearTimeout(timer)
  }, [running, job, pollFailures, toast])

  const start = async () => {
    setStarting(true)
    try {
      const { job_id: jobId } = await api.post('/backup/export-jobs', { include_telemetry: includeTelemetry })
      startedHere.current = true
      setPollFailures(0)
      // Tracked at once; polling fetches its progress and rides out a failed check.
      setJob({ id: jobId, status: 'running', progress: null })
    } catch (err) {
      toast.error(err.message)
    } finally {
      setStarting(false)
    }
  }

  const download = async () => {
    setDownloadedBytes(0)
    try {
      // No timeout: the finished file can be gigabytes with telemetry.
      await api.download(`/backup/export-jobs/${job.id}/download`, { timeout: 0, onProgress: setDownloadedBytes })
    } catch (err) {
      toast.error(err.message)
    } finally {
      setDownloadedBytes(null)
    }
  }

  return (
    <>
      <label className="flex items-center gap-2 mb-4 cursor-pointer">
        <input type="checkbox" checked={includeTelemetry} onChange={e => setIncludeTelemetry(e.target.checked)} className="rounded border-border" />
        <span className="text-sm text-foreground">Include telemetry data</span>
        <span className="text-xs text-muted-foreground">(flight GPS/altitude/speed, can be very large)</span>
      </label>
      <button
        onClick={start}
        disabled={starting || running || !hasKey}
        aria-describedby={hasKey ? undefined : 'backup-export-needs-key'}
        className="flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:opacity-90 disabled:opacity-50"
      >
        {starting || running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
        {running ? 'Exporting...' : 'Export Backup'}
      </button>
      {!hasKey && (
        <p id="backup-export-needs-key" className="text-xs text-muted-foreground mt-2">Set and save the backup public key first.</p>
      )}

      <div role="status" aria-live="polite" className="mt-3 text-sm">
        {running && (
          <p className="text-muted-foreground">
            {progressText(job.progress)} You can leave this page; the export carries on.
          </p>
        )}
        {job?.status === 'failed' && <p className="text-destructive">{job.error || 'The export failed.'}</p>}
        {job?.status === 'done' && (
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-foreground">Backup ready: {job.result.filename} ({mb(job.result.bytes)})</span>
            <button
              onClick={download}
              disabled={downloadedBytes !== null}
              className="flex items-center gap-2 min-h-6 px-3 py-1.5 bg-secondary text-secondary-foreground border border-border rounded-lg text-sm hover:bg-accent disabled:opacity-50"
            >
              {downloadedBytes === null ? <Download className="w-4 h-4" /> : <Loader2 className="w-4 h-4 animate-spin" />}
              {downloadedBytes === null ? 'Download' : `Downloading... ${mb(downloadedBytes)}`}
            </button>
          </div>
        )}
      </div>
    </>
  )
}
