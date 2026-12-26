"""Configuration and launcher checks; no models or participant audio are loaded."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

import pytest
from dotenv import load_dotenv

import dev_configuration as dev
from services.speaker_matching import load_matching_policy
from services.transcription_client import TranscriptionUnavailableError, _timeout_seconds
from services.config_values import boolean


@pytest.mark.parametrize('profile,mock,transcription,matching,diagnostics', [
    ('mock', True, False, False, False), ('local', False, True, False, False), ('public', False, True, True, True),
])
def test_profiles_are_explicit_and_override_inherited_values(monkeypatch, profile, mock, transcription, matching, diagnostics):
    if profile == 'public' and not dev.FROZEN.exists(): pytest.skip('Original frozen artifact not available')
    monkeypatch.setenv('VOICE_MATCHING_ENABLED', 'true')
    monkeypatch.setenv('DIARIZATION_MODE', 'fixed')
    for key, value in dev.profile_settings(profile).items(): monkeypatch.setenv(key, value)
    result = dev.sanitized_configuration()
    assert result['mock_api'] is mock and result['transcription'] is transcription
    assert result['voice_matching'] is matching and result['public_diagnostics'] is diagnostics
    assert result['speaker_mode'] == 'auto'
    if profile == 'public':
        assert result['overlap_handling'] == 'subtract' and result['boundary_guard_seconds'] == .2
        assert os.environ['VOICE_MATCH_MIN_SIMILARITY'] == '0.4' and os.environ['VOICE_MATCH_MIN_MARGIN'] == '0.1'
        assert os.environ['VOICE_MATCH_MIN_SPEECH_SECONDS'] == '1'


def test_missing_invalid_or_substituted_frozen_artifact(tmp_path):
    with pytest.raises(ValueError, match='missing'): dev.load_frozen(tmp_path / 'missing.json')
    with pytest.raises(ValueError, match='missing'): dev.profile_settings('public', frozen=tmp_path / 'missing.json')
    fake = tmp_path / 'example.json'; fake.write_text('{"min_similarity":0.4,"min_margin":0.1,"min_speech_seconds":1}')
    with pytest.raises(ValueError, match='hash'): dev.load_frozen(fake)
    with pytest.raises(ValueError, match='Choose'): dev.profile_settings('unknown')


@pytest.mark.parametrize('value,expected', [('true', True), ('1', True), ('yes', True), ('on', True), ('false', False), ('0', False), ('no', False), ('off', False)])
def test_shared_boolean_values(monkeypatch, value, expected):
    monkeypatch.setenv('TOGETHER_TEST_BOOL', value)
    assert boolean('TOGETHER_TEST_BOOL') is expected


@pytest.mark.parametrize('name,value', [
    ('TRANSCRIPTION_ENABLED', 'maybe'), ('DIARIZATION_MODE', 'three'),
    ('DIARIZATION_TIMEOUT_SECONDS', 'nan'), ('VOICE_CLEAN_SPEECH_MODE', 'unknown'),
    ('TRANSCRIPT_BOUNDARY_GUARD_SECONDS', 'inf'), ('VITE_CONVERSATION_PROCESSING_TIMEOUT_MS', '0'),
    ('TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS', '-1'), ('TOGETHER_STT_DEVICE', 'cuda'),
    ('VOICE_MATCH_MIN_SIMILARITY', 'not-a-number'), ('TRANSCRIPTION_SERVICE_URL', 'https://example.invalid'),
    ('VITE_USE_MOCK_API', 'yes'), ('TOGETHER_PUBLIC_AUDIO_EXCLUSIVE', 'maybe'),
])
def test_invalid_configuration_is_rejected_without_echoing_values(monkeypatch, name, value):
    for key, setting in dev.profile_settings('local').items(): monkeypatch.setenv(key, setting)
    monkeypatch.setenv(name, value)
    with pytest.raises((ValueError, RuntimeError)) as error: dev.sanitized_configuration()
    assert value not in str(error.value) or value in ('0', '-1')


@pytest.mark.parametrize('raw', ['0', '-1', 'nan', 'inf', 'not-a-number'])
def test_backend_timeout_rejects_invalid_and_nonfinite_values(monkeypatch, raw):
    monkeypatch.setenv('TRANSCRIPTION_TIMEOUT_SECONDS', raw)
    with pytest.raises(TranscriptionUnavailableError): _timeout_seconds()


def test_defaults_are_safe_and_dotenv_does_not_override_process(monkeypatch, tmp_path):
    monkeypatch.delenv('VOICE_MATCHING_ENABLED', raising=False)
    monkeypatch.delenv('VOICE_MATCH_CALIBRATED', raising=False)
    for name in ('VOICE_MATCH_MIN_SIMILARITY', 'VOICE_MATCH_MIN_MARGIN', 'VOICE_MATCH_MIN_SPEECH_SECONDS'):
        monkeypatch.delenv(name, raising=False)
    assert load_matching_policy()[0] is False
    monkeypatch.delenv('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS', raising=False)
    assert dev.flag('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS') is False
    fixture = tmp_path / '.env'; fixture.write_text('TOGETHER_TEST_PRECEDENCE=file\n')
    monkeypatch.setenv('TOGETHER_TEST_PRECEDENCE', 'process')
    load_dotenv(fixture, override=False)
    assert os.environ['TOGETHER_TEST_PRECEDENCE'] == 'process'


def test_asset_check_reports_missing_and_does_not_load_models(monkeypatch, tmp_path):
    monkeypatch.delenv('TOGETHER_STT_MODEL_CACHE', raising=False)
    monkeypatch.setenv('TOGETHER_STT_MODEL_NAME', 'tiny.en')
    assert dev.asset_status(tmp_path) == {'whisper_tiny_en': False, 'whisper_selected_model': False, 'community1': False, 'wespeaker': False}
    snapshot = tmp_path / 'transcription/models/models--Systran--faster-whisper-tiny.en/snapshots/fixture'
    community = tmp_path / 'diarization/models/community-1'
    for path in [*(snapshot / name for name in ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')),
                 *(community / name for name in ('config.yaml', 'segmentation/pytorch_model.bin', 'embedding/pytorch_model.bin', 'plda/plda.npz', 'plda/xvec_transform.npz'))]:
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'fixture')
    assert all(dev.asset_status(tmp_path).values())
    monkeypatch.setenv('TOGETHER_STT_MODEL_NAME', 'base.en')
    assert dev.asset_status(tmp_path)['whisper_selected_model'] is False


def test_inspection_never_reports_secrets_and_preserves_active_files(monkeypatch):
    paths = [dev.BACKEND / '.env', dev.ROOT / 'frontend/.env', dev.ROOT / 'frontend/.env.local', dev.FROZEN]
    before = {p: hashlib.sha256(p.read_bytes()).digest() for p in paths if p.is_file()}
    for key, value in dev.profile_settings('local').items(): monkeypatch.setenv(key, value)
    monkeypatch.setenv('TRANSCRIPTION_SERVICE_SECRET', 'fictional-private-credential')
    monkeypatch.setenv('TOGETHER_PUBLIC_AUDIO_KEY', 'fictional-testing-secret')
    rendered = json.dumps(dev.sanitized_configuration())
    assert 'fictional-private-credential' not in rendered and 'fictional-testing-secret' not in rendered
    assert all(hashlib.sha256(path.read_bytes()).digest() == digest for path, digest in before.items())


def test_invalid_secret_like_value_is_not_in_configuration_errors(monkeypatch):
    for key, value in dev.profile_settings('local').items(): monkeypatch.setenv(key, value)
    monkeypatch.setenv('VOICE_MATCH_MIN_SIMILARITY', 'fictional-private-credential')
    with pytest.raises(ValueError) as error: dev.sanitized_configuration()
    assert 'fictional-private-credential' not in str(error.value)


@pytest.mark.skipif(os.name != 'nt', reason='PowerShell launchers target Windows')
@pytest.mark.parametrize('check_only', [True, False])
def test_launcher_refuses_occupied_port_without_disturbing_listener(check_only):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0)); listener.listen()
        port = listener.getsockname()[1]
        command = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(dev.ROOT / 'start-mock.ps1'), '-FrontendPort', str(port)]
        if check_only: command.append('-CheckOnly')
        result = subprocess.run(command, cwd=dev.ROOT, capture_output=True, text=True, timeout=90)
        assert result.returncode != 0 and 'occupied or unavailable' in result.stdout + result.stderr
        with socket.create_connection(('127.0.0.1', port), timeout=2): pass
