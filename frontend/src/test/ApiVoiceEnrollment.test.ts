import { afterEach, expect, it, vi } from 'vitest'
import { createApiVoiceEnrollmentService } from '../services/apiVoiceEnrollmentService'

afterEach(() => vi.unstubAllGlobals())

it('sends session-scoped participant and audio fields and accepts only a server response', async () => {
  const participant = { participant_id: 'P1', display_name: 'Sam', status: 'ENROLLED', enrolled_at: null }
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => participant })
  vi.stubGlobal('fetch', fetchMock)
  const service = createApiVoiceEnrollmentService('S1', 'secret')
  const result = await service.enroll('P1', 'Sam', new Blob(['audio'], { type: 'audio/webm' }), new AbortController().signal)
  expect(result).toEqual(participant)
  const [path, options] = fetchMock.mock.calls[0]
  expect(path).toBe('/api/voice/enroll')
  expect(options.headers).toMatchObject({ 'X-Session-ID': 'S1', 'X-Voice-Session-Token': 'secret' })
  expect(options.body.get('session_id')).toBe('S1')
  expect(options.body.get('participant_id')).toBe('P1')
  expect(options.body.get('display_name')).toBe('Sam')
  expect(options.body.get('audio_file')).toBeInstanceOf(Blob)
})
