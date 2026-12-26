"""In-process reliability tests with fictional WAVs and mocked transcription."""
import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from main import app
from routes import conversation as route
from services.session_service import session_service
from services.transcription_client import TranscriptionResult, TranscriptionTimeoutError, TranscriptionUnavailableError
from tests.test_conversation_api import valid_wav_bytes


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')
    yield
    session_service.clear_for_tests()


def start(client):
    response = client.post('/api/session/start')
    return response.json(), response.headers['x-voice-session-token']


def payload(session, token, request_id='action-1', audio=None):
    return {'headers': {'X-Voice-Session-Token': token},
        'data': {'session_id': session['session_id'], 'round_id': session['round_id'], 'request_id': request_id},
        'files': {'audio_segments': ('fictional.wav', valid_wav_bytes() if audio is None else audio, 'audio/wav')}}


def transcript():
    return TranscriptionResult('completed', 'en', 1., .1, 'fictional', (), (), (1.,))


def test_lost_response_recovery_conflicts_and_stale_rejection(monkeypatch):
    calls = []
    async def transcribe(_files): calls.append(1); return transcript()
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    with TestClient(app) as client:
        session, token = start(client)
        args = payload(session, token)
        first = client.post('/api/conversation/reflect', **args)
        recovered = client.post('/api/conversation/reflect', **args)
        assert first.status_code == recovered.status_code == 200
        assert recovered.json() == first.json() and calls == [1]
        assert client.post('/api/conversation/reflect', **payload(session, token, audio=valid_wav_bytes()+b'x')).status_code == 409
        assert client.post('/api/conversation/reflect', **payload(first.json(), token)).status_code == 409
        assert client.post('/api/conversation/reflect', **payload(session, 'wrong')).status_code == 403
        assert client.post('/api/conversation/reflect', **payload(session, token, 'different')).status_code == 409
        assert client.post('/api/conversation/skip', headers=args['headers'], json={'session_id': session['session_id'], 'round_id': session['round_id'], 'request_id': 'action-1'}).status_code == 409
        next_round = first.json()
        skip = {'session_id': session['session_id'], 'round_id': next_round['round_id'], 'request_id': 'skip-1'}
        assert client.post('/api/conversation/skip', headers=args['headers'], json=skip).status_code == 200
        assert client.post('/api/conversation/skip', headers=args['headers'], json=skip).status_code == 200
        assert client.post('/api/conversation/reflect', **args).status_code == 409
        assert calls == [1]


def test_recovery_cache_is_bounded_session_scoped_and_cleared_on_end():
    with TestClient(app) as client:
        current, token = start(client)
        session = session_service._sessions[current['session_id']]
        for index in range(70):
            result = client.post('/api/conversation/skip', headers={'X-Voice-Session-Token': token},
                json={'session_id': current['session_id'], 'round_id': current['round_id'], 'request_id': f'skip-{index}'})
            assert result.status_code == 200
            current = result.json()
        assert len(session.recovery) == 64
        assert all(record.response.public_test_debug is None for record in session.recovery.values())
        assert client.post('/api/session/end', headers={'X-Voice-Session-Token': token}, json={'session_id': current['session_id']}).status_code == 204
        assert not session.recovery


@pytest.mark.parametrize('error,expected', [(TranscriptionTimeoutError('timeout'), 504), (TranscriptionUnavailableError('busy'), 503)])
def test_failure_releases_claim_keeps_binding_and_cleans_temporary_audio(monkeypatch, error, expected):
    calls, paths = [], []
    async def transcribe(files):
        calls.append(1); paths.extend(f.path for f in files)
        if len(calls) == 1: raise error
        return transcript()
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    with TestClient(app) as client:
        session, token = start(client)
        args = payload(session, token)
        failure = client.post('/api/conversation/reflect', **args)
        assert failure.status_code == expected
        if expected == 503: assert failure.headers['x-together-retry-state'] == 'failed'
        assert paths and all(not path.exists() for path in paths)
        assert client.post('/api/conversation/reflect', **payload(session, token, audio=valid_wav_bytes()+b'x')).status_code == 409
        assert client.post('/api/conversation/reflect', **args).status_code == 200
        assert len(calls) == 2 and all(not path.exists() for path in paths)


def test_concurrent_duplicate_skip_conflict_and_independent_families(monkeypatch):
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def transcribe(_files):
            calls.append(1)
            if len(calls) == 1:
                entered.set(); await release.wait()
            return transcript()
        monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            ar, br = await client.post('/api/session/start'), await client.post('/api/session/start')
            a, b = ar.json(), br.json(); ta, tb = ar.headers['x-voice-session-token'], br.headers['x-voice-session-token']
            args = payload(a, ta)
            pending = asyncio.create_task(client.post('/api/conversation/reflect', **args))
            await asyncio.wait_for(entered.wait(), 5)
            assert (await client.post('/api/conversation/reflect', **args)).status_code == 409
            assert (await client.post('/api/conversation/reflect', **payload(a, ta, 'other'))).status_code == 409
            assert (await client.post('/api/conversation/skip', headers=args['headers'], json={'session_id': a['session_id'], 'round_id': a['round_id'], 'request_id': 'skip'})).status_code == 409
            assert (await client.post('/api/conversation/reflect', **payload(b, tb, 'action-b'))).status_code == 200
            release.set()
            assert (await asyncio.wait_for(pending, 5)).status_code == 200
            assert len(calls) == 2
    asyncio.run(scenario())


@pytest.mark.parametrize('finish', ['end', 'expire', 'cancel'])
def test_late_work_cannot_advance_ended_expired_or_cancelled_session(monkeypatch, finish):
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        async def transcribe(_files):
            entered.set()
            try: await release.wait()
            except asyncio.CancelledError:
                if finish != 'cancel': raise
                raise
            return transcript()
        monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            response = await client.post('/api/session/start'); session = response.json(); token = response.headers['x-voice-session-token']
            args = payload(session, token)
            pending = asyncio.create_task(client.post('/api/conversation/reflect', **args))
            await asyncio.wait_for(entered.wait(), 5)
            if finish == 'end':
                assert (await client.post('/api/session/end', headers=args['headers'], json={'session_id': session['session_id']})).status_code == 204
                assert (await pending).status_code == 410
                assert session['session_id'] not in session_service._sessions
            elif finish == 'expire':
                old = session_service._sessions[session['session_id']]
                old.expires_at = datetime.now(UTC) - timedelta(seconds=1)
                release.set()
                assert (await pending).status_code == 410
                assert not old.recovery and session['session_id'] not in session_service._sessions
            else:
                pending.cancel()
                with pytest.raises(asyncio.CancelledError): await pending
                state = session_service._sessions[session['session_id']]
                assert not state.processing_rounds and state.round_number == 1
                release.set()
                assert (await client.post('/api/conversation/reflect', **args)).status_code == 200
    asyncio.run(scenario())
