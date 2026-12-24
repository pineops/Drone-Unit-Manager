import { describe, it, expect } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { server } from '@/test/server'
import { fleetOptions, pilotOption, vehicleOption } from '@/test/options'
import { renderWithProviders } from '@/test/render'
import TrainingLogPage from './TrainingLogPage'

// Mount endpoints (Promise.all in load()):
//   GET /training-logs?...   (array)
//   GET /pilots /vehicles
const TRAININGS = [
  { id: 1, date: '2026-05-01', title: 'Night Ops Recurrent', training_type: 'Recurrent', instructor: 'Sgt Lee', location: 'Field A', man_hours: 3, outcome: 'completed', pilots: [{ id: 11, pilot_id: 5, pilot_name: 'Jane Doe', role: 'Student', hours: 3 }] },
  { id: 2, date: '2026-05-02', title: 'Initial Cert', training_type: 'Initial', instructor: 'Capt Ray', location: 'Field B', man_hours: 6, outcome: 'incomplete', pilots: [] },
]

function mockMount(overrides = {}) {
  const base = {
    trainings: () => HttpResponse.json(TRAININGS),
    ...overrides,
  }
  server.use(
    http.get('/api/training-logs', base.trainings),
    http.get('/api/pilots/options', () => HttpResponse.json([pilotOption(5, 'Jane Doe')])),
    http.get('/api/fleet/options', () => HttpResponse.json(fleetOptions({ vehicles: [vehicleOption({ id: 2, nickname: 'Falcon', model: 'Mavic 3' })] }))),
  )
}

describe('TrainingLogPage', () => {
  it('renders without crashing', async () => {
    mockMount()
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    expect(await screen.findByText('Night Ops Recurrent')).toBeInTheDocument()
  })

  it('loads and renders training rows from a populated payload', async () => {
    mockMount()
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    expect(await screen.findByText('Night Ops Recurrent')).toBeInTheDocument()
    expect(screen.getByText('Initial Cert')).toBeInTheDocument()
    expect(screen.getByText('Sgt Lee')).toBeInTheDocument()
  })

  it('names the record on each delete button', async () => {
    mockMount()
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    await screen.findByText('Night Ops Recurrent')
    expect(screen.getAllByRole('button', { name: /^Delete training log/ }).map(b => b.getAttribute('aria-label')))
      .toEqual(['Delete training log 2026-05-01, Night Ops Recurrent', 'Delete training log 2026-05-02, Initial Cert'])
  })

  it('shows the empty state when there are no training logs', async () => {
    mockMount({ trainings: () => HttpResponse.json([]) })
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    expect(await screen.findByText('No training logs found')).toBeInTheDocument()
  })

  it('shows the error banner when the primary endpoint 500s', async () => {
    mockMount({ trainings: () => HttpResponse.json({ detail: 'training boom' }, { status: 500 }) })
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    expect(await screen.findByText('training boom')).toBeInTheDocument()
  })

  it('fires the filtered request with the right training_type query', async () => {
    let lastUrl = null
    mockMount({
      trainings: ({ request }) => { lastUrl = new URL(request.url); return HttpResponse.json(TRAININGS) },
    })
    const { user } = renderWithProviders(<TrainingLogPage />, { role: 'admin' })

    await screen.findByText('Night Ops Recurrent')
    // The last select is the training-type filter ("All Types").
    const selects = screen.getAllByRole('combobox')
    await user.selectOptions(selects[selects.length - 1], 'Initial')

    await screen.findByText('Night Ops Recurrent')
    expect(lastUrl.searchParams.get('training_type')).toBe('Initial')
  })

  // E-14: a native select is as wide as its longest option, so one very long
  // pilot name pushed the page sideways. The filter selects are capped and
  // clip their text.
  it('caps the width of the filter selects (E-14)', async () => {
    mockMount()
    renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    await screen.findByText('Night Ops Recurrent')
    const filters = [...document.querySelectorAll('select')].filter(s => /^All /.test(s.options[0]?.text || ''))
    expect(filters.length).toBeGreaterThan(0)
    for (const select of filters) {
      expect(select).toHaveClass('max-w-64', 'truncate')
    }
  })

  it('sends null for fields emptied in Edit Training (B-23)', async () => {
    let body = null
    mockMount({ trainings: () => HttpResponse.json([{ ...TRAININGS[0], notes: 'Old note', vehicle_id: 2 }]) })
    server.use(http.patch('/api/training-logs/1', async ({ request }) => {
      body = await request.json()
      return HttpResponse.json({ id: 1 })
    }))
    const { user } = renderWithProviders(<TrainingLogPage />, { role: 'admin' })
    await user.click(await screen.findByText('Night Ops Recurrent'))
    await user.click(await screen.findByRole('button', { name: 'Edit Training' }))
    const dialog = await screen.findByRole('dialog')
    await user.clear(within(dialog).getByLabelText('Notes'))
    await user.clear(within(dialog).getByLabelText('Instructor'))
    await user.selectOptions(within(dialog).getByLabelText('Drone Used'), '')
    await user.click(within(dialog).getByRole('button', { name: /Save|Update/ }))

    await waitFor(() => expect(body).not.toBeNull())
    expect(body.notes).toBeNull()
    expect(body.instructor).toBeNull()
    expect(body.vehicle_id).toBeNull()
    expect(body.training_type).toBe('Recurrent')
  })
})
