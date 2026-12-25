"""Standalone local audio transcription with the cached Faster-Whisper model."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import av
import numpy as np

from transcription.config import ModelConfiguration, load_model_configuration, word_timestamps_enabled
from transcription.model_loader import ModelLoadError, load_model

SUPPORTED_EXTENSIONS = {".wav", ".webm", ".mp3", ".mp4", ".m4a", ".ogg"}
SILENCE_PEAK_THRESHOLD = 0.002


class TranscriptionError(RuntimeError):
    """An actionable local audio or model error that contains no audio content."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class TranscriptionWord:
    text: str
    start_seconds: float | None
    end_seconds: float | None
    probability: float | None
    segment_index: int


@dataclass(frozen=True)
class TranscriptionSegment:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class TranscriptionResult:
    status: Literal["completed", "no_speech"]
    language: str
    duration_seconds: float
    processing_time_seconds: float
    transcript: str
    segments: tuple[TranscriptionSegment, ...]
    words: tuple[TranscriptionWord, ...] = ()
    segments_without_words: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _validate_file(audio_path: Path) -> Path:
    path = audio_path.expanduser().resolve()
    if not path.is_file():
        raise TranscriptionError("missing_file", "The audio file does not exist.")
    if path.stat().st_size == 0:
        raise TranscriptionError("empty_audio", "The audio file is empty.")
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        formats = ", ".join(sorted(extension.removeprefix(".").upper() for extension in SUPPORTED_EXTENSIONS))
        raise TranscriptionError("unsupported_format", f"Supported audio formats are: {formats}.")
    return path


def _duration_and_signal(audio_path: Path) -> tuple[float, bool]:
    """Decode locally with PyAV to measure duration and identify true silence."""
    try:
        with av.open(str(audio_path), mode="r") as container:
            audio_streams = [stream for stream in container.streams if stream.type == "audio"]
            if not audio_streams:
                raise TranscriptionError("corrupted_audio", "The file does not contain a decodable audio stream.")

            stream = audio_streams[0]
            duration = 0.0
            decoded_frames = 0
            has_signal = False
            for frame in container.decode(stream):
                decoded_frames += 1
                if frame.sample_rate:
                    duration += frame.samples / frame.sample_rate
                samples = frame.to_ndarray()
                if samples.size == 0:
                    continue
                if np.issubdtype(samples.dtype, np.integer):
                    maximum = max(abs(np.iinfo(samples.dtype).min), np.iinfo(samples.dtype).max)
                    peak = float(np.max(np.abs(samples.astype(np.float64))) / maximum)
                else:
                    peak = float(np.max(np.abs(samples)))
                if peak >= SILENCE_PEAK_THRESHOLD:
                    has_signal = True

            if decoded_frames == 0 or duration <= 0:
                raise TranscriptionError("empty_audio", "The audio file contains no decodable audio frames.")
            return duration, has_signal
    except TranscriptionError:
        raise
    except (av.FFmpegError, OSError, ValueError) as error:
        raise TranscriptionError("corrupted_audio", "The audio file could not be decoded.") from error


def transcribe_audio(
    audio_path: str | Path,
    *,
    configuration: ModelConfiguration | None = None,
    include_word_timestamps: bool | None = None,
) -> TranscriptionResult:
    """Transcribe one local audio file without saving or printing its contents.

    The Faster-Whisper segment generator is fully consumed before processing time
    is calculated, ensuring the timing covers real transcription work.
    """
    path = _validate_file(Path(audio_path))
    duration_seconds, has_signal = _duration_and_signal(path)
    configuration = configuration or load_model_configuration()
    include_words = word_timestamps_enabled() if include_word_timestamps is None else include_word_timestamps

    if not has_signal:
        return TranscriptionResult(
            status="no_speech",
            language=configuration.language,
            duration_seconds=duration_seconds,
            processing_time_seconds=0.0,
            transcript="",
            segments=(),
        )

    try:
        model = load_model(configuration, local_files_only=True)
    except ModelLoadError as error:
        raise TranscriptionError("model_initialization_failed", str(error)) from error

    started_at = time.perf_counter()
    try:
        segment_generator, information = model.transcribe(
            str(path),
            beam_size=configuration.beam_size,
            language=configuration.language,
            vad_filter=True,
            word_timestamps=include_words,
        )
        segment_list = []
        words = []
        segments_without_words = []
        for segment in segment_generator:
            if not segment.text.strip():
                continue
            index = len(segment_list)
            segment_list.append(TranscriptionSegment(round(float(segment.start), 3), round(float(segment.end), 3), segment.text.strip()))
            if include_words:
                segment_words = getattr(segment, "words", None)
                if not segment_words:
                    segments_without_words.append(index)
                for word in segment_words or ():
                    start = getattr(word, "start", None)
                    end = getattr(word, "end", None)
                    probability = getattr(word, "probability", None)
                    words.append(TranscriptionWord(word.word, float(start) if start is not None else None, float(end) if end is not None else None, float(probability) if probability is not None else None, index))
        segments = tuple(segment_list)
    except (av.FFmpegError, OSError, ValueError, RuntimeError) as error:
        raise TranscriptionError("transcription_failed", "Local speech transcription could not complete for this file.") from error
    processing_time = round(time.perf_counter() - started_at, 3)

    if not segments:
        return TranscriptionResult(
            status="no_speech",
            language=getattr(information, "language", None) or configuration.language,
            duration_seconds=duration_seconds,
            processing_time_seconds=processing_time,
            transcript="",
            segments=(),
        )

    return TranscriptionResult(
        status="completed",
        language=getattr(information, "language", None) or configuration.language,
        duration_seconds=duration_seconds,
        processing_time_seconds=processing_time,
        transcript=" ".join(segment.text for segment in segments),
        segments=segments,
        words=tuple(words),
        segments_without_words=tuple(segments_without_words),
    )
