import { describe, it, expect, vi } from 'vitest'
import { act, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { renderWithProviders } from '@/test/render'
import { api } from '@/api/client'
import BackupExport from './BackupExport'
import { progressText } from '@/lib/backupExport'

// Mount: GET /api/backup/export-jobs/current. Start: POST /api/backup/export-jobs.
// Poll: GET /api/backup/export-jobs/{id}. Download: GET .../{id}/download.
const DONE = { id: 'j1', kind: 'backup_export', status: 'done', progress: { step: 'files', done: 2, total: 2 },
  result: { filename: 'drone_unit_manager_backup_2026-12-23.zip.age', bytes: 3 * 1024 * 1024 }, error: null }
const RUNNING = { ...DONE, status: 'running', result: null, progress: { step: 'telemetry', done: 1500, total: 6000 } }

function mockCurrent(job = null) {
  server.use(http.get('/api/backup/export-jobs/current', () => HttpResponse.json({ job })))
}

describe('BackupExport', () => {
  it('starts an export and shows its progress', async () => {
    mockCurrent()
    let sent = null
    server.use(
      http.post('/api/backup/export-jobs', async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json({ job_id: 'j1' })
      }),
      http.get('/api/backup/export-jobs/j1', () => HttpResponse.json(RUNNING)),
    )
    const { user } = renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    await user.click(await screen.findByLabelText(/Include telemetry/))
    await user.click(await screen.findByRole('button', { name: /Export Backup/ }))

    // Tracked as soon as it is accepted; the first check on it comes one poll later.
    expect(await screen.findByText(/Saving the database/)).toBeInTheDocument()
    expect(await screen.findByText(/Saving telemetry: 1,500 of 6,000 points/, {}, { timeout: 4000 })).toBeInTheDocument()
    expect(sent).toEqual({ include_telemetry: true })
    expect(screen.getByRole('button', { name: /Exporting/ })).toBeDisabled()
  })

  it('picks up a running export after a refresh and follows it to the end', async () => {
    mockCurrent(RUNNING)
    server.use(http.get('/api/backup/export-jobs/j1', () => HttpResponse.json(DONE)))
    renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    expect(await screen.findByText(/Saving telemetry/)).toBeInTheDocument()
    expect(await screen.findByText(/Backup ready: drone_unit_manager_backup_2026-12-23.zip.age \(3.0 MB\)/,
      {}, { timeout: 4000 })).toBeInTheDocument()
  })

  it('downloads the finished file with no request timeout and shows how much arrived', async () => {
    mockCurrent(DONE)
    let report
    let finish
    const spy = vi.spyOn(api, 'download').mockImplementation((_path, options) => {
      report = options.onProgress
      return new Promise(resolve => { finish = resolve })
    })
    try {
      const { user } = renderWithProviders(<BackupExport hasKey />, { role: 'admin' })
      await user.click(await screen.findByRole('button', { name: 'Download' }))

      const [path, options] = spy.mock.calls[0]
      expect(path).toBe('/backup/export-jobs/j1/download')
      expect(options).toMatchObject({ timeout: 0 })
      act(() => report(5 * 1024 * 1024))
      expect(await screen.findByText(/Downloading... 5.0 MB/)).toBeInTheDocument()
      await act(async () => finish())
      await waitFor(() => expect(screen.getByRole('button', { name: 'Download' })).toBeEnabled())
    } finally {
      spy.mockRestore()
    }
  })

  it('keeps polling through a failed check', async () => {
    mockCurrent(RUNNING)
    let calls = 0
    server.use(http.get('/api/backup/export-jobs/j1', () => {
      calls += 1
      return calls === 1 ? HttpResponse.json({ detail: 'Bad gateway' }, { status: 502 }) : HttpResponse.json(DONE)
    }))
    renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    expect(await screen.findByText(/Backup ready/, {}, { timeout: 7000 })).toBeInTheDocument()
  }, 10000)

  it('keeps a started export when a slow first lookup answers afterwards', async () => {
    let answerCurrent
    server.use(
      http.get('/api/backup/export-jobs/current', () => new Promise(resolve => {
        answerCurrent = () => resolve(HttpResponse.json({ job: null }))
      })),
      http.post('/api/backup/export-jobs', () => HttpResponse.json({ job_id: 'j1' })),
      http.get('/api/backup/export-jobs/j1', () => HttpResponse.json(RUNNING)),
    )
    const { user } = renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    await user.click(await screen.findByRole('button', { name: /Export Backup/ }))
    expect(await screen.findByRole('button', { name: /Exporting/ })).toBeDisabled()
    await waitFor(() => expect(answerCurrent).toBeDefined())
    await act(async () => answerCurrent())

    expect(await screen.findByText(/Saving telemetry/, {}, { timeout: 4000 })).toBeInTheDocument()
  })

  it('follows an accepted export even when its first check fails', async () => {
    mockCurrent()
    let calls = 0
    server.use(
      http.post('/api/backup/export-jobs', () => HttpResponse.json({ job_id: 'j1' })),
      http.get('/api/backup/export-jobs/j1', () => {
        calls += 1
        return calls === 1 ? HttpResponse.json({ detail: 'Bad gateway' }, { status: 502 }) : HttpResponse.json(DONE)
      }),
    )
    const { user } = renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    await user.click(await screen.findByRole('button', { name: /Export Backup/ }))

    expect(await screen.findByText(/Backup ready/, {}, { timeout: 7000 })).toBeInTheDocument()
  }, 10000)

  it('says so when the server restarted and lost the export', async () => {
    mockCurrent(RUNNING)
    server.use(http.get('/api/backup/export-jobs/j1', () => HttpResponse.json({ detail: 'Export not found' }, { status: 404 })))
    renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    expect(await screen.findByText(/stopped when the server restarted/, {}, { timeout: 4000 })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Export Backup/ })).toBeEnabled()
  })

  it('says when an export failed', async () => {
    mockCurrent({ ...DONE, status: 'failed', result: null, error: 'The job failed. Details are in the server log.' })
    renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    expect(await screen.findByText('The job failed. Details are in the server log.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Export Backup/ })).toBeEnabled()
  })

  it('shows a refusal to start in words', async () => {
    mockCurrent()
    server.use(http.post('/api/backup/export-jobs', () =>
      HttpResponse.json({ detail: 'A backup export is already running. Wait for it to finish.' }, { status: 409 })))
    const { user } = renderWithProviders(<BackupExport hasKey />, { role: 'admin' })

    await user.click(await screen.findByRole('button', { name: /Export Backup/ }))

    expect(await screen.findByText('A backup export is already running. Wait for it to finish.')).toBeInTheDocument()
  })

  it('describes each step', () => {
    expect(progressText(null)).toBe('Saving the database...')
    expect(progressText({ step: 'database' })).toBe('Saving the database...')
    expect(progressText({ step: 'files', done: 3, total: 40 })).toBe('Saving files: 3 of 40')
  })
})
