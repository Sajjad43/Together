import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => {
  vi.stubEnv('VITE_USE_MOCK_API', 'false')
  vi.stubEnv('VITE_VOICE_ENROLLMENT_ENABLED', 'true')
  return {
    conversation: { startSession: vi.fn(), endSession: vi.fn(), submitConversation: vi.fn(), skipQuestion: vi.fn() },
    voice: { create: vi.fn(), status: vi.fn(), decline: vi.fn(), remove: vi.fn(), rename: vi.fn(), enroll: vi.fn() },
    factory: vi.fn(),
  }
})
vi.mock('../services/conversationService', () => ({ conversationService: mocks.conversation }))
vi.mock('../services/apiVoiceEnrollmentService', async (original) => ({ ...await original<object>(), createApiVoiceEnrollmentService: (...args: unknown[]) => { mocks.factory(...args); return mocks.voice } }))
import App from '../App'

it('hands the prepared session from live enrollment to the conversation and ends that same session', async () => {
  const person = { participant_id: 'P1', display_name: 'Emma', status: 'NOT_ENROLLED', enrolled_at: null }
  mocks.conversation.startSession.mockResolvedValue({ sessionId: 'S1', voiceAccessToken: 'token', roundId: 'R1', topic: 'Family', context: 'Context', prompt: 'A question?' })
  mocks.conversation.endSession.mockResolvedValue(undefined)
  mocks.voice.create.mockResolvedValue(person)
  mocks.voice.decline.mockResolvedValue({ ...person, status: 'DECLINED' })
  mocks.voice.status.mockResolvedValue([{ ...person, status: 'DECLINED' }])
  class Recorder {
    static isTypeSupported = () => true
    state: RecordingState = 'inactive'
    mimeType = 'audio/webm'
    ondataavailable = null
    onstop: (() => void) | null = null
    onerror = null
    start() { this.state = 'recording' }
    stop() { this.state = 'inactive'; this.onstop?.() }
  }
  vi.stubGlobal('MediaRecorder', Recorder)
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop: vi.fn() }] })) } })
  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: 'Start Conversation' }))
  await screen.findByText('Who is joining today?')
  expect(mocks.factory).toHaveBeenCalledWith('S1', 'token')
  fireEvent.change(screen.getByLabelText('Preferred name'), { target: { value: 'Emma' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add family member' }))
  await screen.findByDisplayValue('Emma')
  fireEvent.click(screen.getByRole('button', { name: /Continue to voice enrollment/ }))
  fireEvent.click(screen.getByRole('button', { name: /Skip\s*Emma/ }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  await screen.findByText('Ready to begin?')
  fireEvent.click(screen.getByRole('button', { name: 'Start family conversation' }))
  await screen.findByText('A question?')
  await screen.findByText('Recording conversation')
  fireEvent.click(screen.getByRole('button', { name: 'End Session' }))
  expect(mocks.conversation.endSession).toHaveBeenCalledWith('S1', expect.any(Object))
  vi.unstubAllGlobals()
})
