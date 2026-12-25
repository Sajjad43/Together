export type ServerVoiceStatus = 'NOT_ENROLLED' | 'ENROLLING' | 'ENROLLED' | 'DECLINED' | 'FAILED' | 'REVOKED'
export type ServerParticipant = { participant_id: string; display_name: string | null; status: ServerVoiceStatus; enrolled_at: string | null }
export class VoiceEnrollmentError extends Error {
  readonly code: 'expired' | 'invalid_audio' | 'unavailable' | 'timeout' | 'failed'

  constructor(code: 'expired' | 'invalid_audio' | 'unavailable' | 'timeout' | 'failed') {
    super('Voice enrollment could not be completed.')
    this.code = code
  }
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? ''
const timeoutMs = 150_000 // Backend voice worker allows up to 120 seconds.

export function createApiVoiceEnrollmentService(sessionId: string, token: string) {
  const headers = { 'X-Session-ID': sessionId, 'X-Voice-Session-Token': token }
  async function request(path: string, init: RequestInit = {}, signal?: AbortSignal, timeout = 20_000): Promise<unknown> {
    const controller = new AbortController()
    const abort = () => controller.abort(signal?.reason)
    if (signal?.aborted) abort()
    else signal?.addEventListener('abort', abort, { once: true })
    const timer = window.setTimeout(() => controller.abort(new DOMException('Timed out', 'TimeoutError')), timeout)
    try {
      const response = await fetch(`${API_BASE}${path}`, { ...init, headers: { ...headers, ...init.headers }, signal: controller.signal })
      if (!response.ok) {
        const code = response.status === 410 || response.status === 404 || response.status === 403 ? 'expired' : response.status === 422 || response.status === 415 || response.status === 413 ? 'invalid_audio' : response.status === 503 ? 'unavailable' : response.status === 504 ? 'timeout' : 'failed'
        throw new VoiceEnrollmentError(code)
      }
      return response.status === 204 ? null : await response.json()
    } catch (error) {
      if (error instanceof VoiceEnrollmentError) throw error
      if (signal?.aborted) throw new DOMException('Cancelled', 'AbortError')
      if (controller.signal.aborted) throw new VoiceEnrollmentError('timeout')
      throw new VoiceEnrollmentError('unavailable')
    } finally { window.clearTimeout(timer); signal?.removeEventListener('abort', abort) }
  }
  function participant(value: unknown): ServerParticipant {
    const item = value as Partial<ServerParticipant> | null
    if (!item || typeof item.participant_id !== 'string' || !['NOT_ENROLLED', 'ENROLLING', 'ENROLLED', 'DECLINED', 'FAILED', 'REVOKED'].includes(item.status ?? '') || (item.display_name !== null && typeof item.display_name !== 'string')) throw new VoiceEnrollmentError('failed')
    return item as ServerParticipant
  }
  return {
    async create(name: string) { return participant(await request('/api/voice/participant', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ display_name: name }) })) },
    async rename(id: string, name: string) { return participant(await request(`/api/voice/participant/${encodeURIComponent(id)}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ display_name: name }) })) },
    async decline(id: string) { return participant(await request(`/api/voice/participant/${encodeURIComponent(id)}/decline`, { method: 'POST' })) },
    async remove(id: string) { await request(`/api/voice/participant/${encodeURIComponent(id)}`, { method: 'DELETE' }) },
    async status() { const result = await request('/api/voice/status') as { participants?: unknown }; if (!Array.isArray(result?.participants)) throw new VoiceEnrollmentError('failed'); return result.participants.map(participant) },
    async enroll(id: string, name: string, audio: Blob, signal: AbortSignal) {
      const form = new FormData()
      form.append('session_id', sessionId); form.append('participant_id', id); form.append('display_name', name)
      const extension = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('mp4') ? 'm4a' : audio.type.includes('wav') ? 'wav' : 'webm'
      form.append('audio_file', audio, `voice.${extension}`)
      return participant(await request('/api/voice/enroll', { method: 'POST', body: form }, signal, timeoutMs))
    },
  }
}
