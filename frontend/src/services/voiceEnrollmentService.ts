import type { EnrollmentParticipant, EnrollmentResult } from '../types/voiceEnrollment'

export interface VoiceEnrollmentService {
  createParticipants(count: number): EnrollmentParticipant[]
  enrollParticipant(id: string, audio: Blob, options: { signal: AbortSignal; outcome: 'success' | 'failure' }): Promise<EnrollmentResult>
  getEnrollmentStatus(): EnrollmentParticipant[]
  declineEnrollment(id: string): void
  removeEnrollment(id: string): void
  clearEnrollmentProfiles(): void
}
