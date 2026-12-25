import { useVoiceEnrollment } from '../hooks/useVoiceEnrollment'
import { EnrollmentCompleteScreen } from '../screens/EnrollmentCompleteScreen'
import { EnrollmentIntroduction } from '../screens/EnrollmentIntroduction'
import { IndividualVoiceEnrollment } from '../screens/IndividualVoiceEnrollment'
import { ParticipantSelectionScreen } from '../screens/ParticipantSelectionScreen'
import { VoiceEnrollmentScreen } from '../screens/VoiceEnrollmentScreen'
import type { EnrollmentConfiguration } from '../types/voiceEnrollment'

export function VoiceEnrollmentFlow({ config, onBack, onStart }: { config: EnrollmentConfiguration; onBack: () => void; onStart: () => void }) {
  const flow = useVoiceEnrollment(config)
  return <main className="enrollment-screen"><span className="brand"><span className="brand__mark" aria-hidden="true">t</span><span>Together</span></span>{flow.screen === 'selection' && <ParticipantSelectionScreen count={flow.count} max={config.maxParticipants} onSelect={flow.setCount} onContinue={() => flow.selectCount(flow.count)} onBack={onBack} />}{flow.screen === 'introduction' && <EnrollmentIntroduction onBegin={() => flow.setScreen('overview')} onSkip={flow.declineAll} onBack={() => flow.setScreen('selection')} />}{flow.screen === 'overview' && <VoiceEnrollmentScreen participants={flow.participants} onOpen={flow.openPerson} onDecline={flow.decline} onRemove={flow.remove} onContinue={() => flow.setScreen('complete')} onBack={() => flow.setScreen('introduction')} />}{flow.screen === 'individual' && flow.current && <IndividualVoiceEnrollment person={flow.current} phase={flow.phase} remaining={flow.remaining} duration={config.durationSeconds} error={flow.error} onStart={() => void flow.start()} onBack={flow.backToOverview} onDecline={() => flow.decline(flow.current!.id)} onDiscard={flow.discard} />}{flow.screen === 'complete' && <EnrollmentCompleteScreen participants={flow.participants} onReview={() => flow.setScreen('overview')} onStart={() => { flow.reset(); onStart() }} />}</main>
}
