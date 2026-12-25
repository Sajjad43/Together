from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from models.annotated_transcript import AnnotatedTranscript, AnnotatedUtterance
from services.session_service import InMemorySessionService
from services.transcript_alignment import _attribution, llm_ready
from services.voice_profiles import VoiceProfileService
from services.transcript_alignment import align_transcript, scope_intervals
from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
from contextlib import asynccontextmanager
import asyncio


def test_aliases_follow_registration_not_speaking_order_or_names():
    store = InMemorySessionService(); profiles = VoiceProfileService(store)
    session = store.start_session().session_id
    one = profiles.create_participant(session, 'Name A').participant_id
    two = profiles.create_participant(session, 'Name B').participant_id
    aliases = store.participant_aliases(session)
    def utterance(pid, text):
        return AnnotatedUtterance('segment_01', 'speaker', pid, 'private name', 'MATCHED', text=text, attribution_status='RELIABLE')
    forward = AnnotatedTranscript(session, 'R1', 'first second', (utterance(one, 'first'), utterance(two, ' second')))
    reverse = AnnotatedTranscript(session, 'R2', 'second first', (utterance(two, 'second'), utterance(one, ' first')))
    assert llm_ready(forward, aliases) == 'P01: first\nP02: second'
    assert llm_ready(reverse, aliases) == 'P02: second\nP01: first'
    assert 'private name' not in llm_ready(reverse, aliases)
    assert llm_ready(forward).startswith('Unknown_01:')
    # A silent registered person still owns their alias.
    profiles.remove_participant(session, one)
    three = profiles.create_participant(session, 'Name C').participant_id
    assert store.participant_aliases(session) == {two: 'P02', three: 'P03'}
    assert llm_ready(forward, store.participant_aliases(session)).startswith('Unknown_01:')


def test_aliases_are_isolated_and_cleared_on_end_and_expiration():
    store = InMemorySessionService(); profiles = VoiceProfileService(store)
    a = store.start_session().session_id; b = store.start_session().session_id
    pa = profiles.create_participant(a).participant_id; pb = profiles.create_participant(b).participant_id
    assert store.participant_aliases(a) == {pa: 'P01'}
    assert store.participant_aliases(b) == {pb: 'P01'}
    old = store._sessions[a]
    store.end_session(a)
    assert old.participant_aliases == {}
    with pytest.raises(HTTPException): store.participant_aliases(a)
    expired = store._sessions[b]; expired.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    store.cleanup_expired_sessions()
    assert expired.participant_aliases == {}
    with pytest.raises(HTTPException): store.participant_aliases(b)


def test_boundary_guard_only_uses_distinct_detected_speakers():
    intervals = [{'speaker': 'A', 'source_segment_index': 1, 'start': 0., 'end': 1.},
                 {'speaker': 'B', 'source_segment_index': 1, 'start': 1.1, 'end': 2.}]
    assert _attribution(.8, .98, 1, intervals)[-1] == 'RELIABLE'
    assert _attribution(.8, .98, 1, intervals, .15)[-1] == 'AMBIGUOUS'
    assert _attribution(.1, .2, 1, intervals, .15)[-1] == 'RELIABLE'
    assert _attribution(.8, .98, 1, intervals[:1], .15)[-1] == 'RELIABLE'


def test_boundary_guard_prevents_assignment_of_a_near_boundary_word():
    transcript = TranscriptionResult('completed', 'en', 2., .1, 'Hi.',
        (TranscriptSegment(1, .8, .98, 'Hi.'),), (TranscriptWord(1, 0, ' Hi.', .8, .98, .9),), (2.,))
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': 1.}, {'speaker': 'B', 'start': 1.1, 'end': 2.}], (2.,))
    matches = [{'speaker_label': 'segment_01::A', 'participant_id': 'person', 'display_name': 'Private', 'match_status': 'MATCHED'}]
    normal = align_transcript('s', 'r', transcript, intervals, matches)
    guarded = align_transcript('s', 'r', transcript, intervals, matches, boundary_guard_seconds=.15)
    assert normal.utterances[0].participant_id == 'person'
    assert guarded.utterances[0].participant_id is None
    assert guarded.utterances[0].attribution_status == 'AMBIGUOUS'
    assert guarded.aggregate_transcript == normal.aggregate_transcript


def test_round_processing_uses_registration_aliases_even_when_order_changes(monkeypatch):
    from services import conversation_processing as processing
    from services.diarization_config import DiarizationConfig
    from services.session_service import session_service
    from services.voice_profiles import voice_profile_service
    session_service.clear_for_tests()
    session = session_service.start_session().session_id
    one = voice_profile_service.create_participant(session, 'Alice').participant_id
    two = voice_profile_service.create_participant(session, 'Bob').participant_id
    calls = []
    async def diarize(_files, _config):
        return {'durations': [2.], 'intervals': [{'speaker': 'A', 'start': 0., 'end': 1.}, {'speaker': 'B', 'start': 1., 'end': 2.}], 'processing_seconds': .1}
    async def match(_session, _files, _intervals):
        ids = (one, two) if not calls else (two, one)
        calls.append(True)
        return 'completed', [{'speaker_label': f'segment_01::{label}', 'participant_id': pid, 'display_name': 'private', 'match_status': 'MATCHED'} for label, pid in zip(('A', 'B'), ids)]
    @asynccontextmanager
    async def paused(): yield
    monkeypatch.setattr(processing, 'diarize', diarize)
    monkeypatch.setattr(processing, 'match_round', match)
    monkeypatch.setattr(processing.voice_worker, 'pause_for_diarization', paused)
    monkeypatch.setenv('TRANSCRIPT_BOUNDARY_GUARD_SECONDS', '0')
    transcription = TranscriptionResult('completed', 'en', 2., .1, 'First. Second.',
        (TranscriptSegment(1, .1, .9, 'First.'), TranscriptSegment(1, 1.1, 1.9, 'Second.')),
        (TranscriptWord(1, 0, ' First.', .1, .9, .9), TranscriptWord(1, 1, ' Second.', 1.1, 1.9, .9)), (2.,))
    config = DiarizationConfig(True, 'auto', None, 1, 5, False, 5.)
    try:
        first = asyncio.run(processing.process_round(session, 'R1', 'q', transcription, [object()], config, 0))
        second = asyncio.run(processing.process_round(session, 'R2', 'q', transcription, [object()], config, 0))
        assert first.llm_ready_transcript == 'P01: First.\nP02: Second.'
        assert second.llm_ready_transcript == 'P02: First.\nP01: Second.'
    finally:
        session_service.clear_for_tests()
