import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import PublicAudioTesting from '../screens/PublicAudioTesting'

const voice = vi.hoisted(() => ({ create: vi.fn(), enroll: vi.fn(), decline: vi.fn(), remove: vi.fn(), status: vi.fn() }))
vi.mock('../services/apiVoiceEnrollmentService', () => ({ createApiVoiceEnrollmentService: () => voice }))
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('uploads public files without starting a microphone and clears results on end', async () => {
  const person = { participant_id: 'P1', display_name: 'P01', status: 'NOT_ENROLLED', enrolled_at: null }
  voice.create.mockResolvedValue(person)
  voice.enroll.mockResolvedValue({ ...person, status: 'ENROLLED' })
  const getUserMedia = vi.fn()
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } })
  const fetchMock = vi.fn(async (path: string, init: RequestInit) => {
    if (path.endsWith('/start')) return { ok: true, headers: new Headers({ 'X-Voice-Session-Token': 'token' }), json: async () => ({ session_id: 'S1', round_id: 'R1', prompt: 'Question?' }) }
    if (path.endsWith('/reflect')) {
      expect(init.headers).toEqual({ 'X-Voice-Session-Token': 'token' })
      const form = init.body as FormData
      expect(form.get('session_id')).toBe('S1'); expect(form.get('round_id')).toBe('R1'); expect(form.get('audio_segments')).toBeInstanceOf(File)
      return { ok: true, json: async () => ({ session_id: 'S1', round_id: 'R2', prompt: 'Next?', public_test_debug: { round_id: 'R1', audio_duration_seconds: 2, processing_seconds: 3, detected_speakers: 1, diarization_status: 'completed', matching_status: 'completed', aggregate_transcript: 'Test words.', llm_ready_transcript: 'P01: Test words.', matching: [], utterances: [{ start: 0, end: 1, participant_alias: 'P01', attribution: 'RELIABLE', overlap: false, text: 'Test words.' }] } }) }
    }
    return { ok: true, status: 204 }
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<PublicAudioTesting />)
  expect(screen.getByText('Development Testing — Public Test Audio Only')).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Local testing key'), { target: { value: 'testing-key-long-enough-123456' } })
  fireEvent.click(screen.getByRole('button', { name: 'Create test session' }))
  await screen.findByText(/Current round: R1/)
  fireEvent.change(screen.getByLabelText('Participant name'), { target: { value: 'P01' } })
  fireEvent.click(screen.getByRole('button', { name: 'Register participant' }))
  await screen.findByRole('heading', { name: 'P01' })
  const card = screen.getByRole('article')
  fireEvent.change(within(card).getByLabelText('Enrollment WAV for P01'), { target: { files: [new File(['sample'], 'P01_enroll.wav', { type: 'audio/wav' })] } })
  fireEvent.click(within(card).getByRole('button', { name: 'Upload enrollment' }))
  await waitFor(() => expect(within(card).getByText('Status: ENROLLED')).toBeInTheDocument())
  expect(voice.enroll).toHaveBeenCalledWith('P1', 'P01', expect.any(File), expect.any(AbortSignal))
  fireEvent.change(screen.getByLabelText('Conversation WAV'), { target: { files: [new File(['round'], 'round_01.wav', { type: 'audio/wav' })] } })
  fireEvent.click(screen.getByRole('button', { name: 'Process test conversation' }))
  await screen.findByText('Completed round R1')
  expect(screen.getByText(/Current round: R2/)).toBeInTheDocument()
  expect(screen.getByText('Aggregate Whisper transcript')).toBeInTheDocument()
  expect(getUserMedia).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'End and reset session' }))
  expect(screen.queryByText('Completed round R1')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Local testing key')).toHaveValue('')
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/session/end', expect.objectContaining({ method: 'POST' })))
})

it('prevents duplicate submissions while processing', async () => {
  let resolveProcessing: (value: unknown) => void = () => undefined
  const fetchMock = vi.fn((path: string) => path.endsWith('/start')
    ? Promise.resolve({ ok: true, headers: new Headers({ 'X-Voice-Session-Token': 'token' }), json: async () => ({ session_id: 'S1', round_id: 'R1', prompt: 'Question?' }) })
    : new Promise((resolve) => { resolveProcessing = resolve }))
  vi.stubGlobal('fetch', fetchMock)
  render(<PublicAudioTesting />)
  fireEvent.change(screen.getByLabelText('Local testing key'), { target: { value: 'key' } })
  fireEvent.click(screen.getByRole('button', { name: 'Create test session' }))
  await screen.findByText(/Current round: R1/)
  fireEvent.change(screen.getByLabelText('Conversation WAV'), { target: { files: [new File(['round'], 'round.wav', { type: 'audio/wav' })] } })
  const button = screen.getByRole('button', { name: 'Process test conversation' })
  fireEvent.click(button); fireEvent.click(button)
  expect(button).toBeDisabled()
  expect(fetchMock.mock.calls.filter(([path]) => path.endsWith('/reflect'))).toHaveLength(1)
  resolveProcessing({ ok: false })
  expect(await screen.findByRole('alert')).toBeInTheDocument()
})
