"""Offline, process-local WeSpeaker embeddings. Never log or persist vectors."""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from threading import Lock
from typing import Any

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'

import numpy as np
import torch
from scipy.signal import resample_poly

MODEL_PATH = Path(__file__).resolve().parent / 'models/community-1/embedding/pytorch_model.bin'
SAMPLE_RATE = 16000
MIN_SECONDS = 1.0  # Experimental input gate, not an accuracy guarantee.
MIN_RMS = 1e-4  # Numerical silence gate, not speech or consent detection.


class EmbeddingError(ValueError):
    """An input or model error that never includes recording content."""


@dataclass(frozen=True)
class VoiceEmbedding:
    vector: np.ndarray = field(repr=False)
    model_id: str
    duration_seconds: float
    extraction_seconds: float

    @property
    def dimensions(self) -> int:
        return int(self.vector.size)


def normalize_embedding(vector: Any, expected_dimensions: int | None = None) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float64).reshape(-1)
    if not array.size or not np.isfinite(array).all():
        raise EmbeddingError('Embedding is empty or contains non-finite values.')
    if expected_dimensions is not None and array.size != expected_dimensions:
        raise EmbeddingError('Embedding dimensions do not match the loaded model.')
    norm = float(np.linalg.norm(array))
    if not np.isfinite(norm) or norm <= 1e-12:
        raise EmbeddingError('Embedding is a zero or invalid vector.')
    return (array / norm).astype(np.float32)


def prepare_waveform(audio: Any, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Return mono 16 kHz samples. Arrays use channels-first for stereo."""
    if isinstance(audio, (str, Path)):
        path = Path(audio).expanduser()
        if not path.is_file() or path.stat().st_size == 0:
            raise EmbeddingError('Audio file is missing or empty.')
        try:
            from diarization.test_diarization import decode_audio
            samples = decode_audio(path).detach().cpu().numpy()
        except Exception as exc:
            raise EmbeddingError('Audio could not be decoded by the local decoder.') from exc
        sample_rate = SAMPLE_RATE
    else:
        try:
            if isinstance(audio, torch.Tensor):
                samples = audio.detach().cpu().numpy()
            else:
                samples = np.asarray(audio)
        except (ValueError, TypeError) as exc:
            raise EmbeddingError('Audio must be a numeric waveform.') from exc
    if not isinstance(sample_rate, int) or sample_rate <= 0:
        raise EmbeddingError('Sample rate must be a positive integer.')
    if not np.issubdtype(samples.dtype, np.number) or np.iscomplexobj(samples):
        raise EmbeddingError('Audio must contain real numeric samples.')
    if np.issubdtype(samples.dtype, np.integer):
        raise EmbeddingError('Provide decoded floating-point audio, not integer PCM.')
    if samples.ndim == 2:
        if samples.shape[0] < 1 or samples.shape[0] > 8:
            raise EmbeddingError('Waveforms must use channels-first layout.')
        samples = samples.mean(axis=0)
    if samples.ndim != 1 or samples.size == 0 or not np.issubdtype(samples.dtype, np.number):
        raise EmbeddingError('Audio must be a nonempty numeric waveform.')
    samples = samples.astype(np.float32, copy=False)
    if not np.isfinite(samples).all():
        raise EmbeddingError('Audio contains non-finite samples.')
    if sample_rate != SAMPLE_RATE:
        ratio = Fraction(SAMPLE_RATE, sample_rate)
        samples = resample_poly(samples, ratio.numerator, ratio.denominator).astype(np.float32)
    return samples


class VoiceEmbeddingExtractor:
    """Load one supported public model and reuse it for all calls in a process."""
    def __init__(self, model_path: Path = MODEL_PATH):
        if not model_path.is_file():
            raise EmbeddingError('Cached embedding model is unavailable.')
        from pyannote.audio import Inference, Model
        start = time.perf_counter()
        self.model_id = 'community1-wespeaker-sha256:' + hashlib.sha256(model_path.read_bytes()).hexdigest()
        try:
            model = Model.from_pretrained(str(model_path))
            if model is None:
                raise ValueError('Model did not load')
            self.inference = Inference(model, window='whole')
            self.inference.to(torch.device('cpu'))
        except Exception as exc:
            raise EmbeddingError('Cached embedding model could not be loaded offline.') from exc
        self.model_loading_seconds = time.perf_counter() - start
        self.dimensions: int | None = None
        self._lock = Lock()

    def extract(self, audio: Any, *, sample_rate: int = SAMPLE_RATE, start_seconds: float | None = None, end_seconds: float | None = None) -> VoiceEmbedding:
        samples = prepare_waveform(audio, sample_rate)
        if (start_seconds is None) != (end_seconds is None):
            raise EmbeddingError('Provide both interval start and end.')
        if start_seconds is not None and end_seconds is not None:
            if not np.isfinite([start_seconds, end_seconds]).all() or start_seconds < 0 or end_seconds <= start_seconds or end_seconds > len(samples) / SAMPLE_RATE + 1e-8:
                raise EmbeddingError('The requested interval is outside the recording.')
            samples = samples[round(start_seconds * SAMPLE_RATE):round(end_seconds * SAMPLE_RATE)]
        duration = len(samples) / SAMPLE_RATE
        if duration < MIN_SECONDS:
            raise EmbeddingError('Audio is too short for this experimental extractor.')
        if float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))) < MIN_RMS:
            raise EmbeddingError('Audio is silent or too quiet for this experimental extractor.')
        started = time.perf_counter()
        try:
            with self._lock, torch.inference_mode():
                raw = self.inference({'waveform': torch.from_numpy(samples.copy()).unsqueeze(0), 'sample_rate': SAMPLE_RATE})
                vector = normalize_embedding(raw, self.dimensions)
                if self.dimensions is None:
                    self.dimensions = int(vector.size)
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError('Local embedding extraction failed.') from exc
        return VoiceEmbedding(vector, self.model_id, duration, time.perf_counter() - started)

    def extract_recording(self, audio: Any, *, sample_rate: int = SAMPLE_RATE) -> VoiceEmbedding:
        return self.extract(audio, sample_rate=sample_rate)

    def extract_interval(self, audio: Any, start_seconds: float, end_seconds: float, *, sample_rate: int = SAMPLE_RATE) -> VoiceEmbedding:
        return self.extract(audio, sample_rate=sample_rate, start_seconds=start_seconds, end_seconds=end_seconds)


_extractor: VoiceEmbeddingExtractor | None = None
_load_lock = Lock()


def get_extractor() -> VoiceEmbeddingExtractor:
    global _extractor
    with _load_lock:
        if _extractor is None:
            _extractor = VoiceEmbeddingExtractor()
        return _extractor


def release_extractor() -> None:
    """Drop the shared model reference before another model is loaded."""
    global _extractor
    with _load_lock:
        _extractor = None
