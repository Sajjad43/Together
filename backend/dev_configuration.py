"""Local profile definitions and sanitized, no-model-load configuration inspection."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path

from dotenv import load_dotenv
from services.diarization_config import load_diarization_config
from services.speaker_matching import load_matching_policy
from services.transcription_client import _service_url, _timeout_seconds
from services.config_values import boolean
from transcription.config import load_model_configuration, word_timestamps_enabled

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
FROZEN = ROOT / 'PHASE_7_9B_FROZEN_CONFIG.json'
FROZEN_SHA256 = '49687931573ca8730cb541b2069d75694a443746ba9b06875abcaf248ed070be'


def load_frozen(path: Path = FROZEN) -> dict:
    try:
        raw = path.read_bytes()
    except OSError:
        raise ValueError('Original frozen configuration is missing; provide the original artifact, not the example.') from None
    if hashlib.sha256(raw).hexdigest() != FROZEN_SHA256:
        raise ValueError('Frozen configuration does not match the historical artifact hash; do not substitute the example.')
    try:
        config = json.loads(raw)
        if [config[k] for k in ('min_similarity', 'min_margin', 'min_speech_seconds')] != [0.4, 0.1, 1]:
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise ValueError('Frozen configuration is invalid.') from None
    return config


def profile_settings(profile: str, *, frozen: Path = FROZEN) -> dict[str, str]:
    if profile not in ('mock', 'local', 'public'):
        raise ValueError('Choose mock, local or public.')
    settings = {
        'TOGETHER_DEV_PROFILE': profile, 'TOGETHER_ENV': 'development',
        'TOGETHER_PUBLIC_AUDIO_TESTING': 'false', 'TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS': 'false',
        'TOGETHER_PUBLIC_AUDIO_EXCLUSIVE': 'false', 'TOGETHER_PUBLIC_AUDIO_KEY': '',
        'ENABLE_TRANSCRIPTION_DEBUG': 'false', 'TRANSCRIPTION_DEBUG_TRANSCRIPTS': 'false',
        'TRANSCRIPTION_ENABLED': 'false' if profile == 'mock' else 'true',
        'TRANSCRIPTION_SERVICE_URL': 'http://127.0.0.1:8001', 'TRANSCRIPTION_SERVICE_SECRET': '',
        'TOGETHER_STT_SHARED_SECRET': '', 'DIARIZATION_ENABLED': 'false' if profile == 'mock' else 'true',
        'DIARIZATION_MODE': 'auto', 'DIARIZATION_NUM_SPEAKERS': '', 'DIARIZATION_MIN_SPEAKERS': '1',
        'DIARIZATION_MAX_SPEAKERS': '5', 'DIARIZATION_FALLBACK_TO_AGGREGATE': 'true',
        'VOICE_MATCHING_ENABLED': 'false', 'VOICE_MATCH_CALIBRATED': 'false',
        'VOICE_MATCH_MIN_SIMILARITY': '', 'VOICE_MATCH_MIN_MARGIN': '', 'VOICE_MATCH_MIN_SPEECH_SECONDS': '',
        'VOICE_CLEAN_SPEECH_MODE': 'discard', 'TRANSCRIPT_BOUNDARY_GUARD_SECONDS': '0',
        'TRANSCRIPT_MERGE_GAP_SECONDS': '1', 'TRANSCRIPTION_TIMEOUT_SECONDS': '120',
        'DIARIZATION_TIMEOUT_SECONDS': '120', 'TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS': '120',
        'TOGETHER_STT_MODEL_NAME': 'tiny.en', 'TOGETHER_STT_MODEL_REPOSITORY': 'Systran/faster-whisper-tiny.en',
        'TOGETHER_STT_MODEL_CACHE': str(BACKEND / 'transcription' / 'models'),
        'TOGETHER_STT_DEVICE': 'cpu', 'TOGETHER_STT_COMPUTE_TYPE': 'int8',
        'TOGETHER_STT_CPU_THREADS': '4', 'TOGETHER_STT_NUM_WORKERS': '1', 'TOGETHER_STT_BEAM_SIZE': '1',
        'TOGETHER_STT_LANGUAGE': 'en', 'WORD_TIMESTAMPS_ENABLED': 'true',
        'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0',
        'VITE_USE_MOCK_API': 'true' if profile == 'mock' else 'false',
        'VITE_VOICE_ENROLLMENT_ENABLED': 'true', 'VITE_PUBLIC_AUDIO_TESTING': 'true' if profile == 'public' else 'false',
        'VITE_SHOW_TRANSCRIPTION_DEBUG': 'false', 'VITE_DEV_TRANSCRIPT_DEBUG': 'false',
        'VITE_ENROLLMENT_MOCK_OUTCOME': 'success', 'VITE_API_BASE_URL': '',
        'VITE_ENROLLMENT_DURATION_SECONDS': '15', 'VITE_MAX_ENROLLMENT_PARTICIPANTS': '5',
        'VITE_CONVERSATION_PROCESSING_TIMEOUT_MS': '600000',
        'VITE_BACKEND_PROXY_TARGET': 'http://127.0.0.1:8011' if profile == 'public' else 'http://127.0.0.1:8010',
    }
    if profile == 'public':
        config = load_frozen(frozen)
        settings.update({'TOGETHER_PUBLIC_AUDIO_TESTING': 'true', 'TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS': 'true',
            'TOGETHER_PUBLIC_AUDIO_EXCLUSIVE': 'true', 'DIARIZATION_FALLBACK_TO_AGGREGATE': 'false',
            'VOICE_MATCHING_ENABLED': 'true', 'VOICE_MATCH_CALIBRATED': 'true',
            'VOICE_MATCH_MIN_SIMILARITY': str(config['min_similarity']), 'VOICE_MATCH_MIN_MARGIN': str(config['min_margin']),
            'VOICE_MATCH_MIN_SPEECH_SECONDS': str(config['min_speech_seconds']), 'VOICE_CLEAN_SPEECH_MODE': 'subtract',
            'TRANSCRIPT_BOUNDARY_GUARD_SECONDS': '0.2'})
    return settings


def asset_status(root: Path = BACKEND) -> dict[str, bool]:
    community = root / 'diarization' / 'models' / 'community-1'
    cache = Path(os.getenv('TOGETHER_STT_MODEL_CACHE', str(root / 'transcription' / 'models')))
    def whisper_available(name: str) -> bool:
        if name not in ('tiny.en', 'base.en'): return False
        snapshot_root = cache / f'models--Systran--faster-whisper-{name}' / 'snapshots'
        try:
            snapshots = [p for p in snapshot_root.iterdir() if p.is_dir()] if snapshot_root.is_dir() else []
        except OSError:
            return False
        return any(all((p / f).is_file() for f in ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')) for p in snapshots)
    return {
        'whisper_tiny_en': whisper_available('tiny.en'),
        'whisper_selected_model': whisper_available(os.getenv('TOGETHER_STT_MODEL_NAME', 'tiny.en')),
        'community1': all((community / f).is_file() for f in ('config.yaml', 'segmentation/pytorch_model.bin', 'embedding/pytorch_model.bin', 'plda/plda.npz', 'plda/xvec_transform.npz')),
        'wespeaker': (community / 'embedding' / 'pytorch_model.bin').is_file(),
    }


def positive_number(name: str, default: str) -> float:
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        raise ValueError(f'{name} must be a positive finite number.') from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be a positive finite number.')
    return value


def flag(name: str, default: str = 'false') -> bool:
    return boolean(name, default)


def vite_flag(name: str, default: str = 'false') -> bool:
    value = os.getenv(name, default).strip()
    if value not in ('true', 'false'):
        raise ValueError(f'{name} must be exactly true or false for Vite.')
    return value == 'true'


def sanitized_configuration() -> dict:
    mode = os.getenv('TOGETHER_DEV_PROFILE', 'custom').strip().lower()
    if mode not in ('mock', 'local', 'public', 'custom'):
        raise ValueError('Invalid development profile.')
    diar = load_diarization_config()
    try:
        matching, policy = load_matching_policy()
    except ValueError:
        raise ValueError('Invalid voice matching policy.') from None
    model = load_model_configuration()
    _service_url()
    stt_timeout = _timeout_seconds()
    service_timeout = positive_number('TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS', '120')
    browser_timeout = positive_number('VITE_CONVERSATION_PROCESSING_TIMEOUT_MS', '600000')
    try:
        boundary = float(os.getenv('TRANSCRIPT_BOUNDARY_GUARD_SECONDS', '0'))
        merge = float(os.getenv('TRANSCRIPT_MERGE_GAP_SECONDS', '1'))
    except ValueError:
        raise ValueError('Invalid transcript timing setting.') from None
    if not math.isfinite(boundary) or not 0 <= boundary <= 1 or not math.isfinite(merge) or merge < 0:
        raise ValueError('Invalid transcript timing setting.')
    clean = os.getenv('VOICE_CLEAN_SPEECH_MODE', 'discard').strip().lower()
    if clean not in ('discard', 'subtract'):
        raise ValueError('VOICE_CLEAN_SPEECH_MODE must be discard or subtract.')
    requested_public = flag('TOGETHER_PUBLIC_AUDIO_TESTING')
    requested_diagnostics = flag('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS')
    requested_exclusive = flag('TOGETHER_PUBLIC_AUDIO_EXCLUSIVE')
    public = os.getenv('TOGETHER_ENV', '').strip().lower() == 'development' and requested_public
    frontend_public = vite_flag('VITE_PUBLIC_AUDIO_TESTING')
    mock_api = vite_flag('VITE_USE_MOCK_API', 'true')
    enrollment = vite_flag('VITE_VOICE_ENROLLMENT_ENABLED')
    vite_flag('VITE_SHOW_TRANSCRIPTION_DEBUG'); vite_flag('VITE_DEV_TRANSCRIPT_DEBUG')
    return {'profile': mode, 'mock_api': mock_api,
        'voice_enrollment': enrollment, 'frontend_public_testing': frontend_public and not mock_api and enrollment,
        'transcription': flag('TRANSCRIPTION_ENABLED'), 'diarization': diar.enabled, 'speaker_mode': diar.mode,
        'voice_matching': matching, 'calibrated': flag('VOICE_MATCH_CALIBRATED'), 'identity_acceptance': policy['enabled'], 'overlap_handling': clean,
        'boundary_guard_seconds': boundary, 'transcription_timeout_seconds': stt_timeout,
        'transcription_service_timeout_seconds': service_timeout, 'diarization_timeout_seconds': diar.timeout,
        'voice_worker_timeout_seconds_per_io': 120, 'session_expiry_seconds': 1800,
        'frontend_timeout_ms': browser_timeout, 'model': model.model_name, 'device': model.device,
        'compute_type': model.compute_type, 'word_timestamps': word_timestamps_enabled(),
        'public_testing': public,
        'public_diagnostics': public and requested_diagnostics, 'public_exclusive': public and requested_exclusive,
        'assets': asset_status()}


def main() -> int:
    parser = argparse.ArgumentParser(description='Sanitized local development configuration.')
    parser.add_argument('command', choices=('profile-env', 'inspect', 'assets'))
    parser.add_argument('--profile', choices=('mock', 'local', 'public'))
    args = parser.parse_args()
    try:
        if args.command == 'profile-env':
            if not args.profile: raise ValueError('Choose a profile.')
            result = profile_settings(args.profile)
        elif args.command == 'assets':
            result = asset_status()
        else:
            load_dotenv(BACKEND / '.env', override=False)
            if args.profile: os.environ.update(profile_settings(args.profile))
            result = sanitized_configuration()
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, RuntimeError) as error:
        # Config errors contain field names only, never raw environment values.
        print(f'Configuration error: {error}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
