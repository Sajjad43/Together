"""Async internal client for Together's loopback-only transcription service."""

from __future__ import annotations

import os
import math
import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from services.audio_validation import ValidatedAudioFile
from services.config_values import boolean


class TranscriptionClientError(RuntimeError):
    """A safe service-to-service error that never includes transcript text."""


class TranscriptionUnavailableError(TranscriptionClientError):
    pass


class TranscriptionTimeoutError(TranscriptionClientError):
    pass


class NoSpeechDetectedError(TranscriptionClientError):
    pass


@dataclass(frozen=True)
class TranscriptSegment:
    source_segment_index: int
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class TranscriptWord:
    source_segment_index: int
    segment_index: int
    text: str
    start_seconds: float | None
    end_seconds: float | None
    probability: float | None


@dataclass(frozen=True)
class TranscriptionResult:
    status: str
    language: str
    audio_duration_seconds: float
    processing_time_seconds: float
    transcript: str
    segments: tuple[TranscriptSegment, ...]
    words: tuple[TranscriptWord, ...] = ()
    audio_segment_durations: tuple[float, ...] = ()
    segments_without_words: tuple[tuple[int, int], ...] = ()
    model_name: str | None = None

    @property
    def word_count(self) -> int:
        return len(re.findall(r"[A-Za-z0-9']+", self.transcript))


def transcription_enabled() -> bool:
    return boolean('TRANSCRIPTION_ENABLED')


def development_transcript_debug_enabled() -> bool:
    """Allow transcript text only with two explicit local-development settings."""
    environment = os.getenv("TOGETHER_ENV", "production").strip().lower()
    enabled = os.getenv("ENABLE_TRANSCRIPTION_DEBUG", os.getenv("TRANSCRIPTION_DEBUG_TRANSCRIPTS", "false")).strip().lower()
    return environment == "development" and enabled in {"1", "true", "yes", "on"}


def _timeout_seconds() -> float:
    try:
        timeout = float(os.getenv("TRANSCRIPTION_TIMEOUT_SECONDS", "120"))
    except ValueError as error:
        raise TranscriptionUnavailableError("The transcription timeout configuration is invalid.") from error
    if not math.isfinite(timeout) or timeout <= 0:
        raise TranscriptionUnavailableError("The transcription timeout configuration must be positive.")
    return timeout


def _service_url() -> str:
    url = os.getenv("TRANSCRIPTION_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ''
        local = host == 'localhost' or ipaddress.ip_address(host).is_loopback
    except ValueError:
        raise TranscriptionUnavailableError('The transcription service must use a local loopback address.') from None
    if parsed.scheme != 'http' or not local or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise TranscriptionUnavailableError('The transcription service must use a local loopback address.')
    return url


def _mime_type(segment: ValidatedAudioFile) -> str:
    return {"webm": "audio/webm", "wav": "audio/wav", "mp4": "audio/mp4", "ogg": "audio/ogg"}.get(segment.format_name, "application/octet-stream")


class TranscriptionClient:
    async def transcribe(self, audio_segments: list[ValidatedAudioFile]) -> TranscriptionResult:
        """Send validated files in order without creating another on-disk audio copy."""
        if not audio_segments:
            raise TranscriptionClientError("No validated audio segments were supplied.")

        handles = []
        files = []
        try:
            for index, segment in enumerate(audio_segments, start=1):
                handle = Path(segment.path).open("rb")
                handles.append(handle)
                files.append(("audio_segments", (f"segment-{index}.{segment.format_name}", handle, _mime_type(segment))))

            headers: dict[str, str] = {}
            shared_secret = os.getenv("TRANSCRIPTION_SERVICE_SECRET")
            if shared_secret:
                headers["X-Together-Internal-Secret"] = shared_secret

            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(_timeout_seconds()), trust_env=False) as client:
                    response = await client.post(f"{_service_url()}/transcribe", files=files, headers=headers)
            except httpx.TimeoutException as error:
                raise TranscriptionTimeoutError("The local transcription service exceeded the development timeout.") from error
            except httpx.HTTPError as error:
                raise TranscriptionUnavailableError("The local transcription service is unavailable.") from error
        finally:
            for handle in handles:
                handle.close()

        if response.status_code == 503:
            raise TranscriptionUnavailableError("The local transcription service is unavailable or busy. Please retry.")
        if response.status_code == 504:
            raise TranscriptionTimeoutError("The local transcription service exceeded the development timeout.")
        if response.status_code >= 400:
            raise TranscriptionClientError("The local transcription service rejected the validated audio.")

        try:
            payload = response.json()
            segments = tuple(
                TranscriptSegment(
                    source_segment_index=int(segment["source_segment_index"]),
                    start_seconds=float(segment["start_seconds"]),
                    end_seconds=float(segment["end_seconds"]),
                    text=str(segment["text"]),
                )
                for segment in payload["segments"]
            )
            result = TranscriptionResult(
                status=str(payload["status"]),
                language=str(payload["language"]),
                audio_duration_seconds=float(payload["audio_duration_seconds"]),
                processing_time_seconds=float(payload["processing_time_seconds"]),
                transcript=str(payload["transcript"]),
                segments=segments,
                words=tuple(TranscriptWord(source_segment_index=int(word['source_segment_index']), segment_index=int(word['segment_index']), text=str(word['text']), start_seconds=float(word['start_seconds']) if word.get('start_seconds') is not None else None, end_seconds=float(word['end_seconds']) if word.get('end_seconds') is not None else None, probability=float(word['probability']) if word.get('probability') is not None else None) for word in payload.get('words', [])),
                audio_segment_durations=tuple(float(duration) for duration in payload.get('audio_segment_durations', [])),
                segments_without_words=tuple((int(pair[0]), int(pair[1])) for pair in payload.get('segments_without_words', [])),
                model_name=str(payload['model_name']) if payload.get('model_name') is not None else None,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise TranscriptionUnavailableError("The local transcription service returned an invalid response.") from error

        if result.status == "no_speech":
            raise NoSpeechDetectedError("No speech was detected. Continue the discussion and try again when ready.")
        if result.status != "completed":
            raise TranscriptionUnavailableError("The local transcription service returned an unknown status.")
        return result


transcription_client = TranscriptionClient()
