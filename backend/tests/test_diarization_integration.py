import asyncio
import io
import os
import wave
from pathlib import Path

import httpx
import pytest
from tests.authenticated_client import AuthenticatedClient as TestClient

from main import app
from routes import conversation as route
from services import conversation_processing as processing
from services.diarization_config import load_diarization_config
from services.session_service import session_service
from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
from tests.test_conversation_api import valid_wav_bytes


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    session_service.clear_for_tests()
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_MODE', 'auto')
    monkeypatch.setenv('DIARIZATION_FALLBACK_TO_AGGREGATE', 'true')
    monkeypatch.setenv('TRANSCRIPTION_DEBUG_TRANSCRIPTS', 'false')


def transcription(count=1):
    return TranscriptionResult('completed', 'en', 2.0 * count, .1, 'fictional words',
        tuple(TranscriptSegment(i, 2*(i-1), 2*(i-1)+1, 'fictional') for i in range(1, count+1)),
        tuple(TranscriptWord(i, 0, ' fictional', 2*(i-1)+.1, 2*(i-1)+.8, .9) for i in range(1, count+1)),
        tuple(2.0 for _ in range(count)))


def upload(client, first, count=1):
    return client.post('/api/conversation/reflect', data={'session_id': first['session_id'], 'round_id': first['round_id']},
        files=[('audio_segments', (f'{i}.wav', valid_wav_bytes(), 'audio/wav')) for i in range(count)])


@pytest.mark.parametrize('mode,count,minimum,maximum', [('auto', '', '1', '5'), ('fixed', '3', '1', '5'), ('range', '', '2', '3')])
def test_modes_and_independent_segments(monkeypatch, mode, count, minimum, maximum):
    monkeypatch.setenv('DIARIZATION_MODE', mode)
    monkeypatch.setenv('DIARIZATION_NUM_SPEAKERS', count)
    monkeypatch.setenv('DIARIZATION_MIN_SPEAKERS', minimum)
    monkeypatch.setenv('DIARIZATION_MAX_SPEAKERS', maximum)
    captured = []
    async def transcribe(files):
        assert all(file.path.exists() for file in files)
        captured.extend(file.path for file in files)
        return transcription(len(files))
    async def diarize(files, config):
        assert config.mode == mode
        assert all(file.path.exists() for file in files)
        return {'durations': [2.0] * len(files), 'intervals': [{'speaker': 'S0', 'start': 0, 'end': 4}], 'processing_seconds': .2}
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', diarize)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        response = upload(client, first, 2)
        assert response.status_code == 200
        assert response.json()['round_id'] == 'R002'
        assert 'transcript' not in response.json()
        assert all(not p.exists() for p in captured)
        assert upload(client, first).status_code == 409


@pytest.mark.parametrize('reason', ['unavailable', 'timeout', 'worker_failed', 'no_speakers', 'insufficient_memory'])
def test_diarization_failure_falls_back(monkeypatch, reason):
    async def transcribe(_files): return transcription()
    async def fail(_files, _config): raise processing.DiarizationFailure(reason)
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', fail)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        assert upload(client, first).status_code == 200


def test_fallback_disabled_keeps_round_retryable(monkeypatch):
    monkeypatch.setenv('DIARIZATION_FALLBACK_TO_AGGREGATE', 'false')
    async def transcribe(_files): return transcription()
    async def fail(_files, _config): raise processing.DiarizationFailure('timeout')
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', fail)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        assert upload(client, first).status_code == 503
        assert upload(client, first).status_code == 503


def test_invalid_fixed_configuration_is_rejected(monkeypatch):
    monkeypatch.setenv('DIARIZATION_MODE', 'fixed')
    monkeypatch.delenv('DIARIZATION_NUM_SPEAKERS', raising=False)
    with pytest.raises(ValueError): load_diarization_config()


def test_structured_result_and_fallback_status(monkeypatch):
    async def fake(_files, _config):
        return {'durations': [2, 2], 'intervals': [{'speaker': 'A', 'start': 0, 'end': 1}, {'speaker': 'B', 'start': 2, 'end': 3}], 'processing_seconds': .5}
    monkeypatch.setattr(processing, 'diarize', fake)
    config = load_diarization_config()
    result = asyncio.run(processing.process_round('S', 'R', 'question', transcription(2), [Path('a'), Path('b')], config, 0))
    assert result.diarization_status == 'completed'
    assert result.aggregate_transcript == 'fictional words'
    assert [turn['speaker'] for turn in result.turns] == ['A', 'B']
    assert result.detected_speakers == 2


def test_structured_fallback_retains_aggregate_without_false_success(monkeypatch):
    async def fail(_files, _config): raise processing.DiarizationFailure('timeout')
    monkeypatch.setattr(processing, 'diarize', fail)
    result = asyncio.run(processing.process_round('S', 'R', 'question', transcription(), [Path('a')], load_diarization_config(), 0))
    assert result.aggregate_transcript == 'fictional words'
    assert result.diarization_status == 'failed'
    assert result.fallback_status == 'timeout'
    assert result.turns == []
    assert result.annotated_transcript.aggregate_transcript == 'fictional words'
    assert result.llm_ready_transcript == 'Unknown_01: fictional words'


def test_voice_mapping_is_internal_and_preserves_anonymous_transcription(monkeypatch):
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'true')
    async def fake(_files, _config):
        return {'durations': [2, 2], 'intervals': [{'speaker': 'A', 'start': 0, 'end': 1}, {'speaker': 'B', 'start': 2, 'end': 3}], 'processing_seconds': .5}
    async def no_shutdown(): pass
    async def fake_matching(_session, _files, intervals):
        assert [item['speaker'] for item in intervals] == ['segment_01::A', 'segment_02::B']
        return 'completed', [{'speaker_label': 'segment_01::A', 'participant_id': None, 'display_name': None, 'match_status': 'UNKNOWN'}]
    monkeypatch.setattr(processing, 'diarize', fake)
    monkeypatch.setattr(processing.voice_worker, 'shutdown', no_shutdown)
    monkeypatch.setattr(processing, 'match_round', fake_matching)
    result = asyncio.run(processing.process_round('S', 'R', 'question', transcription(2), [Path('a'), Path('b')], load_diarization_config(), 0))
    assert result.matching_status == 'completed' and result.speaker_mapping[0]['match_status'] == 'UNKNOWN'
    assert result.aggregate_transcript == 'fictional words'
    assert [item['speaker'] for item in result.speaker_intervals] == ['A', 'B']


def test_voice_failure_does_not_block_anonymous_transcription(monkeypatch):
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'true')
    async def fake(_files, _config):
        return {'durations': [2], 'intervals': [{'speaker': 'A', 'start': 0, 'end': 1}], 'processing_seconds': .5}
    async def no_shutdown(): pass
    async def failure(*_args): raise RuntimeError('Unavailable')
    monkeypatch.setattr(processing, 'diarize', fake)
    monkeypatch.setattr(processing.voice_worker, 'shutdown', no_shutdown)
    monkeypatch.setattr(processing, 'match_round', failure)
    complete_text = TranscriptionResult('completed', 'en', 2., .1, 'fictional words',
        (TranscriptSegment(1, .1, .8, 'fictional words'),),
        (TranscriptWord(1, 0, ' fictional', .1, .4, .9), TranscriptWord(1, 0, ' words', .4, .8, .9)), (2.,))
    result = asyncio.run(processing.process_round('S', 'R', 'question', complete_text, [Path('a')], load_diarization_config(), 0))
    assert result.matching_status == 'failed' and result.speaker_mapping == []
    assert result.diarization_status == 'completed' and result.aggregate_transcript == 'fictional words'
    assert result.annotated_transcript.utterances[0].speaker_label == 'A'
    assert result.annotated_transcript.utterances[0].participant_id is None


def test_empty_recording_rejected_before_transcription(monkeypatch):
    async def unexpected(_files): raise AssertionError('empty audio reached transcription')
    monkeypatch.setattr(route.transcription_client, 'transcribe', unexpected)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        response = client.post('/api/conversation/reflect', data={'session_id': first['session_id'], 'round_id': first['round_id']}, files=[('audio_segments', ('empty.wav', b'', 'audio/wav'))])
        assert response.status_code == 422


def test_disabled_diarization_never_calls_worker(monkeypatch):
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')
    async def transcribe(_files): return transcription()
    async def unexpected(*_args): raise AssertionError('worker should not run')
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', unexpected)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        assert upload(client, first).status_code == 200


def test_rounds_and_sessions_remain_independent(monkeypatch):
    async def transcribe(files): return transcription(len(files))
    async def diarize(files, _config):
        return {'durations': [2.] * len(files), 'intervals': [{'speaker': 'A', 'start': 0, 'end': 1}], 'processing_seconds': .1}
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', diarize)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        other = client.post('/api/session/start').json()
        second = upload(client, first).json()
        assert upload(client, second).json()['round_id'] == 'R003'
        assert upload(client, other).json()['round_id'] == 'R002'
        assert first['session_id'] != other['session_id']


def test_end_session_cancels_processing_and_cleans_files(monkeypatch):
    async def scenario():
        entered = asyncio.Event()
        paths = []
        async def transcribe(files):
            paths.extend(file.path for file in files)
            return transcription()
        async def blocked(_files, _config):
            entered.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
        monkeypatch.setattr(processing, 'diarize', blocked)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            started = await client.post('/api/session/start')
            first = started.json()
            token = started.headers['x-voice-session-token']
            args = {'headers': {'X-Voice-Session-Token': token}, 'data': {'session_id': first['session_id'], 'round_id': first['round_id']}, 'files': [('audio_segments', ('x.wav', valid_wav_bytes(), 'audio/wav'))]}
            pending = asyncio.create_task(client.post('/api/conversation/reflect', **args))
            await asyncio.wait_for(entered.wait(), 5)
            duplicate = await client.post('/api/conversation/reflect', **args)
            assert duplicate.status_code == 409
            ended = await client.post('/api/session/end', headers={'X-Voice-Session-Token': token}, json={'session_id': first['session_id']})
            assert ended.status_code == 204
            response = await asyncio.wait_for(pending, 5)
            assert response.status_code == 410
            assert all(not path.exists() for path in paths)
    asyncio.run(scenario())


def test_worker_timeout_kills_subprocess(monkeypatch):
    class FakeProcess:
        returncode = None
        killed = False
        async def communicate(self, _payload): await asyncio.sleep(1)
        def kill(self): self.killed = True; self.returncode = -1
        async def wait(self): return self.returncode
    process = FakeProcess()
    async def create(*_args, **_kwargs): return process
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', create)
    monkeypatch.setenv('DIARIZATION_TIMEOUT_SECONDS', '0.01')
    class File:
        path = Path('fictional.wav')
    with pytest.raises(processing.DiarizationFailure) as error:
        asyncio.run(processing.diarize([File()], load_diarization_config()))
    assert error.value.code == 'timeout'
    assert process.killed


@pytest.mark.skipif(os.getenv('TOGETHER_REAL_DIARIZATION_TEST') != '1', reason='Opt-in local fictional recording smoke test')
def test_real_local_reflection(monkeypatch):
    import av
    source = Path(os.environ['TOGETHER_FICTIONAL_AUDIO'])
    samples = io.BytesIO()
    with wave.open(samples, 'wb') as output, av.open(str(source)) as container:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(16000)
        resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
        for frame in container.decode(audio=0):
            for part in resampler.resample(frame): output.writeframes(bytes(part.planes[0])[:part.samples * 2])
        for part in resampler.resample(None): output.writeframes(bytes(part.planes[0])[:part.samples * 2])
    observed = []
    real_process = route.process_round
    async def capture(*args, **kwargs):
        try:
            result = await real_process(*args, **kwargs)
        except processing.DiarizationFailure as error:
            print(f'Non-sensitive diarization test status: {error.code}')
            raise
        observed.append(result)
        return result
    monkeypatch.setenv('DIARIZATION_MODE', 'fixed')
    monkeypatch.setenv('DIARIZATION_NUM_SPEAKERS', '3')
    monkeypatch.setenv('DIARIZATION_FALLBACK_TO_AGGREGATE', 'false')
    monkeypatch.setattr(route, 'process_round', capture)
    with TestClient(app) as client:
        first = client.post('/api/session/start').json()
        response = client.post('/api/conversation/reflect', data={'session_id': first['session_id'], 'round_id': first['round_id']}, files=[('audio_segments', ('fictional.wav', samples.getvalue(), 'audio/wav'))])
        assert response.status_code == 200, response.text
        assert observed[0].diarization_status == 'completed'
        assert observed[0].detected_speakers == 3
        print(f'Local processing: transcription={observed[0].transcription_seconds:.2f}s diarization={observed[0].diarization_seconds:.2f}s alignment={observed[0].alignment_seconds:.4f}s total={observed[0].total_processing_seconds:.2f}s')
