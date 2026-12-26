"""Privacy regression tests using fictional data and mocked inference only."""
import asyncio
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from main import app
from services.audio_validation import TemporaryAudioValidator
from services.session_service import session_service
from tests.test_conversation_api import valid_wav_bytes


@pytest.mark.parametrize('outcome', ['success', 'invalid', 'exception', 'cancel'])
def test_request_files_are_private_named_and_removed(monkeypatch, tmp_path, outcome):
    monkeypatch.setattr('services.audio_validation.tempfile.gettempdir', lambda: str(tmp_path))
    marker = 'synthetic-private-filename'
    audio = b'not-a-wave' if outcome == 'invalid' else valid_wav_bytes()

    async def exercise():
        upload = UploadFile(filename=marker + '.wav', file=BytesIO(audio))
        try:
            async with TemporaryAudioValidator().validated_files('fictional-session', [upload]) as files:
                path = files[0].path
                assert path.exists() and marker not in str(path)
                if outcome == 'exception': raise RuntimeError('simulated failure')
                if outcome == 'cancel': raise asyncio.CancelledError()
        finally:
            await upload.close()
    if outcome == 'invalid':
        with pytest.raises(HTTPException): asyncio.run(exercise())
    elif outcome == 'exception':
        with pytest.raises(RuntimeError): asyncio.run(exercise())
    elif outcome == 'cancel':
        with pytest.raises(asyncio.CancelledError): asyncio.run(exercise())
    else:
        asyncio.run(exercise())
    assert not list(tmp_path.rglob('segment-*'))


def test_response_and_recovery_exclude_transcript_and_token(monkeypatch, caplog):
    from routes import conversation as route
    from services.transcription_client import TranscriptionResult
    marker = 'synthetic-sensitive-transcript-7394'
    async def transcribe(_files):
        return TranscriptionResult('completed', 'en', 1., .1, marker, (), (), (1.,))
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    session_service.clear_for_tests()
    with TestClient(app) as client:
        start = client.post('/api/session/start')
        assert start.headers['cache-control'] == 'no-store'
        session, token = start.json(), start.headers['x-voice-session-token']
        result = client.post('/api/conversation/reflect', headers={'X-Voice-Session-Token': token},
            data={'session_id': session['session_id'], 'round_id': session['round_id'], 'request_id': 'fictional-request'},
            files={'audio_segments': ('private.wav', valid_wav_bytes(), 'audio/wav')})
        assert result.status_code == 200
        assert result.headers['cache-control'] == 'no-store'
        assert marker not in result.text and token not in result.text and token not in caplog.text and marker not in caplog.text
        assert marker not in repr(session_service._sessions[session['session_id']].recovery)
        denied = client.post('/api/session/end', json={'session_id': session['session_id']})
        assert denied.status_code == 403 and denied.headers['cache-control'] == 'no-store'
    session_service.clear_for_tests()


def test_public_benchmark_export_rejects_unknown_audio(tmp_path):
    from benchmarks.phase_7_9d_transcription import require_public_round
    path = tmp_path / 'private.wav'
    path.write_bytes(valid_wav_bytes())
    with pytest.raises(ValueError, match='allowlisted'):
        require_public_round(path)
