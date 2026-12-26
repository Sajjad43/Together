"""Three fictional rounds through real session, matching and alignment orchestration."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from main import app
from routes import conversation as route
from services import conversation_processing as processing
from services.session_service import session_service
from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
from services.voice_profiles import voice_profile_service
from services.voice_worker_client import voice_worker
from tests.test_conversation_api import valid_wav_bytes

MODEL = 'community1-wespeaker-sha256:' + 'a' * 64


def basis(index):
    return [1.0 if i == index else 0.0 for i in range(256)]


def test_four_person_three_round_session(monkeypatch):
    interpreter = Path(__file__).resolve().parents[1] / '.venv-diarization' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not interpreter.is_file():
        pytest.skip('The isolated diarization interpreter is unavailable.')
    session_service.clear_for_tests()
    monkeypatch.setattr(voice_profile_service, '_expected_model_id', MODEL)
    for key, value in {'TRANSCRIPTION_ENABLED':'true', 'DIARIZATION_ENABLED':'true', 'DIARIZATION_MODE':'auto',
                       'DIARIZATION_FALLBACK_TO_AGGREGATE':'false', 'VOICE_MATCHING_ENABLED':'true',
                       'VOICE_MATCH_CALIBRATED':'true', 'VOICE_MATCH_MIN_SIMILARITY':'0.8',
                       'VOICE_MATCH_MIN_MARGIN':'0.2', 'VOICE_MATCH_MIN_SPEECH_SECONDS':'1',
                       'TOGETHER_PUBLIC_AUDIO_TESTING':'false'}.items():
        monkeypatch.setenv(key, value)
    bridge = subprocess.Popen([str(interpreter), '-u', '-m', 'tests.synthetic_match_worker'],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding='utf-8')
    order = [(0, 2), (3, 0), (1, 3)]
    paths, captured = [], []
    state = {'enroll': 0, 'round': 0}

    async def worker(payload, timeout=120):
        if payload['operation'] == 'enroll':
            index = state['enroll']; state['enroll'] += 1
            return {'vector': basis(index), 'model_id': MODEL, 'duration_seconds': 2.0}
        assert payload['operation'] == 'match'
        indexes = order[state['round'] - 1]
        bridge.stdin.write(json.dumps({'profiles': payload['profiles'], 'policy': payload['policy'],
                                      'speakers': {'segment_01::A': basis(indexes[0]), 'segment_01::B': basis(indexes[1])}}) + '\n')
        bridge.stdin.flush()
        return json.loads(bridge.stdout.readline())

    async def transcribe(files):
        state['round'] += 1
        paths.append(files[0].path)
        assert files[0].path.read_bytes().endswith(bytes([state['round']]))
        first, second = f'Round{state["round"]}first', f'Round{state["round"]}second'
        text = f'{first} {second}'
        return TranscriptionResult('completed', 'en', 2., .1, text,
            (TranscriptSegment(1, 0., 2., text),),
            (TranscriptWord(1, 0, ' '+first, .1, .7, .9), TranscriptWord(1, 0, ' '+second, 1.1, 1.7, .9)), (2.,))

    async def diarize(_files, _config):
        return {'durations':[2.], 'intervals':[{'speaker':'A','start':0.,'end':.9},
                                               {'speaker':'B','start':1.,'end':1.9}], 'processing_seconds':.1}

    actual_process = processing.process_round
    async def observe(*args, **kwargs):
        result = await actual_process(*args, **kwargs)
        captured.append(result)
        return result
    monkeypatch.setattr(voice_worker, 'request', worker)
    monkeypatch.setattr(route.transcription_client, 'transcribe', transcribe)
    monkeypatch.setattr(processing, 'diarize', diarize)
    monkeypatch.setattr(route, 'process_round', observe)
    try:
        with TestClient(app) as client:
            response = client.post('/api/session/start'); assert response.status_code == 200
            current, token = response.json(), response.headers['x-voice-session-token']
            sid = current['session_id']; headers = {'X-Session-ID':sid, 'X-Voice-Session-Token':token}
            participant_ids = []
            for i in range(4):
                created = client.post('/api/voice/participant', headers=headers, json={'display_name':f'Fictional {i}'})
                assert created.status_code == 200
                pid = created.json()['participant_id']; participant_ids.append(pid)
                enrolled = client.post('/api/voice/enroll', headers=headers,
                    data={'session_id':sid, 'participant_id':pid, 'display_name':f'Fictional {i}'},
                    files={'audio_file':('fictional.wav', valid_wav_bytes(), 'audio/wav')})
                assert enrolled.status_code == 200 and enrolled.json()['status'] == 'ENROLLED'
            status = client.get('/api/voice/status', headers=headers).json()['participants']
            assert len(status) == 4 and all(p['status'] == 'ENROLLED' for p in status)
            live_session = session_service._sessions[sid]
            saved_profiles = list(live_session.voice_profiles.values())
            for index, expected in enumerate(order, start=1):
                response = client.post('/api/conversation/reflect', headers=headers,
                    data={'session_id':sid, 'round_id':current['round_id'], 'request_id':f'fictional-{index}'},
                    files={'audio_segments':('fictional.wav', valid_wav_bytes()+bytes([index]), 'audio/wav')})
                assert response.status_code == 200
                current = response.json()
                assert current['round_id'] == f'R{index+1:03}'
                assert 'Round' not in response.text and 'transcript' not in response.text and token not in response.text
                result = captured[-1]
                assert result.matching_status == 'completed'
                assert [u.participant_id for u in result.annotated_transcript.utterances] == [participant_ids[i] for i in expected]
                assert result.llm_ready_transcript == f'P{expected[0]+1:02}: Round{index}first\nP{expected[1]+1:02}: Round{index}second'
                assert all(f'Round{old}first' not in result.llm_ready_transcript for old in range(1, index))
                assert all(not p.exists() for p in paths)
            assert len(set(paths)) == 3 and len(live_session.recovery) == 3
            assert client.post('/api/session/end', headers=headers, json={'session_id':sid}).status_code == 204
            assert sid not in session_service._sessions and not live_session.recovery and not live_session.participant_aliases
            assert all(profile._embedding is None for profile in saved_profiles)
            assert client.get('/api/voice/status', headers=headers).status_code == 403
    finally:
        bridge.stdin.close()
        try: bridge.wait(timeout=20)
        except subprocess.TimeoutExpired:
            bridge.kill(); bridge.wait()
        bridge.stdout.close(); bridge.stderr.close()
        session_service.clear_for_tests()
