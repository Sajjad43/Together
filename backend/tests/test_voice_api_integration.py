"""Mock-only voice endpoint and matching integration checks."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
import routes.voice as voice_route
import services.speaker_matching as matching
from services.session_service import InMemorySessionService, session_service
from services.voice_profiles import VoiceProfileService, voice_profile_service
from services.voice_worker_client import VoiceWorkerClient, VoiceWorkerError

MODEL = 'community1-wespeaker-sha256:' + 'a' * 64
VECTOR = [1.0] + [0.0] * 255


@pytest.fixture
def voice_test(monkeypatch, tmp_path):
    session_service.clear_for_tests()
    monkeypatch.setattr(voice_profile_service, '_expected_model_id', MODEL)
    state = {'file_cleaned': False, 'worker_calls': 0}

    @asynccontextmanager
    async def validate(_session, _uploads):
        path = tmp_path / 'temporary-audio'
        path.write_bytes(b'fixture')
        try:
            yield [type('File', (), {'path': path})()]
        finally:
            path.unlink(missing_ok=True)
            state['file_cleaned'] = True

    async def worker(payload, timeout=120):
        state['worker_calls'] += 1
        assert payload['operation'] == 'enroll'
        assert Path(payload['path']).exists()
        return {'vector': VECTOR.copy(), 'model_id': MODEL, 'duration_seconds': 3.0}

    monkeypatch.setattr(voice_route.audio_validator, 'validated_files', validate)
    monkeypatch.setattr(voice_route.voice_worker, 'request', worker)
    with TestClient(main.app) as client:
        yield client, state
    session_service.clear_for_tests()


def start(client):
    response = client.post('/api/session/start')
    assert response.status_code == 200
    return response.json()['session_id'], response.headers['x-voice-session-token']


def headers(session, token):
    return {'X-Session-ID': session, 'X-Voice-Session-Token': token}


def upload(client, session, token, participant=None):
    data = {'session_id': session, 'display_name': 'Member 1'}
    if participant:
        data['participant_id'] = participant
    return client.post('/api/voice/enroll', data=data, headers={'X-Voice-Session-Token': token},
                       files={'audio_file': ('sample.wav', b'fictional', 'audio/wav')})


def test_enroll_reenroll_status_remove_and_session_isolation(voice_test):
    client, state = voice_test
    first, first_token = start(client)
    second, second_token = start(client)
    assert first_token != second_token
    assert client.get('/api/voice/status', headers=headers(first, second_token)).status_code == 403
    assert upload(client, first, second_token).status_code == 403
    response = upload(client, first, first_token)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {'participant_id', 'display_name', 'status', 'enrolled_at'}
    assert body['status'] == 'ENROLLED' and body['display_name'] == 'Member 1'
    assert 'vector' not in response.text and state['file_cleaned']
    participant = body['participant_id']
    assert upload(client, first, first_token, participant).status_code == 200
    assert client.get('/api/voice/status', headers=headers(first, first_token)).json()['participants'][0]['participant_id'] == participant
    assert client.delete(f'/api/voice/participant/{participant}', headers=headers(second, second_token)).status_code == 404
    assert client.delete(f'/api/voice/participant/{participant}', headers=headers(first, first_token)).status_code == 204
    assert client.get('/api/voice/status', headers=headers(first, first_token)).json() == {'participants': []}
    assert client.delete('/api/voice/session', headers=headers(first, first_token)).status_code == 204
    assert client.post('/api/session/end', headers={'X-Voice-Session-Token': first_token}, json={'session_id': first}).status_code == 204
    assert client.get('/api/voice/status', headers=headers(first, first_token)).status_code == 403


def test_worker_failure_removes_temporary_file_and_uncommitted_profile(voice_test, monkeypatch):
    client, state = voice_test
    session, token = start(client)
    async def failure(_payload, timeout=120):
        raise VoiceWorkerError('Unavailable')
    monkeypatch.setattr(voice_route.voice_worker, 'request', failure)
    assert upload(client, session, token).status_code == 503
    assert state['file_cleaned']
    assert client.get('/api/voice/status', headers=headers(session, token)).json() == {'participants': []}


def test_short_or_quiet_enrollment_is_recoverable(voice_test, monkeypatch):
    client, state = voice_test
    session, token = start(client)
    async def failure(_payload, timeout=120):
        raise VoiceWorkerError('Too short', 'insufficient_audio')
    monkeypatch.setattr(voice_route.voice_worker, 'request', failure)
    response = upload(client, session, token)
    assert response.status_code == 422 and 'short or quiet' in response.json()['detail']
    assert state['file_cleaned']


def test_voice_api_schema_never_exposes_embeddings(voice_test):
    client, _ = voice_test
    schema = client.get('/openapi.json').json()
    assert set(schema['paths']['/api/voice/enroll']) == {'post'}
    assert set(schema['paths']['/api/voice/status']) == {'get'}
    assert set(schema['paths']['/api/voice/participant/{participant_id}']) == {'delete', 'patch'}
    assert set(schema['paths']['/api/voice/participant']) == {'post'}
    assert set(schema['paths']['/api/voice/participant/{participant_id}/decline']) == {'post'}
    assert set(schema['paths']['/api/voice/session']) == {'delete'}
    properties = schema['components']['schemas']['VoiceParticipantStatus']['properties']
    assert set(properties) == {'participant_id', 'display_name', 'status', 'enrolled_at'}


def test_invalid_audio_never_reaches_worker(voice_test, monkeypatch):
    client, state = voice_test
    session, token = start(client)
    @asynccontextmanager
    async def invalid(_session, _uploads):
        raise HTTPException(status_code=422, detail='Invalid audio.')
        yield
    monkeypatch.setattr(voice_route.audio_validator, 'validated_files', invalid)
    assert upload(client, session, token).status_code == 422
    assert state['worker_calls'] == 0


def test_ranking_only_mapping_and_changed_profile_fails_closed(monkeypatch):
    sessions = InMemorySessionService()
    profiles = VoiceProfileService(sessions, expected_model_id=MODEL)
    session = sessions.start_session().session_id
    participant = profiles.create_participant(session).participant_id
    operation = profiles.begin_enrollment(session, participant)
    profiles.enroll_participant(session, participant, VECTOR, model_id=MODEL, operation_id=operation, display_name='Member 1')
    monkeypatch.setattr(matching, 'voice_profile_service', profiles)
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'true')
    monkeypatch.setenv('VOICE_MATCH_CALIBRATED', 'false')
    async def provisional(payload):
        assert payload['policy']['enabled'] is False
        return {'mapping': [{'speaker_label': 'SPEAKER_00', 'participant_id': None, 'match_status': 'UNKNOWN', 'similarity_score': .8, 'confidence_margin': .2}]}
    monkeypatch.setattr(matching.voice_worker, 'request', provisional)
    status, mapping = asyncio.run(matching.match_round(session, [type('File', (), {'path': 'audio'})()], [{'speaker': 'SPEAKER_00'}]))
    assert status == 'completed' and mapping[0]['participant_id'] is None and mapping[0]['display_name'] is None
    async def revoked(_payload):
        profiles.revoke_enrollment(session, participant)
        return await provisional(_payload)
    monkeypatch.setattr(matching.voice_worker, 'request', revoked)
    with pytest.raises(ValueError):
        asyncio.run(matching.match_round(session, [], [{'speaker': 'SPEAKER_00'}]))


def test_no_enrollment_is_explicit(monkeypatch):
    sessions = InMemorySessionService()
    profiles = VoiceProfileService(sessions, expected_model_id=MODEL)
    session = sessions.start_session().session_id
    monkeypatch.setattr(matching, 'voice_profile_service', profiles)
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'true')
    monkeypatch.setenv('VOICE_MATCH_CALIBRATED', 'false')
    status, mapping = asyncio.run(matching.match_round(session, [], [{'speaker': 'S0'}]))
    assert status == 'completed' and mapping[0]['match_status'] == 'NO_ENROLLMENT'


def test_end_cancels_pending_enrollment_and_cleans_files(monkeypatch, tmp_path):
    session_service.clear_for_tests()
    entered = asyncio.Event()
    cleaned = []
    @asynccontextmanager
    async def validate(_session, _uploads):
        path = tmp_path / 'pending-audio'
        path.write_bytes(b'fixture')
        try:
            yield [type('File', (), {'path': path})()]
        finally:
            path.unlink(missing_ok=True)
            cleaned.append(True)
    async def blocking(_payload, timeout=120):
        entered.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(voice_route.audio_validator, 'validated_files', validate)
    monkeypatch.setattr(voice_route.voice_worker, 'request', blocking)
    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            started = await client.post('/api/session/start')
            session, token = started.json()['session_id'], started.headers['x-voice-session-token']
            pending = asyncio.create_task(client.post('/api/voice/enroll', data={'session_id': session, 'display_name': 'Member'},
                headers={'X-Voice-Session-Token': token}, files={'audio_file': ('sample.wav', b'fixture', 'audio/wav')}))
            await entered.wait()
            assert (await client.post('/api/session/end', headers={'X-Voice-Session-Token': token}, json={'session_id': session})).status_code == 204
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert cleaned and not (tmp_path / 'pending-audio').exists()
    asyncio.run(scenario())
    session_service.clear_for_tests()


def test_voice_worker_is_exclusive_during_diarization():
    async def scenario():
        client = VoiceWorkerClient()
        async with client.pause_for_diarization():
            waiting = asyncio.create_task(client.shutdown())
            await asyncio.sleep(0)
            assert not waiting.done()
        await waiting
    asyncio.run(scenario())


def test_worker_ipc_reuses_one_process_without_loading_models():
    async def scenario():
        client = VoiceWorkerClient()
        try:
            with pytest.raises(VoiceWorkerError):
                await client.request({'operation': 'invalid'}, timeout=30)
            process_id = client._process.pid
            with pytest.raises(VoiceWorkerError):
                await client.request({'operation': 'invalid'}, timeout=30)
            assert client._process.pid == process_id
        finally:
            await client.shutdown()
    asyncio.run(scenario())
