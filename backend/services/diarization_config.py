"""Validated local diarization settings; disabled unless explicitly enabled."""
import math
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class DiarizationConfig:
    enabled: bool
    mode: str
    num_speakers: int | None
    min_speakers: int
    max_speakers: int
    fallback: bool
    timeout: float


def _boolean(name, default):
    value = os.getenv(name, default).strip().lower()
    if value not in ('true', 'false', '1', '0'):
        raise ValueError(f'{name} must be true or false')
    return value in ('true', '1')


def load_diarization_config():
    enabled = _boolean('DIARIZATION_ENABLED', 'false')
    mode = os.getenv('DIARIZATION_MODE', 'auto').strip().lower()
    try:
        raw_count = os.getenv('DIARIZATION_NUM_SPEAKERS', '').strip()
        count = int(raw_count) if raw_count else None
        minimum = int(os.getenv('DIARIZATION_MIN_SPEAKERS', '1'))
        maximum = int(os.getenv('DIARIZATION_MAX_SPEAKERS', '5'))
        timeout = float(os.getenv('DIARIZATION_TIMEOUT_SECONDS', '120'))
    except ValueError as exc:
        raise ValueError('Invalid numeric diarization setting') from exc
    if mode not in ('auto', 'fixed', 'range') or minimum < 1 or maximum < minimum or (count is not None and count < 1) or (mode == 'fixed' and count is None) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Invalid diarization configuration')
    return DiarizationConfig(enabled, mode, count, minimum, maximum, _boolean('DIARIZATION_FALLBACK_TO_AGGREGATE', 'true'), timeout)
