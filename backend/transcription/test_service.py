"""Tests for the isolated local transcription service."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from transcription import service
from transcription.config import load_model_configuration
from transcription.schemas import TranscriptSegmentResponse, TranscriptionResponse
from transcription.smoke_test import generate_fictional_wav
from transcription.transcriber import TranscriptionResult, TranscriptionSegment, TranscriptionWord


def fake_response() -> TranscriptionResponse:
    return TranscriptionResponse(
        status="completed", language="en", audio_duration_seconds=2.0, processing_time_seconds=0.1,
        transcript="fictional test", segments=[TranscriptSegmentResponse(source_segment_index=1, start_seconds=0.0, end_seconds=2.0, text="fictional test")],
    )


def test_health_and_transcribe_with_mocked_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "load_model", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(service, "_transcribe_paths", lambda *_args, **_kwargs: fake_response())
    with TestClient(service.create_app()) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["model_ready"] is True
        response = client.post("/transcribe", files=[("audio_segments", ("fictional.wav", b"mock", "audio/wav"))])
        assert response.status_code == 200
        assert response.json()["transcript"] == "fictional test"


def test_transcribe_requires_audio_segments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "load_model", lambda *_args, **_kwargs: object())
    with TestClient(service.create_app()) as client:
        assert client.post("/transcribe").status_code == 422


def test_combines_paused_segments_in_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    results = iter(
        [
            TranscriptionResult("completed", "en", 2.0, 0.1, "first", (TranscriptionSegment(0.0, 1.0, "first"),), (TranscriptionWord(" first", 0.1, 0.9, 0.9, 0),)),
            TranscriptionResult("completed", "en", 3.0, 0.1, "second", (TranscriptionSegment(0.5, 2.0, "second"),), (TranscriptionWord(" second", 0.5, 1.5, None, 0), TranscriptionWord("!", None, None, None, 0))),
        ]
    )
    monkeypatch.setattr(service, "transcribe_audio", lambda *_args, **_kwargs: next(results))
    response = service._transcribe_paths([tmp_path / "first.wav", tmp_path / "second.wav"], load_model_configuration())
    assert response.transcript == "first second"
    assert response.audio_duration_seconds == 5.0
    assert response.model_name == load_model_configuration().model_name
    assert [(segment.source_segment_index, segment.start_seconds, segment.end_seconds) for segment in response.segments] == [(1, 0.0, 1.0), (2, 2.5, 4.0)]
    assert [(word.source_segment_index, word.start_seconds, word.end_seconds) for word in response.words] == [(1, 0.1, 0.9), (2, 2.5, 3.5), (2, None, None)]


@pytest.mark.skipif(os.getenv("TOGETHER_RUN_STT_SMOKE") != "1", reason="Set TOGETHER_RUN_STT_SMOKE=1 to run the local model smoke test.")
def test_real_local_transcription_service_smoke() -> None:
    with tempfile.NamedTemporaryFile(prefix="together-service-fictional-", suffix=".wav", delete=False) as file:
        audio_path = Path(file.name)
    try:
        generate_fictional_wav(audio_path)
        with TestClient(service.create_app()) as client:
            with audio_path.open("rb") as audio_file:
                response = client.post("/transcribe", files=[("audio_segments", ("fictional.wav", audio_file, "audio/wav"))])
        assert response.status_code == 200
        assert response.json()["status"] == "completed"
        assert response.json()["segments"]
    finally:
        audio_path.unlink(missing_ok=True)
