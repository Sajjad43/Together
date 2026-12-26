import pytest
from tests.authenticated_client import AuthenticatedClient as TestClient

from main import app
from routes import conversation as route
from services import conversation_processing as processing
from services.session_service import session_service
from tests.test_conversation_api import valid_wav_bytes
from tests.test_diarization_integration import transcription


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setenv('TOGETHER_ENV', 'development')
    monkeypatch.setenv('ENABLE_TRANSCRIPTION_DEBUG', 'true')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_MODE', 'auto')
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')


@pytest.mark.parametrize('diarization', ['disabled', 'auto', 'fixed', 'fallback'])
def test_completed_round_is_private_and_uses_single_inference(monkeypatch, diarization):
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false' if diarization == 'disabled' else 'true')
    monkeypatch.setenv('DIARIZATION_MODE', 'fixed' if diarization == 'fixed' else 'auto')
    if diarization == 'fixed': monkeypatch.setenv('DIARIZATION_NUM_SPEAKERS', '3')
    calls = {'transcribe': 0, 'diarize': 0}
    async def transcribe(files):
        calls['transcribe'] += 1
        return transcription(len(files))
    async def diarize(files, _config):
        calls['diarize'] += 1
        if diarization == 'fallback': raise processing.DiarizationFailure('timeout')
        return {'durations': [2] * len(files), 'intervals': [{'speaker': 'SPEAKER_00', 'start': 0, 'end': 1}], 'processing_seconds': .1}
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', diarize)
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 50000)) as client:
        first = client.post('/api/session/start').json()
        files = [('audio_segments', (f'{i}.wav', valid_wav_bytes(), 'audio/wav')) for i in range(2)]
        response = client.post('/api/conversation/reflect', data={'session_id': first['session_id'], 'round_id': first['round_id']}, files=files)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        payload = response.json()
        assert payload['round_id'] == 'R002'
        assert 'development_debug' not in payload
        assert 'development_transcript' not in payload
        assert calls == {'transcribe': 1, 'diarize': 0 if diarization == 'disabled' else 1}


@pytest.mark.parametrize('environment,enabled,host,peer', [('development', 'false', 'localhost', '127.0.0.1'), ('production', 'true', 'localhost', '127.0.0.1'), ('development', 'true', 'example.com', '127.0.0.1'), ('development', 'true', 'localhost', '192.0.2.5')])
def test_debug_absent_when_disabled_or_nonlocal(monkeypatch, environment, enabled, host, peer):
    async def transcribe(_files): return transcription()
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')
    monkeypatch.setenv('TOGETHER_ENV', environment)
    monkeypatch.setenv('ENABLE_TRANSCRIPTION_DEBUG', enabled)
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    with TestClient(app, base_url=f'http://{host}', client=(peer, 50000)) as client:
        first = client.post('/api/session/start').json()
        response = client.post('/api/conversation/reflect', data={'session_id': first['session_id'], 'round_id': first['round_id']}, files=[('audio_segments', ('x.wav', valid_wav_bytes(), 'audio/wav'))])
        assert response.status_code == 200
        assert 'development_debug' not in response.json()
        assert 'development_transcript' not in response.json()
