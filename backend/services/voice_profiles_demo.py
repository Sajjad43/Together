"""Local lifecycle demonstration with synthetic vectors, never prints vectors."""
from services.session_service import InMemorySessionService
from services.voice_profiles import VoiceProfileService


def main():
    sessions = InMemorySessionService()
    profiles = VoiceProfileService(sessions)
    session = sessions.start_session()
    try:
        participants = [profiles.create_participant(session.session_id) for _ in range(4)]
        for index, participant in enumerate(participants[:3]):
            vector = [0.0] * 256
            vector[index] = 1.0
            operation = profiles.begin_enrollment(session.session_id, participant.participant_id)
            profiles.enroll_participant(session.session_id, participant.participant_id, vector, model_id=profiles._model_id(), operation_id=operation)
        profiles.decline_enrollment(session.session_id, participants[3].participant_id)
        print('Participants:', len(profiles.get_enrollment_status(session.session_id)))
        print('Enrollment statuses:', ', '.join(item.status.value for item in profiles.get_enrollment_status(session.session_id)))
        for index in range(3):
            session = sessions.submit_round(session.session_id, session.round_id)
            print(f'After round {index + 1}: {len(profiles.get_enrolled_profiles(session.session_id))} enrolled profiles')
        profiles.revoke_enrollment(session.session_id, participants[0].participant_id)
        print('After revocation:', len(profiles.get_enrolled_profiles(session.session_id)), 'enrolled profiles')
        sessions.end_session(session.session_id)
        print('Session ended; profile references in session store:', sum(len(item.voice_profiles) for item in sessions._sessions.values()))
    finally:
        sessions.shutdown()


if __name__ == '__main__':
    main()
