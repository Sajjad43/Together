"""Start an isolated loopback public-audio development backend."""
import getpass
import json
import os
from pathlib import Path

config_path = Path(__file__).resolve().parents[1] / 'PHASE_7_9B_FROZEN_CONFIG.json'
config = json.loads(config_path.read_text(encoding='utf-8'))
if [config[k] for k in ('min_similarity', 'min_margin', 'min_speech_seconds')] != [0.4, 0.1, 1]:
    raise SystemExit('Frozen experimental matching policy does not match the requested settings.')
key = getpass.getpass('Choose a local testing key (at least 24 ASCII characters): ')
if len(key) < 24 or not key.isascii():
    raise SystemExit('The local testing key must contain at least 24 ASCII characters.')
os.environ.update({
    'TOGETHER_ENV': 'development', 'TOGETHER_PUBLIC_AUDIO_TESTING': 'true',
    'TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS': 'true', 'TOGETHER_PUBLIC_AUDIO_KEY': key,
    'TOGETHER_PUBLIC_AUDIO_EXCLUSIVE': 'true',
    'TRANSCRIPTION_ENABLED': 'true', 'TRANSCRIPTION_SERVICE_URL': 'http://127.0.0.1:8001',
    'DIARIZATION_ENABLED': 'true', 'DIARIZATION_MODE': 'auto', 'DIARIZATION_FALLBACK_TO_AGGREGATE': 'false',
    'VOICE_MATCHING_ENABLED': 'true', 'VOICE_MATCH_CALIBRATED': 'true',
    'VOICE_MATCH_MIN_SIMILARITY': str(config['min_similarity']), 'VOICE_MATCH_MIN_MARGIN': str(config['min_margin']),
    'VOICE_MATCH_MIN_SPEECH_SECONDS': str(config['min_speech_seconds']), 'VOICE_CLEAN_SPEECH_MODE': 'subtract',
    'TRANSCRIPT_BOUNDARY_GUARD_SECONDS': '0.2', 'ENABLE_TRANSCRIPTION_DEBUG': 'false',
    'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0',
})
import uvicorn

if __name__ == '__main__':
    uvicorn.run('main:app', host='127.0.0.1', port=8011, workers=1, access_log=False)
