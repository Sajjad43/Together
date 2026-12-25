import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { SessionEnrollmentFlow } from '../components/SessionEnrollmentFlow'

const api = vi.hoisted(() => ({ create: vi.fn(), rename: vi.fn(), remove: vi.fn(), decline: vi.fn(), status: vi.fn(), enroll: vi.fn() }))
vi.mock('../services/apiVoiceEnrollmentService', async (importOriginal) => ({ ...await importOriginal<object>(), createApiVoiceEnrollmentService: () => api }))

type Person = { participant_id: string; display_name: string; status: string; enrolled_at: string | null }
let people: Person[]
let stopTrack: ReturnType<typeof vi.fn>
class Recorder {
  static isTypeSupported = () => true
  state: RecordingState = 'inactive'
  mimeType = 'audio/webm'
  ondataavailable: ((event: BlobEvent) => void) | null = null
  onstop: (() => void) | null = null
  onerror: (() => void) | null = null
  start() { this.state = 'recording' }
  stop() { if (this.state === 'inactive') return; this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['sample']) } as BlobEvent); this.onstop?.() }
}

beforeEach(() => {
  vi.clearAllMocks(); people = []; stopTrack = vi.fn()
  vi.stubGlobal('MediaRecorder', Recorder)
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop: stopTrack }] })) } })
  api.create.mockImplementation(async (name: string) => { const p = { participant_id: `P${people.length + 1}`, display_name: name, status: 'NOT_ENROLLED', enrolled_at: null }; people.push(p); return { ...p } })
  api.status.mockImplementation(async () => people.map((p) => ({ ...p })))
  api.decline.mockImplementation(async (id: string) => { const p = people.find((item) => item.participant_id === id)!; p.status = 'DECLINED'; return { ...p } })
  api.remove.mockImplementation(async (id: string) => { people = people.filter((p) => p.participant_id !== id) })
  api.enroll.mockImplementation(async (id: string) => { const p = people.find((item) => item.participant_id === id)!; p.status = 'ENROLLED'; return { ...p } })
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

async function add(name: string) {
  fireEvent.change(screen.getByLabelText('Preferred name'), { target: { value: name } })
  fireEvent.click(screen.getByRole('button', { name: 'Add family member' }))
  await screen.findByDisplayValue(name)
}
async function openRecording(name: string) {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`^(Record|Re-record)\\s*for ${name}$`) }))
  expect(navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Start recording' }))
  await screen.findByText(/Recording your voice/)
}
async function stop() {
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 1100)) })
  fireEvent.click(screen.getByRole('button', { name: 'Stop recording' }))
}

it('registers multiple people, confirms and replaces enrollment, skips and starts after status sync', async () => {
  const onStart = vi.fn()
  render(<SessionEnrollmentFlow sessionId="S1" token="token" duration={60} maxParticipants={5} onBack={vi.fn()} onStart={onStart} />)
  await add('Emma'); await add('Alex')
  fireEvent.click(screen.getByRole('button', { name: /Continue to voice enrollment/ }))
  await openRecording('Emma'); await stop()
  expect(await screen.findByText('Voice registration complete.')).toBeInTheDocument()
  expect(api.enroll).toHaveBeenCalledWith('P1', 'Emma', expect.any(Blob), expect.any(AbortSignal))
  expect(stopTrack).toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(screen.getByText('1 of 2 voices registered')).toBeInTheDocument()
  vi.mocked(navigator.mediaDevices.getUserMedia).mockClear()
  await openRecording('Emma'); await stop(); await screen.findByText('Voice registration complete.')
  expect(api.enroll).toHaveBeenCalledTimes(2)
  expect(api.enroll.mock.calls[1][0]).toBe('P1')
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  fireEvent.click(screen.getByRole('button', { name: /Skip\s*Alex/ }))
  await waitFor(() => expect(screen.getByText('Skipped')).toBeInTheDocument())
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  expect(await screen.findByText('Ready to begin?')).toBeInTheDocument()
  expect(api.status).toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Start family conversation' }))
  expect(onStart).toHaveBeenCalledOnce()
})

it('handles failed enrollment and prevents duplicate processing submissions', async () => {
  let reject: (error: Error) => void = () => undefined
  api.enroll.mockImplementation(() => new Promise((_resolve, fail) => { reject = fail }))
  render(<SessionEnrollmentFlow sessionId="S1" token="token" duration={60} maxParticipants={5} onBack={vi.fn()} onStart={vi.fn()} />)
  await add('Emma'); fireEvent.click(screen.getByRole('button', { name: /Continue to voice enrollment/ }))
  await openRecording('Emma'); await stop()
  expect(await screen.findByText('Registering your voice...')).toBeInTheDocument()
  expect(api.enroll).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('button', { name: 'Start recording' })).not.toBeInTheDocument()
  await act(async () => reject(new Error('offline')))
  expect(await screen.findByRole('alert')).toHaveTextContent('Please try again')
  expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
})

it('removes a participant through the backend and releases a cancelled microphone', async () => {
  const view = render(<SessionEnrollmentFlow sessionId="S1" token="token" duration={60} maxParticipants={5} onBack={vi.fn()} onStart={vi.fn()} />)
  await add('Emma'); await add('Alex')
  fireEvent.click(screen.getByRole('button', { name: /Remove\s*Alex/ }))
  await waitFor(() => expect(api.remove).toHaveBeenCalledWith('P2'))
  await waitFor(() => expect(screen.queryByDisplayValue('Alex')).not.toBeInTheDocument())
  fireEvent.click(screen.getByRole('button', { name: /Continue to voice enrollment/ }))
  await openRecording('Emma')
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(stopTrack).toHaveBeenCalled()
  expect(within(screen.getByRole('article')).getByText('Waiting')).toBeInTheDocument()
  view.unmount()
})

it('reports an expired session and lets the family return home', async () => {
  const { VoiceEnrollmentError } = await import('../services/apiVoiceEnrollmentService')
  api.create.mockRejectedValueOnce(new VoiceEnrollmentError('expired'))
  const onBack = vi.fn()
  render(<SessionEnrollmentFlow sessionId="S1" token="token" duration={60} maxParticipants={5} onBack={onBack} onStart={vi.fn()} />)
  fireEvent.change(screen.getByLabelText('Preferred name'), { target: { value: 'Emma' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add family member' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('session has ended')
  fireEvent.click(screen.getByRole('button', { name: 'Back' }))
  expect(onBack).toHaveBeenCalledOnce()
})

it('refreshes a pending or changed server status before continuing', async () => {
  render(<SessionEnrollmentFlow sessionId="S1" token="token" duration={60} maxParticipants={5} onBack={vi.fn()} onStart={vi.fn()} />)
  await add('Emma')
  fireEvent.click(screen.getByRole('button', { name: /Continue to voice enrollment/ }))
  people[0].status = 'ENROLLED'
  fireEvent.click(screen.getByRole('button', { name: 'Refresh voice status' }))
  expect(await screen.findByText('1 of 1 voices registered')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled()
})
