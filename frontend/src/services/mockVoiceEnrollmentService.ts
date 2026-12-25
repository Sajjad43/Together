import type { VoiceEnrollmentService } from './voiceEnrollmentService'
import type { EnrollmentParticipant, EnrollmentResult } from '../types/voiceEnrollment'

const colors = ['#35705d', '#765381', '#aa592d', '#355f93', '#8a5059']

export function createMockVoiceEnrollmentService(): VoiceEnrollmentService {
  let participants: EnrollmentParticipant[] = []
  const update = (id: string, status: EnrollmentParticipant['status']) => { participants = participants.map((person) => person.id === id ? { ...person, status } : person) }
  return {
    createParticipants(count) {
      participants = Array.from({ length: count }, (_, index) => ({ id: `member-${index + 1}`, label: `Member ${index + 1}`, color: colors[index], icon: index, status: 'not_enrolled' }))
      return participants.map((person) => ({ ...person }))
    },
    enrollParticipant(id, audio, { signal, outcome }) {
      // This mock checks only that there are bytes; it does not listen or create a profile.
      const hasAudio = audio.size > 0
      return new Promise<EnrollmentResult>((resolve, reject) => {
        if (signal.aborted) { reject(new DOMException('Cancelled', 'AbortError')); return }
        const abort = () => { window.clearTimeout(timer); reject(new DOMException('Cancelled', 'AbortError')) }
        const timer = window.setTimeout(() => {
          signal.removeEventListener('abort', abort)
          const success = hasAudio && outcome === 'success'
          update(id, success ? 'enrolled' : 'failed')
          resolve({ participantId: id, success, simulated: true })
        }, 2000)
        signal.addEventListener('abort', abort, { once: true })
      })
    },
    getEnrollmentStatus: () => participants.map((person) => ({ ...person })),
    declineEnrollment: (id) => update(id, 'declined'),
    removeEnrollment: (id) => update(id, 'not_enrolled'),
    clearEnrollmentProfiles: () => { participants = [] },
  }
}
