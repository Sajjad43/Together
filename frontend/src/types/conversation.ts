export type AudioSegment = { blob: Blob; mimeType: string }

export type DevelopmentDebug = {
  session_id: string; round_id: string; question: string; topic: string
  audio_duration_seconds: number; audio_segment_count: number
  transcription_model?: string; diarization_model?: string; diarization_enabled: boolean
  speaker_mode?: string; configured_speakers?: number; detected_speakers?: number
  transcription_status: string; diarization_status: string; fallback_status?: string
  transcript: string; word_count: number
  segments: { source_segment_index: number; start_seconds: number; end_seconds: number; text: string }[]
  words: { text: string; start_seconds?: number; end_seconds?: number; probability?: number; source_segment_index: number }[]
  turns: { speaker: string; start?: number; end?: number; duration?: number; text: string; word_count: number; uncertain: boolean }[]
  speaker_intervals: { speaker: string; start: number; end: number }[]
  speaking_duration_per_speaker: Record<string, number>; word_count_per_speaker: Record<string, number>
  unassigned_word_count: number; ambiguous_word_count: number
  audio_validation_seconds?: number; audio_upload_seconds?: number; transcription_seconds?: number
  diarization_seconds?: number; alignment_seconds?: number; backend_seconds?: number
  frontend_wait_seconds?: number
}

export type ConversationResponse = {
  sessionId: string
  roundId: string
  topic: string
  context: string
  prompt: string
  /** Session-scoped credential kept only in memory. */
  voiceAccessToken?: string
  /** Present only when both local development transcript safeguards are enabled. */
  developmentTranscript?: string
  developmentDebug?: DevelopmentDebug
}

export type RequestOptions = {
  signal?: AbortSignal
  requestId?: string
  timeoutMs?: number
  voiceAccessToken?: string
}

export interface ConversationService {
  startSession(options?: RequestOptions): Promise<ConversationResponse>
  submitConversation(sessionId: string, roundId: string, audioSegments: readonly AudioSegment[], options?: RequestOptions): Promise<ConversationResponse | null>
  skipQuestion(sessionId: string, roundId: string, options?: RequestOptions): Promise<ConversationResponse | null>
  endSession(sessionId: string, options?: RequestOptions): Promise<void>
}
