"""Synthetic vectors test storage/lifecycle, not speaker-identification accuracy."""
import asyncio
import json
import math
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
from models.voice_enrollment import EnrollmentStatus
from services.session_service import InMemorySessionService, session_service
from services.voice_profiles import VoiceProfileService

MODEL = 'community1-wespeaker-sha256:' + 'a' * 64
VECTOR = [1.0] + [0.0] * 255


@pytest.fixture
def store():
    sessions = InMemorySessionService()
    profiles = VoiceProfileService(sessions, expected_model_id=MODEL)
    yield sessions, profiles
    sessions.shutdown()


def enrolled(store, session_id, vector=VECTOR):
    _, profiles = store
    participant = profiles.create_participant(session_id)
    token = profiles.begin_enrollment(session_id, participant.participant_id)
    status = profiles.enroll_participant(session_id, participant.participant_id, vector, model_id=MODEL, operation_id=token)
    return participant.participant_id, status


def test_create_enroll_and_retrieve_internal_profile(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant, status = enrolled(store, session.session_id)
    assert status.status is EnrollmentStatus.ENROLLED
    profile = profiles.get_profile(session.session_id, participant)
    assert profile.dimensions == 256 and profile.model_revision == 'a' * 64
    assert profile.embedding_view().readonly and profile.embedding_view()[0] == 1
    assert len(profiles.get_enrolled_profiles(session.session_id)) == 1


@pytest.mark.parametrize('vector,model,revision', [
    ([1.] * 255, MODEL, None), ([0.] * 256, MODEL, None), ([2.] + [0.] * 255, MODEL, None),
    ([math.nan] + [0.] * 255, MODEL, None), ([True] + [0.] * 255, MODEL, None),
    (VECTOR, 'different-model', None), (VECTOR, MODEL, 'incorrect-revision'),
])
def test_reject_invalid_embedding_and_mark_failed(store, vector, model, revision):
    sessions, profiles = store
    session = sessions.start_session()
    participant = profiles.create_participant(session.session_id).participant_id
    operation = profiles.begin_enrollment(session.session_id, participant)
    with pytest.raises(ValueError):
        profiles.enroll_participant(session.session_id, participant, vector, model_id=model, model_revision=revision, operation_id=operation)
    assert profiles.get_enrollment_status(session.session_id)[0].status is EnrollmentStatus.FAILED


def test_replace_decline_revoke_and_stale_view_is_cleared(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant, _ = enrolled(store, session.session_id)
    old_view = profiles.get_profile(session.session_id, participant).embedding_view()
    token = profiles.begin_enrollment(session.session_id, participant, replace=True)
    vector = [0., 1.] + [0.] * 254
    profiles.replace_enrollment(session.session_id, participant, vector, model_id=MODEL, operation_id=token)
    assert old_view[0] == 0
    new_view = profiles.get_profile(session.session_id, participant).embedding_view()
    profiles.revoke_enrollment(session.session_id, participant)
    assert new_view[1] == 0
    assert profiles.get_enrollment_status(session.session_id)[0].status is EnrollmentStatus.REVOKED
    other = profiles.create_participant(session.session_id).participant_id
    assert profiles.decline_enrollment(session.session_id, other).status is EnrollmentStatus.DECLINED


def test_failed_or_cancelled_replacement_preserves_original(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant, _ = enrolled(store, session.session_id)
    token = profiles.begin_enrollment(session.session_id, participant, replace=True)
    with pytest.raises(ValueError): profiles.replace_enrollment(session.session_id, participant, [0.] * 256, model_id=MODEL, operation_id=token)
    assert profiles.get_profile(session.session_id, participant).embedding_view()[0] == 1
    token = profiles.begin_enrollment(session.session_id, participant, replace=True)
    assert profiles.fail_enrollment(session.session_id, participant, token).status is EnrollmentStatus.ENROLLED


def test_duplicate_enrollment_and_late_result_after_revoke(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant = profiles.create_participant(session.session_id).participant_id
    token = profiles.begin_enrollment(session.session_id, participant)
    with pytest.raises(HTTPException): profiles.replace_enrollment(session.session_id, participant, VECTOR, model_id=MODEL, operation_id=token)
    with pytest.raises(HTTPException) as conflict: profiles.begin_enrollment(session.session_id, participant)
    assert conflict.value.status_code == 409
    profiles.revoke_enrollment(session.session_id, participant)
    with pytest.raises(HTTPException): profiles.enroll_participant(session.session_id, participant, VECTOR, model_id=MODEL, operation_id=token)
    assert profiles.get_enrollment_status(session.session_id)[0].status is EnrollmentStatus.REVOKED


def test_profiles_isolated_and_survive_rounds(store):
    sessions, profiles = store
    one, two = sessions.start_session(), sessions.start_session()
    p1, _ = enrolled(store, one.session_id)
    p2, _ = enrolled(store, two.session_id)
    assert p1 != p2
    with pytest.raises(HTTPException) as denied: profiles.get_profile(two.session_id, p1)
    assert denied.value.status_code == 404
    next_round = sessions.submit_round(one.session_id, one.round_id)
    assert profiles.get_profile(one.session_id, p1).status is EnrollmentStatus.ENROLLED
    assert len(profiles.get_enrolled_profiles(two.session_id)) == 1
    sessions.end_session(one.session_id)
    assert len(profiles.get_enrolled_profiles(two.session_id)) == 1
    with pytest.raises(HTTPException): profiles.create_participant(next_round.session_id)


def test_expiry_and_late_enrollment_cannot_reactivate(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant, _ = enrolled(store, session.session_id)
    view = profiles.get_profile(session.session_id, participant).embedding_view()
    token = profiles.begin_enrollment(session.session_id, participant, replace=True)
    sessions._sessions[session.session_id].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    profiles.cleanup_expired_profiles()
    assert view[0] == 0
    with pytest.raises(HTTPException) as expired:
        profiles.enroll_participant(session.session_id, participant, VECTOR, model_id=MODEL, operation_id=token)
    assert expired.value.status_code == 410


def test_proactive_cleanup_and_shutdown(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setattr(main, 'PROFILE_CLEANUP_INTERVAL_SECONDS', .01)
    profiles = VoiceProfileService(session_service, expected_model_id=MODEL)
    with TestClient(main.app):
        session = session_service.start_session()
        participant, _ = enrolled((session_service, profiles), session.session_id)
        view = profiles.get_profile(session.session_id, participant).embedding_view()
        session_service._sessions[session.session_id].expires_at = datetime.now(UTC) - timedelta(seconds=1)
        import time
        deadline = time.monotonic() + 2
        while session.session_id in session_service._sessions and time.monotonic() < deadline:
            time.sleep(.01)
        assert session.session_id not in session_service._sessions
        assert view[0] == 0
        another = session_service.start_session()
        pid, _ = enrolled((session_service, profiles), another.session_id)
        shutdown_view = profiles.get_profile(another.session_id, pid).embedding_view()
    assert shutdown_view[0] == 0
    assert not session_service._sessions
    assert main.app.state.session_cleanup_task is None


def test_duplicate_background_cleanup_is_rejected():
    async def scenario():
        async with main.lifespan(main.app):
            with pytest.raises(RuntimeError, match='already running'):
                async with main.lifespan(main.app):
                    pass
    asyncio.run(scenario())


def test_sensitive_values_not_in_public_status_repr_json_or_logs(store, caplog):
    sessions, profiles = store
    session = sessions.start_session()
    participant, status = enrolled(store, session.session_id)
    profile = profiles.get_profile(session.session_id, participant)
    public = json.dumps(asdict(status), default=str)
    assert 'embedding' not in public and 'model' not in public
    assert '<redacted>' in repr(profile) and str(VECTOR) not in repr(profile)
    assert str(VECTOR) not in caplog.text
    with pytest.raises(TypeError): json.dumps(profile)
    with pytest.raises(TypeError): asdict(profile)


def test_concurrent_enrollment_and_end_leaves_no_profiles(store):
    sessions, profiles = store
    session = sessions.start_session()
    participant = profiles.create_participant(session.session_id).participant_id
    token = profiles.begin_enrollment(session.session_id, participant)
    gate = threading.Barrier(2)
    def finish():
        gate.wait()
        try: profiles.enroll_participant(session.session_id, participant, VECTOR, model_id=MODEL, operation_id=token)
        except HTTPException as error: assert error.status_code == 410
    def end():
        gate.wait()
        sessions.end_session(session.session_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(finish), pool.submit(end)]
        for future in pending: future.result()
    assert session.session_id not in sessions._sessions
    with pytest.raises(HTTPException): profiles.get_enrollment_status(session.session_id)


@pytest.mark.skipif(not os.getenv('TOGETHER_EMBEDDING_TEST_AUDIO'), reason='Provide an approved fictional or consenting-adult recording')
def test_real_embedding_from_isolated_environment(store):
    root = Path(__file__).resolve().parents[1]
    interpreter = root / '.venv-diarization' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    code = "import json,sys; from diarization.voice_embedding import get_extractor; e=get_extractor().extract_recording(sys.argv[1]); print(json.dumps({'model_id':e.model_id,'vector':e.vector.tolist()}))"
    completed = subprocess.run([str(interpreter), '-c', code, os.environ['TOGETHER_EMBEDDING_TEST_AUDIO']], cwd=root, capture_output=True, text=True, check=True, env={**os.environ, 'HF_HUB_OFFLINE': '1', 'PYTHONUTF8': '1'})
    actual = json.loads(completed.stdout)
    sessions, _ = store
    profiles = VoiceProfileService(sessions)
    session = sessions.start_session()
    participant = profiles.create_participant(session.session_id).participant_id
    token = profiles.begin_enrollment(session.session_id, participant)
    assert profiles.enroll_participant(session.session_id, participant, actual['vector'], model_id=actual['model_id'], operation_id=token).status is EnrollmentStatus.ENROLLED
