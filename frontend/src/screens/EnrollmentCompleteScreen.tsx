import { EnrollmentAvatar, enrollmentStatus } from '../components/EnrollmentAvatar'
import type { EnrollmentParticipant } from '../types/voiceEnrollment'

export function EnrollmentCompleteScreen({ participants, onStart, onReview }: { participants: EnrollmentParticipant[]; onStart: () => void; onReview: () => void }) {
  const enrolled = participants.filter((person) => person.status === 'enrolled').length
  return <section className="enrollment-page" aria-labelledby="complete-title"><p className="eyebrow">Practice complete · simulation</p><h1 id="complete-title">Everyone is ready.</h1><p className="enrollment-description">{enrolled} practice recordings complete · {participants.length - enrolled} continuing without enrollment</p><div className="enrollment-complete-list">{participants.map((person) => <div key={person.id}><EnrollmentAvatar person={person} /><strong>{person.label}</strong><span>{enrollmentStatus(person.status)}</span></div>)}</div><p className="enrollment-hint">No voice profiles were created. The conversation will be recorded as described on the welcome screen.</p><div className="enrollment-actions"><button className="button button--quiet" onClick={onReview}>Review enrollment</button><button className="button button--start" onClick={onStart}>Start Family Conversation</button></div></section>
}
