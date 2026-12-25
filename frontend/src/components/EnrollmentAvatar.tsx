import { Circle, Diamond, Flower2, Heart, Star } from 'lucide-react'
import type { EnrollmentParticipant } from '../types/voiceEnrollment'

const icons = [Heart, Star, Flower2, Diamond, Circle]
export function EnrollmentAvatar({ person }: { person: EnrollmentParticipant }) {
  const Icon = icons[person.icon] ?? Circle
  return <span className="enrollment-avatar" style={{ backgroundColor: person.color }} aria-hidden="true"><Icon size={25} strokeWidth={2.4} /></span>
}

export function enrollmentStatus(status: EnrollmentParticipant['status']) {
  return ({ not_enrolled: 'Not enrolled', recording: 'Recording', processing: 'Processing', enrolled: 'Practice complete', declined: 'Continuing without enrollment', failed: 'Try again' })[status]
}
