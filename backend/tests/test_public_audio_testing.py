import hashlib

import pytest
from fastapi.testclient import TestClient

from main import app
from services.session_service import session_service
from services.voice_profiles import voice_profile_service
from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
from services import public_audio_testing as gate
from services import conversation_processing as processing
from routes import conversation as route
from routes import voice as voice_route
from tests.test_conversation_api import valid_wav_bytes

KEY = 'only-for-testing-local-key-123456'
MODEL = 'community1-wespeaker-sha256:' + 'a' * 64


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setenv('TOGETHER_ENV', 'development')
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_TESTING', 'true')
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS', 'true')
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_KEY', KEY)
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_MODE', 'auto')
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'false')
    monkeypatch.setattr(gate, 'ENROLLMENT_HASHES', frozenset({hashlib.sha256(valid_wav_bytes()).hexdigest()}))
    monkeypatch.setattr(gate, 'ROUND_HASHES', frozenset({hashlib.sha256(valid_wav_bytes()).hexdigest()}))
    monkeypatch.setattr(voice_profile_service, '_expected_model_id', MODEL)
    async def worker(_payload, timeout=120): return {'vector': [1.] + [0.]*255, 'model_id': MODEL, 'duration_seconds': 2.}
    async def transcribe(_files):
        return TranscriptionResult('completed', 'en', 2., .1, 'Fictional words.',
            (TranscriptSegment(1, 0., 1., 'Fictional words.'),),
            (TranscriptWord(1, 0, ' Fictional', .1, .5, .9), TranscriptWord(1, 0, ' words.', .5, .9, .9)), (2.,))
    async def diarize(_files, _config): return {'durations': [2.], 'intervals': [{'speaker': 'A', 'start': 0., 'end': 1.}], 'processing_seconds': .1}
    monkeypatch.setattr(voice_route.voice_worker, 'request', worker)
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', diarize)
    yield
    session_service.clear_for_tests()


def client(host='localhost', peer='127.0.0.1'):
    return TestClient(app, base_url=f'http://{host}', client=(peer, 50000))


def start(c):
    result = c.post('/api/session/start', headers={'X-Public-Audio-Key': KEY})
    assert result.status_code == 200
    return result.json(), result.headers['x-voice-session-token']


def reflect(c, session, token, audio=None):
    return c.post('/api/conversation/reflect', headers={'X-Voice-Session-Token': token},
        data={'session_id': session['session_id'], 'round_id': session['round_id']},
        files={'audio_segments': ('public.wav', audio if audio is not None else valid_wav_bytes(), 'audio/wav')})


def test_feature_disabled_by_default_and_production(monkeypatch):
    monkeypatch.delenv('TOGETHER_PUBLIC_AUDIO_TESTING')
    with client() as c:
        assert c.post('/api/session/start', headers={'X-Public-Audio-Key': KEY}).status_code == 404
        assert 'public_test_debug' not in c.post('/api/session/start').json()
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_TESTING', 'true'); monkeypatch.setenv('TOGETHER_ENV', 'production')
    with client() as c: assert c.post('/api/session/start', headers={'X-Public-Audio-Key': KEY}).status_code == 404


def test_requires_key_local_host_and_peer():
    with client() as c: assert c.post('/api/session/start', headers={'X-Public-Audio-Key': 'wrong'}).status_code == 403
    with client(peer='192.0.2.1') as c: assert c.post('/api/session/start', headers={'X-Public-Audio-Key': KEY}).status_code == 403
    with client(host='example.com') as c: assert c.post('/api/session/start', headers={'X-Public-Audio-Key': KEY}).status_code == 403


def test_experimental_backend_rejects_ordinary_sessions(monkeypatch):
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_EXCLUSIVE', 'true')
    with client() as c:
        assert c.post('/api/session/start').status_code == 403
        start(c)


def test_file_uploads_diagnostics_session_authorization_and_isolation(monkeypatch):
    with client() as c:
        first, token = start(c); other, other_token = start(c)
        headers = {'X-Session-ID': first['session_id'], 'X-Voice-Session-Token': token}
        p = c.post('/api/voice/participant', headers=headers, json={'display_name': 'P01'}).json()
        payload = {'session_id': first['session_id'], 'participant_id': p['participant_id'], 'display_name': 'P01'}
        assert c.post('/api/voice/enroll', headers=headers, data=payload, files={'audio_file': ('x.wav', b'not public', 'audio/wav')}).status_code == 422
        result = c.post('/api/voice/enroll', headers=headers, data=payload, files={'audio_file': ('x.wav', valid_wav_bytes(), 'audio/wav')})
        assert result.status_code == 200 and result.json()['status'] == 'ENROLLED'
        assert 'vector' not in result.text
        assert reflect(c, first, other_token).status_code == 403
        assert c.post('/api/conversation/skip', headers={'X-Voice-Session-Token': other_token}, json={'session_id': first['session_id'], 'round_id': first['round_id']}).status_code == 403
        assert reflect(c, first, token, b'private audio').status_code == 422
        assert c.get('/api/voice/status', headers={'X-Session-ID': first['session_id'], 'X-Voice-Session-Token': other_token}).status_code == 403
        result = reflect(c, first, token)
        assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
        body = result.json(); debug = body['public_test_debug']
        assert debug['round_id'] == first['round_id'] and debug['aggregate_transcript'] == 'Fictional words.'
        assert body['round_id'] != first['round_id'] and 'vector' not in result.text
        monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS', 'false')
        assert 'public_test_debug' not in reflect(c, body, token).json()
        assert c.post('/api/session/end', json={'session_id': first['session_id']}, headers={'X-Voice-Session-Token': other_token}).status_code == 403
        assert c.post('/api/session/end', json={'session_id': first['session_id']}, headers={'X-Voice-Session-Token': token}).status_code == 204
        assert c.get('/api/voice/status', headers=headers).status_code == 403
        assert c.post('/api/session/end', json={'session_id': other['session_id']}, headers={'X-Voice-Session-Token': other_token}).status_code == 204


def test_ordinary_sessions_never_receive_public_diagnostics():
    with client() as c:
        started = c.post('/api/session/start')
        s = started.json()
        response = reflect(c, s, started.headers['x-voice-session-token'])
        assert response.status_code == 200 and 'public_test_debug' not in response.json()


def test_multiple_rounds_keep_registered_participants_and_unique_round_ids():
    with client() as c:
        current, token = start(c)
        headers = {'X-Session-ID': current['session_id'], 'X-Voice-Session-Token': token}
        participant = c.post('/api/voice/participant', headers=headers, json={'display_name': 'P01'}).json()
        seen = []
        for _ in range(7):
            seen.append(current['round_id'])
            result = reflect(c, current, token)
            assert result.status_code == 200
            assert result.json()['public_test_debug']['round_id'] == current['round_id']
            current = result.json()
        assert seen == [f'R{i:03}' for i in range(1, 8)]
        assert participant['participant_id'] in c.get('/api/voice/status', headers=headers).text


def test_public_audio_recovery_never_caches_diagnostic_content():
    with client() as c:
        session, token = start(c)
        args = {'headers': {'X-Voice-Session-Token': token},
            'data': {'session_id': session['session_id'], 'round_id': session['round_id'], 'request_id': 'fictional-public-action'},
            'files': {'audio_segments': ('public.wav', valid_wav_bytes(), 'audio/wav')}}
        first = c.post('/api/conversation/reflect', **args)
        assert first.status_code == 200 and 'public_test_debug' in first.json()
        second = c.post('/api/conversation/reflect', **args)
        assert second.status_code == 200 and 'public_test_debug' not in second.json()
        assert second.json()['round_id'] == first.json()['round_id']
        assert 'Fictional words.' not in str(session_service._sessions[session['session_id']].recovery)
