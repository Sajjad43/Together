import { mockPrompts } from '../data/mockPrompts'
import type { ConversationResponse, ConversationService, RequestOptions } from '../types/conversation'

const MOCK_DELAY_MS = 3_000
let nextSessionNumber = 1
const promptIndexBySession = new Map<string, number>()
const inFlightRequests = new Map<string, Promise<ConversationResponse | null>>()

function abortError() { return new DOMException('Mock request aborted', 'AbortError') }
function wait(signal?: AbortSignal) { return new Promise<void>((resolve, reject) => { const timer = window.setTimeout(resolve, MOCK_DELAY_MS); signal?.addEventListener('abort', () => { window.clearTimeout(timer); reject(abortError()) }, { once: true }) }) }
function response(sessionId: string, index: number): ConversationResponse { return { sessionId, roundId: `R${String(index + 1).padStart(3, '0')}`, topic: 'Physical activity', context: index === 0 ? 'Your family was more active on Saturday than on other days this week.' : 'You mentioned spending time outdoors.', prompt: mockPrompts[index] } }

function nextPrompt(sessionId: string, roundId: string, options?: RequestOptions) {
  const requestKey = `${sessionId}:${roundId}:${options?.requestId ?? 'next'}`
  const existingRequest = inFlightRequests.get(requestKey)
  if (existingRequest) return existingRequest
  const request = wait(options?.signal).then(() => { const nextIndex = (promptIndexBySession.get(sessionId) ?? 0) + 1; if (nextIndex >= mockPrompts.length) return null; promptIndexBySession.set(sessionId, nextIndex); return response(sessionId, nextIndex) }).finally(() => inFlightRequests.delete(requestKey))
  inFlightRequests.set(requestKey, request)
  return request
}

export const mockConversationService: ConversationService = {
  async startSession(options) { if (options?.signal?.aborted) throw abortError(); const sessionId = `S${String(nextSessionNumber++).padStart(3, '0')}`; promptIndexBySession.set(sessionId, 0); return response(sessionId, 0) },
  submitConversation(sessionId, roundId, _audioSegments, options) { return nextPrompt(sessionId, roundId, options) },
  skipQuestion(sessionId, roundId, options) { return nextPrompt(sessionId, roundId, options) },
  async endSession(sessionId, options) { if (options?.signal?.aborted) throw abortError(); promptIndexBySession.delete(sessionId) },
}
