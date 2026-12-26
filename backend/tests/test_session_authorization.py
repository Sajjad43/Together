"""Two-family authorization checks; no real model or family audio is used."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from main import app
from services.session_service import session_service
from tests.test_conversation_api import valid_wav_bytes


@pytest.fixture
def families(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'false')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 1234)) as client:
        starts = [client.post('/api/session/start') for _ in range(2)]
        sessions = [(r.json(), r.headers['x-voice-session-token']) for r in starts]
        yield client, sessions
    session_service.clear_for_tests()


def auth(token):
    return {'X-Voice-Session-Token': token} if token is not None else {}


def reflect(client, session, token):
    return client.post('/api/conversation/reflect', headers=auth(token),
        data={'session_id': session['session_id'], 'round_id': session['round_id']},
        files={'audio_segments': ('fictional.wav', valid_wav_bytes(), 'audio/wav')})


def test_cross_family_rejections_do_not_process_or_mutate(families, monkeypatch, caplog):
    client, ((a, ta), (b, tb)) = families
    calls = []
    async def never_transcribe(_files):
        calls.append('transcription')
        raise AssertionError('Unauthorized request reached inference')
    monkeypatch.setattr('routes.conversation.transcription_client.transcribe', never_transcribe)
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')
    for session, wrong in ((a, tb), (b, ta)):
        payload = {'session_id': session['session_id'], 'round_id': session['round_id']}
        for token in (wrong, None, 'fictional-wrong-token'):
            assert reflect(client, session, token).status_code == 403
            assert client.post('/api/conversation/skip', headers=auth(token), json=payload).status_code == 403
            assert client.post('/api/session/end', headers=auth(token), json={'session_id': session['session_id']}).status_code == 403
        assert session_service.current_round(session['session_id'], session['round_id']).round_id == session['round_id']
    assert calls == []
    assert ta not in caplog.text and tb not in caplog.text
    assert ta not in str(a) and tb not in str(b)


def test_sessions_without_enrollment_can_reflect_skip_and_end_independently(families):
    client, ((a, ta), (b, tb)) = families
    a_next = reflect(client, a, ta)
    assert a_next.status_code == 200 and a_next.json()['round_id'] == 'R002'
    assert 'voiceAccessToken' not in a_next.json() and ta not in a_next.text
    assert client.post('/api/conversation/skip', headers=auth(tb), json={'session_id': b['session_id'], 'round_id': b['round_id']}).status_code == 200
    assert client.post('/api/session/end', headers=auth(ta), json={'session_id': a['session_id']}).status_code == 204
    assert reflect(client, a, ta).status_code == 403
    assert session_service.current_round(b['session_id'], 'R002').round_id == 'R002'


def test_voice_profiles_are_owned_and_cross_session_participant_ids_are_rejected(families, monkeypatch):
    client, ((a, ta), (b, tb)) = families
    ah = {'X-Session-ID': a['session_id'], **auth(ta)}
    bh = {'X-Session-ID': b['session_id'], **auth(tb)}
    pa = client.post('/api/voice/participant', headers=ah, json={'display_name': 'Family A'}).json()
    pb = client.post('/api/voice/participant', headers=bh, json={'display_name': 'Family B'}).json()
    assert pa['participant_id'] != pb['participant_id']
    bad = {'X-Session-ID': a['session_id'], **auth(tb)}
    assert client.patch('/api/voice/participant/' + pa['participant_id'], headers=bad, json={'display_name': 'Changed'}).status_code == 403
    assert client.delete('/api/voice/participant/' + pa['participant_id'], headers=bad).status_code == 403
    assert client.post('/api/voice/participant/' + pa['participant_id'] + '/decline', headers=bad).status_code == 403
    assert client.patch('/api/voice/participant/' + pa['participant_id'], headers=bh, json={'display_name': 'Changed'}).status_code == 404
    calls = []
    async def worker(*_args, **_kwargs): calls.append(True); raise AssertionError('Unauthorized inference')
    monkeypatch.setattr('routes.voice.voice_worker.request', worker)
    payload = {'session_id': a['session_id'], 'participant_id': pa['participant_id'], 'display_name': 'Family A'}
    assert client.post('/api/voice/enroll', headers=auth(tb), data=payload, files={'audio_file': ('x.wav', valid_wav_bytes(), 'audio/wav')}).status_code == 403
    assert not calls
    assert client.get('/api/voice/status', headers=ah).json()['participants'][0]['display_name'] == 'Family A'
    assert client.get('/api/voice/status', headers=bh).json()['participants'][0]['display_name'] == 'Family B'
    assert client.delete('/api/voice/session', headers=bad).status_code == 403


def test_missing_expired_ended_and_unknown_sessions_have_same_authorization_response(families):
    client, ((a, ta), (b, tb)) = families
    session_service._sessions[a['session_id']].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    expired = client.post('/api/conversation/skip', headers=auth(ta), json={'session_id': a['session_id'], 'round_id': a['round_id']})
    unknown = client.post('/api/conversation/skip', headers=auth(ta), json={'session_id': 'S-fictional', 'round_id': 'R001'})
    missing = client.post('/api/conversation/skip', json={'session_id': b['session_id'], 'round_id': b['round_id']})
    wrong = client.post('/api/conversation/skip', headers=auth(ta), json={'session_id': b['session_id'], 'round_id': b['round_id']})
    assert expired.status_code == unknown.status_code == missing.status_code == wrong.status_code == 403
    assert expired.json() == unknown.json() == missing.json() == wrong.json()
    assert client.post('/api/session/end', headers=auth(tb), json={'session_id': b['session_id']}).status_code == 204
    assert client.post('/api/session/end', headers=auth(tb), json={'session_id': b['session_id']}).json() == unknown.json()


def test_cors_allows_only_existing_frontend_origins(families):
    client, _ = families
    response = client.options('/api/conversation/skip', headers={'Origin': 'http://localhost:5173', 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'content-type,x-voice-session-token'})
    assert response.status_code == 200
    assert 'x-voice-session-token' in response.headers['access-control-allow-headers'].lower()
    denied = client.options('/api/conversation/skip', headers={'Origin': 'https://example.invalid', 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'x-voice-session-token'})
    assert denied.status_code == 400


def test_ending_one_enrolled_family_clears_its_profiles_and_aliases_only(families, monkeypatch):
    from services.voice_profiles import voice_profile_service
    client, ((a, ta), (b, tb)) = families
    model = 'community1-wespeaker-sha256:' + 'a' * 64
    monkeypatch.setattr(voice_profile_service, '_expected_model_id', model)
    async def worker(_payload, timeout=120):
        return {'vector': [1.] + [0.] * 255, 'model_id': model, 'duration_seconds': 2.}
    monkeypatch.setattr('routes.voice.voice_worker.request', worker)
    created = []
    for session, token in ((a, ta), (b, tb)):
        headers = {'X-Session-ID': session['session_id'], **auth(token)}
        person = client.post('/api/voice/participant', headers=headers, json={'display_name': 'Fictional'}).json()
        result = client.post('/api/voice/enroll', headers=auth(token),
            data={'session_id': session['session_id'], 'participant_id': person['participant_id'], 'display_name': 'Fictional'},
            files={'audio_file': ('x.wav', valid_wav_bytes(), 'audio/wav')})
        assert result.status_code == 200 and result.json()['status'] == 'ENROLLED'
        created.append(person['participant_id'])
    old_session = session_service._sessions[a['session_id']]
    old_profile = old_session.voice_profiles[created[0]]
    assert old_session.participant_aliases and old_profile._embedding is not None
    assert client.post('/api/session/end', headers=auth(tb), json={'session_id': a['session_id']}).status_code == 403
    assert old_profile._embedding is not None
    assert client.post('/api/session/end', headers=auth(ta), json={'session_id': a['session_id']}).status_code == 204
    assert not old_session.voice_profiles and not old_session.participant_aliases and old_profile._embedding is None
    assert old_session.voice_access_token == ''
    assert session_service._sessions[b['session_id']].voice_profiles[created[1]]._embedding is not None
