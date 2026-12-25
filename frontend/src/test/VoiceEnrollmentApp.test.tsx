import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

const service = vi.hoisted(() => {
  vi.stubEnv('VITE_VOICE_ENROLLMENT_ENABLED', 'true')
  vi.stubEnv('VITE_USE_MOCK_API', 'true')
  return { startSession: vi.fn(), endSession: vi.fn(), submitConversation: vi.fn(), skipQuestion: vi.fn() }
})
vi.mock('../services/conversationService', () => ({ conversationService: service }))
import App from '../App'

class FakeRecorder {
  static isTypeSupported = () => true
  state: RecordingState = 'inactive'
  mimeType = 'audio/webm'
  ondataavailable: ((event: BlobEvent) => void) | null = null
  onstop: (() => void) | null = null
  onerror: (() => void) | null = null
  start() { this.state = 'recording' }
  stop() { this.state = 'inactive'; this.onstop?.() }
}

beforeEach(() => {
  vi.stubGlobal('MediaRecorder', FakeRecorder)
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop: vi.fn() }] })) } })
  service.startSession.mockResolvedValue({ sessionId: 'S1', roundId: 'R1', topic: 'Family', context: 'A little context.', prompt: 'What did you enjoy?' })
  service.endSession.mockResolvedValue(undefined)
})

it('starts a family conversation after optional enrollment and resets for a new session', async () => {
  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
  expect(await screen.findByText('Who is joining today?')).toBeInTheDocument()
  expect(navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  fireEvent.click(screen.getByRole('button', { name: 'Continue without voice enrollment' }))
  fireEvent.click(screen.getByRole('button', { name: 'Start Family Conversation' }))
  expect(await screen.findByText('What did you enjoy?')).toBeInTheDocument()
  await waitFor(() => expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1))
  fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Return to Home' }))
  fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
  expect(await screen.findByText('Who is joining today?')).toBeInTheDocument()
})
