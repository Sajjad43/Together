from datetime import UTC, datetime, timedelta
from io import BytesIO
import wave
import pytest

from tests.authenticated_client import AuthenticatedClient as TestClient

from main import app
from routes import conversation as conversation_route
from services.session_service import session_service
from services.transcription_client import NoSpeechDetectedError, TranscriptionResult, TranscriptSegment, TranscriptionUnavailableError

client = TestClient(app)


@pytest.fixture(autouse=True)
def local_test_defaults(monkeypatch):
    monkeypatch.setenv('TRANSCRIPTION_ENABLED', 'false')
    monkeypatch.setenv('DIARIZATION_ENABLED', 'false')


def valid_wav_bytes() -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16_000)
        wav_file.writeframes(b"\x00\x00" * 800)
    return buffer.getvalue()


def setup_function() -> None:
    session_service.clear_for_tests()


def test_health_check() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "service": "Together Backend"}


def test_start_reflect_skip_and_end_session() -> None:
    start_response = client.post("/api/session/start")
    assert start_response.status_code == 200
    first_round = start_response.json()
    assert "development_transcript" not in first_round

    reflect_response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"], "request_id": "R001:1"},
        files=[("audio_segments", ("segment-1.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert reflect_response.status_code == 200
    second_round = reflect_response.json()
    assert second_round["round_id"] == "R002"

    skip_response = client.post("/api/conversation/skip", json={"session_id": second_round["session_id"], "round_id": second_round["round_id"], "request_id": "R002:2"})
    assert skip_response.status_code == 200
    assert skip_response.json()["round_id"] == "R003"

    end_response = client.post("/api/session/end", json={"session_id": first_round["session_id"], "request_id": "end-1"})
    assert end_response.status_code == 204


def test_duplicate_and_expired_rounds_are_rejected() -> None:
    first_round = client.post("/api/session/start").json()
    payload = {"session_id": first_round["session_id"], "round_id": first_round["round_id"]}
    files = [("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))]
    assert client.post("/api/conversation/reflect", data=payload, files=files).status_code == 200
    assert client.post("/api/conversation/reflect", data=payload, files=files).status_code == 409

    session_service._sessions[first_round["session_id"]].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    expired_response = client.post("/api/conversation/skip", json={"session_id": first_round["session_id"], "round_id": "R002"})
    assert expired_response.status_code == 403


def test_invalid_audio_upload_is_rejected_without_advancing_round() -> None:
    first_round = client.post("/api/session/start").json()
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("not-audio.webm", b"not a media file", "audio/webm"))],
    )
    assert response.status_code in {415, 422}

    # The same round remains available because invalid uploads do not consume it.
    valid_response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert valid_response.status_code == 200


def test_successful_mocked_transcription_advances_round_without_exposing_transcript(monkeypatch) -> None:
    async def successful_transcription(_files):
        return TranscriptionResult(
            status="completed", language="en", audio_duration_seconds=1.0, processing_time_seconds=0.1,
            transcript="fictional private words", segments=(TranscriptSegment(1, 0.0, 1.0, "fictional private words"),),
        )

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: True)
    monkeypatch.setattr(conversation_route.transcription_client, "transcribe", successful_transcription)
    first_round = client.post("/api/session/start").json()
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert response.status_code == 200
    assert response.json()["round_id"] == "R002"
    assert "transcript" not in response.json()


def test_transcript_is_not_returned_even_when_development_debug_enabled(monkeypatch) -> None:
    async def successful_transcription(_files):
        return TranscriptionResult(
            status="completed", language="en", audio_duration_seconds=1.0, processing_time_seconds=0.1,
            transcript="fictional development-only words", segments=(TranscriptSegment(1, 0.0, 1.0, "fictional development-only words"),),
        )

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: True)
    monkeypatch.setenv("TOGETHER_ENV", "development")
    monkeypatch.setenv("ENABLE_TRANSCRIPTION_DEBUG", "true")
    monkeypatch.setattr(conversation_route.transcription_client, "transcribe", successful_transcription)
    first_round = client.post("/api/session/start").json()
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert response.status_code == 200
    assert "development_transcript" not in response.json()
    assert "development_debug" not in response.json()


def test_no_speech_keeps_round_retryable(monkeypatch) -> None:
    async def no_speech(_files):
        raise NoSpeechDetectedError("fictional test")

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: True)
    monkeypatch.setattr(conversation_route.transcription_client, "transcribe", no_speech)
    first_round = client.post("/api/session/start").json()
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert response.status_code == 422
    retry = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert retry.status_code == 422


def test_unavailable_transcription_service_keeps_round_retryable(monkeypatch) -> None:
    async def unavailable(_files):
        raise TranscriptionUnavailableError("fictional test")

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: True)
    monkeypatch.setattr(conversation_route.transcription_client, "transcribe", unavailable)
    first_round = client.post("/api/session/start").json()
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert response.status_code == 503

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: False)
    retry = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert retry.status_code == 200
    assert retry.json()["round_id"] == "R002"


def test_terminated_session_ignores_late_transcription_result(monkeypatch) -> None:
    first_round = client.post("/api/session/start").json()

    async def late_result(_files):
        session_service.end_session(first_round["session_id"])
        return TranscriptionResult(
            status="completed", language="en", audio_duration_seconds=1.0, processing_time_seconds=0.1,
            transcript="fictional private words", segments=(TranscriptSegment(1, 0.0, 1.0, "fictional private words"),),
        )

    monkeypatch.setattr(conversation_route, "transcription_enabled", lambda: True)
    monkeypatch.setattr(conversation_route.transcription_client, "transcribe", late_result)
    response = client.post(
        "/api/conversation/reflect",
        data={"session_id": first_round["session_id"], "round_id": first_round["round_id"]},
        files=[("audio_segments", ("segment.wav", valid_wav_bytes(), "audio/wav"))],
    )
    assert response.status_code == 410
