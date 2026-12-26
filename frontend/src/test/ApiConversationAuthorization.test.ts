import { afterEach, expect, it, vi } from 'vitest'
import { apiConversationService, ConversationServiceError } from '../services/apiConversationService'

const body = { session_id: 'S-fictional', round_id: 'R001', topic: 'Topic', context: 'Context', prompt: 'Question?' }
afterEach(() => vi.unstubAllGlobals())

it('extracts the session token and sends it only in headers for every protected request', async () => {
  const token = 'fictional-memory-token'
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(body), { status: 200, headers: { 'X-Voice-Session-Token': token } }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ...body, round_id: 'R002' }), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ...body, round_id: 'R003' }), { status: 200 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetchMock)
  const session = await apiConversationService.startSession()
  expect(session.voiceAccessToken).toBe(token)
  const options = { voiceAccessToken: session.voiceAccessToken }
  await apiConversationService.submitConversation(session.sessionId, session.roundId, [{ blob: new Blob(['fictional']), mimeType: 'audio/webm' }], options)
  await apiConversationService.skipQuestion(session.sessionId, 'R002', options)
  await apiConversationService.endSession(session.sessionId, options)
  for (const [url, request] of fetchMock.mock.calls.slice(1)) {
    expect(request.headers['X-Voice-Session-Token']).toBe(token)
    expect(url).not.toContain(token)
    if (typeof request.body === 'string') expect(request.body).not.toContain(token)
    if (request.body instanceof FormData) expect([...request.body.values()]).not.toContain(token)
  }
})

it('fails closed if the session token is missing or authorization expires', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(body), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'denied' }), { status: 403 })))
  await expect(apiConversationService.startSession()).rejects.toMatchObject({ code: 'authorization' })
  await expect(apiConversationService.skipQuestion('S-fictional', 'R001', { voiceAccessToken: 'wrong' })).rejects.toBeInstanceOf(ConversationServiceError)
})

it('distinguishes a confirmed backend failure from an uncertain gateway failure', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response('{}', { status: 503, headers: { 'X-Together-Retry-State': 'failed' } }))
    .mockResolvedValueOnce(new Response('{}', { status: 503 })))
  const options = { voiceAccessToken: 'fictional', requestId: 'first' }
  await expect(apiConversationService.skipQuestion('S-fictional', 'R001', options)).rejects.toMatchObject({ code: 'unavailable' })
  await expect(apiConversationService.skipQuestion('S-fictional', 'R001', { ...options, requestId: 'second' })).rejects.toMatchObject({ code: 'failed' })
})
