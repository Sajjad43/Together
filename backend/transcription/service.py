"""Loopback-only local Faster-Whisper service; not exposed to the frontend."""

from __future__ import annotations

import asyncio
import hmac
import math
import os
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, status
from starlette.concurrency import run_in_threadpool

from transcription.config import ModelConfiguration, load_model_configuration
from transcription.model_loader import ModelLoadError, clear_loaded_model, load_model
from transcription.schemas import HealthResponse, TranscriptSegmentResponse, TranscriptWordResponse, TranscriptionResponse
from transcription.transcriber import SUPPORTED_EXTENSIONS, TranscriptionError, transcribe_audio
from services.privacy_headers import NoStoreMiddleware

MAX_SEGMENT_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 60 * 1024 * 1024
COPY_CHUNK_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 120.0


def _timeout_seconds() -> float:
    try:
        timeout = float(os.getenv("TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)))
    except ValueError as error:
        raise RuntimeError("TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS must be a number.") from error
    if not math.isfinite(timeout) or timeout <= 0:
        raise RuntimeError("TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS must be positive.")
    return timeout


def _configure_offline_runtime() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


@asynccontextmanager
async def lifespan(app: FastAPI):
    _configure_offline_runtime()
    configuration = load_model_configuration()
    app.state.configuration = configuration
    app.state.model_ready = False
    app.state.model_error = None
    app.state.inference_lock = asyncio.Lock()
    try:
        await run_in_threadpool(partial(load_model, configuration, local_files_only=True))
        app.state.model_ready = True
    except (ModelLoadError, RuntimeError) as error:
        app.state.model_error = str(error)
    try:
        yield
    finally:
        clear_loaded_model()


def _require_internal_secret(request: Request) -> None:
    configured_secret = os.getenv("TOGETHER_STT_SHARED_SECRET")
    if not configured_secret:
        return
    received_secret = request.headers.get("X-Together-Internal-Secret", "")
    if not hmac.compare_digest(received_secret, configured_secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Internal service authentication failed.")


async def _copy_uploads(uploads: list[UploadFile], directory: Path) -> list[Path]:
    if not uploads:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="At least one audio segment is required.")
    total_size = 0
    paths: list[Path] = []
    try:
        for index, upload in enumerate(uploads, start=1):
            extension = Path(upload.filename or "").suffix.lower()
            if extension not in SUPPORTED_EXTENSIONS:
                raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Unsupported audio format.")
            path = directory / f"segment-{index}{extension}"
            segment_size = 0
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as destination:
                while chunk := await upload.read(COPY_CHUNK_BYTES):
                    segment_size += len(chunk)
                    total_size += len(chunk)
                    if segment_size > MAX_SEGMENT_BYTES or total_size > MAX_TOTAL_BYTES:
                        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Audio upload exceeds the allowed size.")
                    destination.write(chunk)
            if segment_size == 0:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Audio segments cannot be empty.")
            paths.append(path)
        return paths
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        raise
    finally:
        for upload in uploads:
            await upload.close()


def _transcribe_paths(paths: list[Path], configuration: ModelConfiguration) -> TranscriptionResponse:
    started_at = time.perf_counter()
    offset_seconds = 0.0
    transcript_parts: list[str] = []
    combined_segments: list[TranscriptSegmentResponse] = []
    combined_words: list[TranscriptWordResponse] = []
    segments_without_words: list[tuple[int, int]] = []
    audio_segment_durations: list[float] = []
    language = configuration.language
    had_speech = False

    for source_index, path in enumerate(paths, start=1):
        result = transcribe_audio(path, configuration=configuration)
        audio_segment_durations.append(result.duration_seconds)
        language = result.language or language
        for segment in result.segments:
            combined_segments.append(
                TranscriptSegmentResponse(
                    source_segment_index=source_index,
                    start_seconds=round(offset_seconds + segment.start_seconds, 3),
                    end_seconds=round(offset_seconds + segment.end_seconds, 3),
                    text=segment.text,
                )
            )
        for word in result.words:
            combined_words.append(TranscriptWordResponse(
                source_segment_index=source_index, segment_index=word.segment_index, text=word.text,
                start_seconds=offset_seconds + word.start_seconds if word.start_seconds is not None else None,
                end_seconds=offset_seconds + word.end_seconds if word.end_seconds is not None else None,
                probability=word.probability,
            ))
        segments_without_words.extend((source_index, index) for index in result.segments_without_words)
        if result.transcript:
            had_speech = True
            transcript_parts.append(result.transcript)
        offset_seconds += result.duration_seconds

    return TranscriptionResponse(
        status="completed" if had_speech else "no_speech",
        language=language,
        audio_duration_seconds=round(offset_seconds, 3),
        processing_time_seconds=round(time.perf_counter() - started_at, 3),
        transcript=" ".join(transcript_parts),
        segments=combined_segments,
        words=combined_words,
        segments_without_words=segments_without_words,
        audio_segment_durations=audio_segment_durations,
        model_name=configuration.model_name,
    )


async def _cleanup_after_inference(task: asyncio.Task, directory: Path, lock: asyncio.Lock) -> None:
    try:
        await task
    except Exception:
        pass
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        if lock.locked():
            lock.release()


def create_app() -> FastAPI:
    app = FastAPI(title="Together Local Transcription Service", version="0.1.0", lifespan=lifespan)
    app.add_middleware(NoStoreMiddleware, paths=('/transcribe',))

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        configuration: ModelConfiguration = request.app.state.configuration
        return HealthResponse(
            status="healthy" if request.app.state.model_ready else "unavailable",
            model_name=configuration.model_name,
            model_ready=request.app.state.model_ready,
            device=configuration.device,
            compute_type=configuration.compute_type,
        )

    @app.post("/transcribe", response_model=TranscriptionResponse)
    async def transcribe(request: Request, audio_segments: Annotated[list[UploadFile], File(...)]) -> TranscriptionResponse:
        _require_internal_secret(request)
        if not request.app.state.model_ready:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Transcription model is unavailable.")

        lock: asyncio.Lock = request.app.state.inference_lock
        if lock.locked():
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Transcription service is busy. Please retry shortly.")
        await lock.acquire()

        directory: Path | None = None
        cleanup_in_request = True
        release_lock_in_request = True
        task: asyncio.Task | None = None
        try:
            directory = Path(tempfile.mkdtemp(prefix="together-stt-"))
            paths = await _copy_uploads(audio_segments, directory)
            task = asyncio.create_task(run_in_threadpool(_transcribe_paths, paths, request.app.state.configuration))
            try:
                return await asyncio.wait_for(asyncio.shield(task), timeout=_timeout_seconds())
            except TimeoutError:
                cleanup_in_request = False
                release_lock_in_request = False
                asyncio.create_task(_cleanup_after_inference(task, directory, lock))
                raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="Transcription exceeded the processing time limit.")
            except asyncio.CancelledError:
                cleanup_in_request = False
                release_lock_in_request = False
                asyncio.create_task(_cleanup_after_inference(task, directory, lock))
                raise
        except TranscriptionError as error:
            if error.code == "model_initialization_failed":
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Transcription model failed during processing.") from error
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The audio could not be transcribed.") from error
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Transcription is unavailable.") from None
        finally:
            if cleanup_in_request and directory is not None:
                shutil.rmtree(directory, ignore_errors=True)
            if release_lock_in_request and lock.locked():
                lock.release()

    return app


app = create_app()
