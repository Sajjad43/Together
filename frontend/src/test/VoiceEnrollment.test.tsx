import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { VoiceEnrollmentFlow } from '../components/VoiceEnrollmentFlow'
import type { EnrollmentConfiguration } from '../types/voiceEnrollment'

class FakeRecorder {
  static instances: FakeRecorder[] = []
  static isTypeSupported = () => true
  state: RecordingState = 'inactive'
  mimeType = 'audio/webm'
  ondataavailable: ((event: BlobEvent) => void) | null = null
  onstop: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(_stream: MediaStream) { FakeRecorder.instances.push(this) }
  start() { this.state = 'recording' }
  stop() { if (this.state === 'inactive') return; this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['fictional']) } as BlobEvent); this.onstop?.() }
}

const config: EnrollmentConfiguration = { durationSeconds: 1, maxParticipants: 5, mockOutcome: 'success' }
let trackStop: ReturnType<typeof vi.fn>
let getUserMedia: ReturnType<typeof vi.fn>

function setup(overrides: Partial<EnrollmentConfiguration> = {}) {
  const onBack = vi.fn()
  const onStart = vi.fn()
  const view = render(<VoiceEnrollmentFlow config={{ ...config, ...overrides }} onBack={onBack} onStart={onStart} />)
  return { ...view, onBack, onStart }
}

function begin(count = 2) {
  fireEvent.click(screen.getByRole('button', { name: `${count} people` }))
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  fireEvent.click(screen.getByRole('button', { name: 'Begin enrollment' }))
}

async function completeRecording() {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
  expect(screen.getByText(/Recording your voice/)).toBeInTheDocument()
  await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
  expect(screen.getByText(/Preparing your voice profile/)).toBeInTheDocument()
  await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
}

describe('optional voice enrollment practice', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    FakeRecorder.instances = []
    trackStop = vi.fn()
    getUserMedia = vi.fn(async () => ({ getTracks: () => [{ stop: trackStop }] }))
    vi.stubGlobal('MediaRecorder', FakeRecorder)
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } })
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
  })
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

  it.each([2, 3, 5])('supports %i participants declining and starting a conversation', (count) => {
    const { onStart } = setup()
    begin(count)
    expect(screen.getAllByRole('heading', { name: /Member [1-5]/ })).toHaveLength(count)
    expect(screen.getByRole('button', { name: 'Continue to Conversation' })).toBeDisabled()
    for (let i = 1; i <= count; i++) fireEvent.click(screen.getByRole('button', { name: `Continue without enrollment for Member ${i}` }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue to Conversation' }))
    expect(screen.getByText('Everyone is ready.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Start Family Conversation' }))
    expect(onStart).toHaveBeenCalledOnce()
    expect(getUserMedia).not.toHaveBeenCalled()
  })

  it.each([2, 3, 5])('completes practice recording for %i participants', async (count) => {
    setup(); begin(count)
    for (let i = 1; i <= count; i++) {
      fireEvent.click(screen.getByRole('button', { name: `Enroll voice for Member ${i}` }))
      await completeRecording()
      fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    }
    expect(screen.getByText(new RegExp(`^${count} of ${count} practice recordings complete`))).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue to Conversation' }))
    expect(screen.getByText('Everyone is ready.')).toBeInTheDocument()
    expect(FakeRecorder.instances).toHaveLength(count)
  })

  it('records only after a click, then supports re-recording, removing and declining', async () => {
    setup(); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    expect(getUserMedia).not.toHaveBeenCalled()
    await completeRecording()
    expect(trackStop).toHaveBeenCalled()
    expect(screen.getByText('Practice recording complete.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Record again for Member 1' }))
    await completeRecording()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove enrollment for Member 1' }))
    const card = screen.getByRole('heading', { name: 'Member 1' }).closest('article')!
    expect(within(card).getByText('Not enrolled')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Continue without enrollment for Member 1' }))
    expect(screen.getAllByText('Continuing without enrollment')).toHaveLength(1)
  })

  it('handles permission denial and a deterministic simulated failure', async () => {
    getUserMedia.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'))
    const view = setup({ mockOutcome: 'failure' }); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
    expect(screen.getByRole('alert')).toHaveTextContent('Microphone access was not available')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Try again' })); await Promise.resolve() })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.getByRole('alert')).toHaveTextContent('Simulated result')
    view.unmount()
  })

  it('discards on backgrounding and leaving, with no automatic restart', async () => {
    const view = setup(); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
    fireEvent(document, new Event('visibilitychange'))
    expect(trackStop).toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('background')
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
    fireEvent(document, new Event('visibilitychange'))
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(getUserMedia).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByText('Take turns, at your own pace.')).toBeInTheDocument()
    view.unmount()
  })

  it('discards on request and cancels processing on leaving', async () => {
    setup(); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
    fireEvent.click(screen.getByRole('button', { name: 'Stop and discard' }))
    expect(FakeRecorder.instances[0].state).toBe('inactive')
    expect(trackStop).toHaveBeenCalled()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.queryByText('Practice complete')).not.toBeInTheDocument()
  })

  it('releases an unexpectedly failed recorder', async () => {
    setup(); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start Recording' })); await Promise.resolve() })
    act(() => { FakeRecorder.instances[0].onerror?.() })
    expect(trackStop).toHaveBeenCalled()
    expect(FakeRecorder.instances[0].state).toBe('inactive')
    expect(screen.getByRole('alert')).toHaveTextContent('stopped unexpectedly')
  })

  it('releases a microphone permission response that arrives after leaving', async () => {
    let resolveStream: (stream: unknown) => void = () => undefined
    getUserMedia.mockImplementationOnce(() => new Promise((resolve) => { resolveStream = resolve }))
    setup(); begin()
    fireEvent.click(screen.getByRole('button', { name: 'Enroll voice for Member 1' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start Recording' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    await act(async () => { resolveStream({ getTracks: () => [{ stop: trackStop }] }); await Promise.resolve() })
    expect(trackStop).toHaveBeenCalled()
    expect(FakeRecorder.instances).toHaveLength(0)
  })
})
