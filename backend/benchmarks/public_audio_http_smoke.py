"""Run a single real public-audio session against an isolated local HTTP server."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import httpx

BACKEND = Path(__file__).resolve().parents[1]
ROOT = Path.home() / 'Downloads' / 'Together-rounds'
if not (BACKEND.parent / 'PHASE_7_9B_FROZEN_CONFIG.json').is_file():
    raise SystemExit('Original frozen configuration is missing; provide the original artifact, not the example.')
policy = json.loads((BACKEND.parent / 'PHASE_7_9B_FROZEN_CONFIG.json').read_text(encoding='utf-8'))
assert [policy[k] for k in ('min_similarity', 'min_margin', 'min_speech_seconds')] == [0.4, 0.1, 1]
key = secrets.token_urlsafe(32)
env = {**os.environ, 'TOGETHER_ENV': 'development', 'TOGETHER_PUBLIC_AUDIO_TESTING': 'true',
       'TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS': 'true', 'TOGETHER_PUBLIC_AUDIO_KEY': key,
       'TOGETHER_PUBLIC_AUDIO_EXCLUSIVE': 'true',
       'TRANSCRIPTION_ENABLED': 'true', 'TRANSCRIPTION_SERVICE_URL': 'http://127.0.0.1:8001',
       'DIARIZATION_ENABLED': 'true', 'DIARIZATION_MODE': 'auto', 'DIARIZATION_FALLBACK_TO_AGGREGATE': 'false',
       'VOICE_MATCHING_ENABLED': 'true', 'VOICE_MATCH_CALIBRATED': 'true',
       'VOICE_MATCH_MIN_SIMILARITY': str(policy['min_similarity']), 'VOICE_MATCH_MIN_MARGIN': str(policy['min_margin']),
       'VOICE_MATCH_MIN_SPEECH_SECONDS': str(policy['min_speech_seconds']), 'VOICE_CLEAN_SPEECH_MODE': 'subtract',
       'TRANSCRIPT_BOUNDARY_GUARD_SECONDS': '0.2', 'ENABLE_TRANSCRIPTION_DEBUG': 'false',
       'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0'}


def main():
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', 8012)) == 0:
            raise RuntimeError('Port 8012 is already in use; no test server was started')
    proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8012', '--no-access-log'],
        cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    session = token = None
    try:
        with httpx.Client(base_url='http://127.0.0.1:8012', timeout=300., trust_env=False) as c:
            for _ in range(60):
                if proc.poll() is not None: raise RuntimeError('Local test server did not start')
                try:
                    if c.get('/health', timeout=1).status_code == 200: break
                except httpx.HTTPError: time.sleep(.5)
            else: raise RuntimeError('Local test server health timed out')
            r = c.post('/api/session/start', headers={'X-Public-Audio-Key': key}); r.raise_for_status()
            session = r.json(); token = r.headers['x-voice-session-token']
            headers = {'X-Session-ID': session['session_id'], 'X-Voice-Session-Token': token}
            r = c.post('/api/voice/participant', headers=headers, json={'display_name': 'P01'}); r.raise_for_status()
            pid = r.json()['participant_id']
            with (ROOT/'enrollment'/'P01_enroll.wav').open('rb') as f:
                r = c.post('/api/voice/enroll', headers=headers, data={'session_id': session['session_id'], 'participant_id': pid, 'display_name': 'P01'}, files={'audio_file': ('P01_enroll.wav', f, 'audio/wav')})
            r.raise_for_status(); assert r.json()['status'] == 'ENROLLED'
            print('Real HTTP enrollment: ENROLLED', flush=True)
            with (ROOT/'audio'/'round_01.wav').open('rb') as f:
                r = c.post('/api/conversation/reflect', headers={'X-Voice-Session-Token': token}, data={'session_id': session['session_id'], 'round_id': session['round_id']}, files={'audio_segments': ('round_01.wav', f, 'audio/wav')})
            if not r.is_success:
                print(f"Real HTTP conversation failed: HTTP {r.status_code}; stage={r.headers.get('X-Public-Test-Failure', 'unavailable')}", flush=True)
            r.raise_for_status(); result = r.json(); debug = result.get('public_test_debug', {})
            assert debug.get('diarization_status') == 'completed' and debug.get('matching_status') == 'completed'
            assert result['round_id'] != session['round_id'] and debug.get('aggregate_transcript') and debug.get('llm_ready_transcript')
            assert all('vector' not in item for item in debug.get('matching', []))
            print(f"Real HTTP conversation: completed; detected={debug['detected_speakers']}; matching={debug['matching_status']}; advanced={result['round_id']}; elapsed={debug['processing_seconds']:.2f}s", flush=True)
            r = c.post('/api/session/end', headers={'X-Voice-Session-Token': token}, json={'session_id': session['session_id']}); r.raise_for_status()
            session = None
            print('Real HTTP session cleanup: requested successfully', flush=True)
    finally:
        if session and token:
            try: httpx.post('http://127.0.0.1:8012/api/session/end', headers={'X-Voice-Session-Token': token}, json={'session_id': session['session_id']}, timeout=5., trust_env=False)
            except httpx.HTTPError: pass
        proc.terminate()
        try: proc.wait(timeout=10)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()


if __name__ == '__main__': main()
