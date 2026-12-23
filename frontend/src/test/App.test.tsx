import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConversationResponse } from '../types/conversation'

const serviceMocks = vi.hoisted(() => ({
  startSession: vi.fn(),
  submitConversation: vi.fn(),
  skipQuestion: vi.fn(),
  endSession: vi.fn(),
}))

vi.mock('../services/conversationService', () => ({
  conversationService: serviceMocks,
}))

import App from '../App'

const firstPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R001', topic: 'Physical activity', context: 'Your family was more active on Saturday than on other days this week.', prompt: 'What was different about Saturday for each of you?' }
const secondPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R002', topic: 'Physical activity', context: 'You mentioned spending time outdoors.', prompt: 'How did spending that afternoon together feel for each of you?' }
const thirdPrompt: ConversationResponse = { sessionId: 'S001', roundId: 'R003', topic: 'Physical activity', context: 'You mentioned spending time outdoors.', prompt: "What did you learn from hearing each other's experiences?" }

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
    expect(await screen.findByRole('button', { name: /Generating your next question/ })).toBeDisabled()
    expect(MockMediaRecorder.instances[0].state).toBe('inactive')
    await waitFor(() => expect(serviceMocks.submitConversation).toHaveBeenCalledTimes(1))
    resolveSubmission?.(secondPrompt)
    expect(await screen.findByText(secondPrompt.prompt)).toBeInTheDocument()
    expect(serviceMocks.submitConversation).toHaveBeenCalledWith('S001', 'R001', expect.any(Array), expect.objectContaining({ requestId: expect.stringContaining('R001:') }))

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

    fireEvent.click(screen.getByRole('button', { name: 'Skip Question' }))
    expect(await screen.findByText(thirdPrompt.prompt)).toBeInTheDocument()
    expect(serviceMocks.skipQuestion).toHaveBeenCalledWith('S001', 'R002', expect.objectContaining({ requestId: expect.stringContaining('R002:') }))

    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    expect(await screen.findByText('Thank you for sharing together.')).toBeInTheDocument()
    expect(serviceMocks.endSession).toHaveBeenCalledWith('S001', expect.any(Object))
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
    expect(await screen.findByRole('button', { name: /Generating your next question/ })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
    expect(await screen.findByText('Thank you for sharing together.')).toBeInTheDocument()
    resolveSubmission?.(secondPrompt)
    await waitFor(() => expect(screen.queryByText(secondPrompt.prompt)).not.toBeInTheDocument())
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1)
  })
})
