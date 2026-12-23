export type AudioSegment = { blob: Blob; mimeType: string }

export type ConversationResponse = {
  sessionId: string
  roundId: string
  topic: string
  context: string
  prompt: string
}

export type RequestOptions = {
  signal?: AbortSignal
  requestId?: string
}

export interface ConversationService {
  startSession(options?: RequestOptions): Promise<ConversationResponse>
  submitConversation(sessionId: string, roundId: string, audioSegments: readonly AudioSegment[], options?: RequestOptions): Promise<ConversationResponse | null>
  skipQuestion(sessionId: string, roundId: string, options?: RequestOptions): Promise<ConversationResponse | null>
  endSession(sessionId: string, options?: RequestOptions): Promise<void>
}
