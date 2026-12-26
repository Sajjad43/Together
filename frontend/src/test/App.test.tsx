import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConversationResponse, DevelopmentDebug } from '../types/conversation'
import { ConversationServiceError } from '../services/apiConversationService'

const serviceMocks = vi.hoisted(() => {
  // These regression tests cover the existing conversation path only.
  vi.stubEnv('VITE_VOICE_ENROLLMENT_ENABLED', 'false')
  return {
    startSession: vi.fn(),
    submitConversation: vi.fn(),
    skipQuestion: vi.fn(),
    endSession: vi.fn(),
  }
})

vi.mock('../services/conversationService', () => ({
  conversationService: serviceMocks,
}))

import App from '../App'

const firstPrompt: ConversationResponse = { sessionId: 'S001', voiceAccessToken: 'fictional-session-token', roundId: 'R001', topic: 'Physical activity', context: 'Your family was more active on Saturday than on other days this week.', prompt: 'What was different about Saturday for each of you?' }
const secondPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R002', topic: 'Physical activity', context: 'You mentioned spending time outdoors.', prompt: 'How did spending that afternoon together feel for each of you?' }
const thirdPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R003', topic: 'Physical activity', context: 'You mentioned spending time outdoors.', prompt: "What did you learn from hearing each other's experiences?" }
const fourthPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R004', topic: 'Physical activity', context: 'You mentioned spending time outdoors.', prompt: 'How could you make family activities enjoyable for everyone?' }
function roundDebug(round: string): DevelopmentDebug { return { session_id: 'S001', round_id: round, question: `Fictional completed ${round}`, topic: 'Activity', audio_duration_seconds: 2, audio_segment_count: 1, diarization_enabled: false, transcription_status: 'completed', diarization_status: 'disabled', transcript: `Fictional transcript ${round}`, word_count: 3, segments: [], words: [], turns: [], speaker_intervals: [], speaking_duration_per_speaker: {}, word_count_per_speaker: {}, unassigned_word_count: 0, ambiguous_word_count: 0 } }

class MockMediaRecorder {
  static instances: MockMediaRecorder[] = []
  static isTypeSupported = vi.fn(() => true)
  state: RecordingState = 'inactive'
  mimeType = 'audio/webm;codecs=opus'
  ondataavailable: ((event: BlobEvent) => void) | null = null
  onstop: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(_stream: MediaStream) { MockMediaRecorder.instances.push(this) }
  start() { this.state = 'recording' }
  stop() { if (this.state === 'inactive') return; this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['fictional family discussion'], { type: this.mimeType }) } as BlobEvent); this.onstop?.() }
  pause() { if (this.state === 'recording') this.state = 'paused' }
  resume() { if (this.state === 'paused') this.state = 'recording' }
}

function createStream() {
  const track = { stop: vi.fn(), kind: 'audio', readyState: 'live' } as unknown as MediaStreamTrack
  return { getTracks: () => [track], getAudioTracks: () => [track] } as unknown as MediaStream
}

describe('Together conversation privacy and recording cycle', () => {
  let streams: MediaStream[]

  beforeEach(() => {
    vi.clearAllMocks()
    MockMediaRecorder.instances = []
    streams = []
    vi.stubGlobal('MediaRecorder', MockMediaRecorder)
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => { const stream = createStream(); streams.push(stream); return stream }) } })
    serviceMocks.startSession.mockResolvedValue(firstPrompt)
    serviceMocks.submitConversation.mockResolvedValue(secondPrompt)
    serviceMocks.skipQuestion.mockResolvedValue(thirdPrompt)
    serviceMocks.endSession.mockResolvedValue(undefined)
  })

  it('shows a safe error on the welcome screen when session authorization cannot start', async () => {
    serviceMocks.startSession.mockRejectedValueOnce(new ConversationServiceError(403, 'authorization'))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    expect(await screen.findByText('We could not start the session. Please try again.')).toBeInTheDocument()
    expect(navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled()
  })

  it('runs start, record, done, pause, resume, discard, skip, and end as one safe cycle', async () => {
    let resolveSubmission: ((response: ConversationResponse) => void) | undefined
    serviceMocks.submitConversation.mockImplementation(() => new Promise<ConversationResponse>((resolve) => { resolveSubmission = resolve }))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))

    expect(await screen.findByText(firstPrompt.prompt)).toBeInTheDocument()
    expect(await screen.findByText('Recording conversation')).toBeInTheDocument()
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledWith({ audio: true, video: false })
    expect(MockMediaRecorder.instances).toHaveLength(1)

    const firstDoneButton = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(firstDoneButton).toBeEnabled())
    fireEvent.click(firstDoneButton)
    expect(await screen.findByRole('button', { name: /Preparing your next question/ })).toBeDisabled()
    expect(MockMediaRecorder.instances[0].state).toBe('inactive')
    await waitFor(() => expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(1))
    resolveSubmission?.(secondPrompt)
    expect(await screen.findByText(secondPrompt.prompt)).toBeInTheDocument()
    expect(serviceMocks.submitConversation).toHaveBeenCalledWith('S001', 'R001', expect.any(Array), expect.objectContaining({ requestId: expect.stringContaining('R001:'), voiceAccessToken: 'fictional-session-token' }))

    const pauseButton = screen.getByRole('button', { name: 'Pause' })
    await waitFor(() => expect(pauseButton).toBeEnabled())
    fireEvent.click(pauseButton)
    expect(await screen.findByText('Recording paused.')).toBeInTheDocument()
    expect(streams[1].getTracks()[0].stop).toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    expect(await screen.findByText('Recording conversation')).toBeInTheDocument()

    const discardButton = screen.getByRole('button', { name: 'Discard Recording' })
    await waitFor(() => expect(discardButton).toBeEnabled())
    fireEvent.click(discardButton)
    expect(screen.getByRole('dialog', { name: 'Discard this recording?' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Discard recording' }))
    expect(await screen.findByText('Recording paused.')).toBeInTheDocument()

    const skip = screen.getByRole('button', { name: 'Skip Question' })
    await waitFor(() => expect(skip).toBeEnabled())
    fireEvent.click(skip)
    expect(await screen.findByText(thirdPrompt.prompt)).toBeInTheDocument()
    expect(serviceMocks.skipQuestion).toHaveBeenCalledWith('S001', 'R002', expect.objectContaining({ requestId: expect.stringContaining('R002:'), voiceAccessToken: 'fictional-session-token' }))

    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    expect(await screen.findByText('Thank you for sharing together.')).toBeInTheDocument()
    expect(serviceMocks.endSession).toHaveBeenCalledWith('S001', expect.objectContaining({ voiceAccessToken: 'fictional-session-token' }))
  })

  it('ignores a late backend response after ending a session', async () => {
    let resolveSubmission: ((response: ConversationResponse) => void) | undefined
    serviceMocks.submitConversation.mockImplementation(() => new Promise<ConversationResponse>((resolve) => { resolveSubmission = resolve }))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText(firstPrompt.prompt)
    const doneButton = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(doneButton).toBeEnabled())
    fireEvent.click(doneButton)
    expect(await screen.findByRole('button', { name: /Preparing your next question/ })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    expect(await screen.findByText('Thank you for sharing together.')).toBeInTheDocument()
    resolveSubmission?.(secondPrompt)
    await waitFor(() => expect(screen.queryByText(secondPrompt.prompt)).not.toBeInTheDocument())
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1)
  })

  it('keeps unsent audio in memory for a recoverable retry and keeps the microphone off after failure', async () => {
    serviceMocks.submitConversation.mockRejectedValueOnce(new Error('service unavailable')).mockResolvedValueOnce(secondPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText(firstPrompt.prompt)
    const doneButton = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(doneButton).toBeEnabled())
    fireEvent.click(doneButton)

    expect(await screen.findByRole('alert')).toHaveTextContent('The conversation may still be processing. Please try again.')
    expect(screen.getByRole('button', { name: 'Try Again' })).toBeEnabled()
    expect(screen.queryByText('Recording conversation')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Try Again' }))
    expect(await screen.findByText(secondPrompt.prompt)).toBeInTheDocument()
    expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(2)
    expect(serviceMocks.submitConversation.mock.calls[0][3].requestId).toBe(serviceMocks.submitConversation.mock.calls[1][3].requestId)
    expect(serviceMocks.submitConversation.mock.calls[0][2]).toEqual(serviceMocks.submitConversation.mock.calls[1][2])
  })

  it('prevents rapid duplicate submissions while processing', async () => {
    let resolveSubmission: ((response: ConversationResponse) => void) | undefined
    serviceMocks.submitConversation.mockImplementationOnce(() => new Promise((resolve) => { resolveSubmission = resolve }))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    const done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled())
    fireEvent.click(done); fireEvent.click(done)
    await waitFor(() => expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(1))
    expect(streams[0].getTracks()[0].stop).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'End Session' })).toBeEnabled()
    resolveSubmission?.(secondPrompt)
    await screen.findByText(secondPrompt.prompt)
  })

  it('allows skipping or recording again after a controlled processing failure', async () => {
    serviceMocks.submitConversation.mockRejectedValueOnce(new ConversationServiceError(503, 'unavailable'))
    serviceMocks.skipQuestion.mockResolvedValueOnce(secondPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    const done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled()); fireEvent.click(done)
    await screen.findByRole('alert')
    expect(screen.getByRole('button', { name: 'Record Again' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Skip Question' }))
    await screen.findByText(secondPrompt.prompt)
    expect(serviceMocks.skipQuestion).toHaveBeenCalledTimes(1)
    expect(serviceMocks.submitConversation.mock.calls[0][3].requestId).not.toBe(serviceMocks.skipQuestion.mock.calls[0][2].requestId)
  })

  it('retries an uncertain skip with the same request ID', async () => {
    serviceMocks.skipQuestion.mockRejectedValueOnce(new Error('network interrupted')).mockResolvedValueOnce(secondPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    const skip = screen.getByRole('button', { name: 'Skip Question' })
    await waitFor(() => expect(skip).toBeEnabled())
    fireEvent.click(skip)
    await screen.findByRole('alert')
    expect(screen.queryByRole('button', { name: 'Record Again' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try Again' }))
    await screen.findByText(secondPrompt.prompt)
    expect(serviceMocks.skipQuestion.mock.calls[0][2].requestId).toBe(serviceMocks.skipQuestion.mock.calls[1][2].requestId)
  })

  it('records again after a controlled failure with a new logical request', async () => {
    serviceMocks.submitConversation.mockRejectedValueOnce(new ConversationServiceError(503, 'unavailable')).mockResolvedValueOnce(secondPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    let done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled()); fireEvent.click(done)
    await screen.findByRole('alert')
    fireEvent.click(screen.getByRole('button', { name: 'Record Again' }))
    await screen.findByText('Recording conversation')
    done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled()); fireEvent.click(done)
    await screen.findByText(secondPrompt.prompt)
    expect(serviceMocks.submitConversation.mock.calls[0][3].requestId).not.toBe(serviceMocks.submitConversation.mock.calls[1][3].requestId)
  })

  it('does not roll back or restart recording when a stale response arrives', async () => {
    serviceMocks.submitConversation.mockResolvedValueOnce(secondPrompt).mockResolvedValueOnce(firstPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    let done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled()); fireEvent.click(done)
    await screen.findByText(secondPrompt.prompt)
    done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled()); fireEvent.click(done)
    await screen.findByRole('alert')
    expect(screen.getByText(secondPrompt.prompt)).toBeInTheDocument()
    expect(screen.queryByText(firstPrompt.prompt)).not.toBeInTheDocument()
    expect(screen.queryByText('Recording conversation')).not.toBeInTheDocument()
  })

  it('completes three consecutive recording and submission rounds', async () => {
    serviceMocks.submitConversation.mockResolvedValueOnce(secondPrompt).mockResolvedValueOnce(thirdPrompt).mockResolvedValueOnce(fourthPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText(firstPrompt.prompt)

    for (const expectedPrompt of [secondPrompt, thirdPrompt, fourthPrompt]) {
      const doneButton = screen.getByRole('button', { name: 'Done' })
      await waitFor(() => expect(doneButton).toBeEnabled())
      fireEvent.click(doneButton)
      expect(await screen.findByText(expectedPrompt.prompt)).toBeInTheDocument()
    }

    expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(3)
    await screen.findByText('Recording conversation')
    await waitFor(() => expect(MockMediaRecorder.instances).toHaveLength(4))
  })

  it('explains an expired session and allows ending it without exposing the credential', async () => {
    serviceMocks.submitConversation.mockRejectedValueOnce(new ConversationServiceError(403, 'authorization'))
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    const done = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(done).toBeEnabled())
    fireEvent.click(done)
    expect((await screen.findAllByText('Your session is no longer available. Please start a new session.')).length).toBeGreaterThan(0)
    expect(screen.queryByText('fictional-session-token')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    await screen.findByText('Thank you for sharing together.')
    expect(serviceMocks.endSession).toHaveBeenCalledWith('S001', expect.objectContaining({ voiceAccessToken: 'fictional-session-token' }))
    serviceMocks.startSession.mockResolvedValueOnce({ ...firstPrompt, sessionId: 'S002', voiceAccessToken: 'new-fictional-token' })
    fireEvent.click(screen.getByRole('button', { name: 'Return to Home' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText('Recording conversation')
    const newDone = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(newDone).toBeEnabled())
    fireEvent.click(newDone)
    await waitFor(() => expect(serviceMocks.submitConversation).toHaveBeenLastCalledWith('S002', 'R001', expect.any(Array), expect.objectContaining({ voiceAccessToken: 'new-fictional-token' })))
  })

  it('submits separate pause and resume recording segments together', async () => {
    serviceMocks.submitConversation.mockResolvedValue(secondPrompt)
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText(firstPrompt.prompt)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Pause' })).toBeEnabled())

    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    expect(await screen.findByText('Recording paused.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Resume' }))
    await screen.findByText('Recording conversation')

    const doneButton = screen.getByRole('button', { name: 'Done' })
    await waitFor(() => expect(doneButton).toBeEnabled())
    fireEvent.click(doneButton)
    await waitFor(() => expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(1))
    expect(serviceMocks.submitConversation.mock.calls[0][2]).toHaveLength(2)
  })

  it('keeps only completed-round debug results, clears them, and never requests inference on tab changes', async () => {
    serviceMocks.submitConversation.mockResolvedValueOnce({ ...secondPrompt, developmentDebug: roundDebug('R001') }).mockResolvedValueOnce({ ...thirdPrompt, developmentDebug: roundDebug('R002') }).mockResolvedValueOnce({ ...fourthPrompt, developmentDebug: roundDebug('R003') })
    render(<App />)
    fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
    await screen.findByText(firstPrompt.prompt)
    for (const [next, round] of [[secondPrompt, 'R001'], [thirdPrompt, 'R002'], [fourthPrompt, 'R003']] as const) {
      const done = screen.getByRole('button', { name: 'Done' })
      await waitFor(() => expect(done).toBeEnabled())
      fireEvent.click(done)
      await screen.findByText(next.prompt)
      const summary = await screen.findByText(/Developer Panel/)
      if (!summary.parentElement?.hasAttribute('open')) fireEvent.click(summary)
      expect(await screen.findByText(`Fictional completed ${round}`)).toBeInTheDocument()
    }
    fireEvent.click(screen.getByRole('tab', { name: 'Aggregate Transcript' }))
    expect(screen.getByText('Fictional transcript R003')).toBeInTheDocument()
    expect(screen.queryByText('Fictional transcript R001')).not.toBeInTheDocument()
    expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(3)
    fireEvent.click(screen.getByRole('button', { name: 'Clear Results' }))
    expect(screen.queryByText('Fictional transcript R003')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    await screen.findByText('Thank you for sharing together.')
    fireEvent.click(screen.getByRole('button', { name: 'Return to Home' }))
    expect(screen.queryByText('Fictional completed R003')).not.toBeInTheDocument()
  })
})
