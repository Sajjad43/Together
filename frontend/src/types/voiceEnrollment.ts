export type EnrollmentStatus = 'not_enrolled' | 'recording' | 'processing' | 'enrolled' | 'declined' | 'failed'
export type EnrollmentParticipant = { id: string; label: string; color: string; icon: number; status: EnrollmentStatus }
export type EnrollmentResult = { participantId: string; success: boolean; simulated: true }
export type EnrollmentConfiguration = { durationSeconds: number; maxParticipants: number; mockOutcome: 'success' | 'failure' }
