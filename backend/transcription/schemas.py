"""HTTP response schemas for the local loopback transcription service."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["healthy", "unavailable"]
    model_name: str
    model_ready: bool
    device: str
    compute_type: str


class TranscriptSegmentResponse(BaseModel):
    source_segment_index: int = Field(ge=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    text: str


class TranscriptWordResponse(BaseModel):
    source_segment_index: int = Field(ge=1)
    segment_index: int = Field(ge=0)
    text: str
    start_seconds: float | None = None
    end_seconds: float | None = None
    probability: float | None = None


class TranscriptionResponse(BaseModel):
    status: Literal["completed", "no_speech"]
    language: str
    audio_duration_seconds: float = Field(ge=0)
    processing_time_seconds: float = Field(ge=0)
    transcript: str
    segments: list[TranscriptSegmentResponse]
    words: list[TranscriptWordResponse] = Field(default_factory=list)
    segments_without_words: list[tuple[int, int]] = Field(default_factory=list)
    audio_segment_durations: list[float] = Field(default_factory=list)
    model_name: str | None = None
