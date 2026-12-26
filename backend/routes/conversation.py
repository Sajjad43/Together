import asyncio
import hashlib
import time
from uuid import uuid4
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, Response, UploadFile, status

from models.conversation import ConversationResponse, EndSessionRequest, SkipQuestionRequest
from services.audio_validation import audio_validator, MAX_SEGMENT_BYTES, MAX_TOTAL_BYTES
from services.conversation_processing import DiarizationFailure, process_round
from services.diarization_config import load_diarization_config
from services.session_service import session_service
from services.public_audio_testing import (diagnostics_enabled, enabled as public_testing_enabled, exclusive_mode,
                                           require_local, require_public_audio, require_test_key)
from services.transcription_client import (
    NoSpeechDetectedError,
    TranscriptionClientError,
    TranscriptionTimeoutError,
    TranscriptionUnavailableError,
    transcription_client,
    transcription_enabled,
)

router = APIRouter(prefix="/api", tags=["conversation"])
_active_requests = {}
_active_requests_lock = Lock()


async def _audio_fingerprint(uploads: list[UploadFile]) -> str:
    """Hash ordered payload bytes in bounded chunks, without retaining or logging audio."""
    combined = hashlib.sha256()
    total = 0
    for upload in uploads:
        size = 0
        digest = hashlib.sha256()
        try:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_SEGMENT_BYTES or total > MAX_TOTAL_BYTES:
                    raise HTTPException(413, 'The recording is too large.')
                digest.update(chunk)
        finally:
            await upload.seek(0)
        combined.update(size.to_bytes(8, 'big'))
        combined.update(digest.digest())
    return combined.hexdigest()


@router.post("/session/start", response_model=ConversationResponse, response_model_exclude_none=True)
async def start_session(request: Request, response: Response, x_public_audio_key: Annotated[str | None, Header()] = None) -> ConversationResponse:
    public_test = x_public_audio_key is not None
    if exclusive_mode() and not public_test:
        raise HTTPException(403, 'Public audio test session required.')
    if public_test:
        require_test_key(request, x_public_audio_key)
    session = session_service.start_session(public_test=public_test)
    response.headers['X-Voice-Session-Token'] = session_service.voice_token_for_new_session(session.session_id)
    response.headers['Cache-Control'] = 'no-store'
    return session


@router.post("/conversation/reflect", response_model=ConversationResponse, response_model_exclude_none=True)
async def reflect_on_conversation(
    request: Request,
    http_response: Response,
    session_id: Annotated[str, Form(min_length=1, max_length=100)],
    round_id: Annotated[str, Form(min_length=1, max_length=100)],
    request_id: Annotated[str | None, Form(max_length=150)] = None,
    audio_segments: Annotated[list[UploadFile] | None, File()] = None,
    audio_file: UploadFile | None = File(default=None),
    x_voice_session_token: Annotated[str | None, Header()] = None,
) -> ConversationResponse:
    """Validate, optionally transcribe locally, then advance one scripted discussion round."""
    session_service.require_voice_owner(session_id, x_voice_session_token)
    uploads = audio_segments or ([audio_file] if audio_file else [])
    if not uploads:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="At least one audio segment is required.")
    public_test = session_service.is_public_test(session_id)
    if exclusive_mode() and not public_test:
        raise HTTPException(403, 'Public audio test session required.')
    if public_test:
        if not public_testing_enabled(): raise HTTPException(404, 'Not found.')
        require_local(request)
        if len(uploads) != 1: raise HTTPException(422, 'Select one public test recording.')
        await require_public_audio(uploads[0], enrollment=False)
    logical_id = request_id or uuid4().hex
    claimed_round = False
    task = asyncio.current_task()
    cancelled_by_end = [False]
    started_at = time.perf_counter()
    try:
        fingerprint = await _audio_fingerprint(uploads)
        cached = session_service.begin_request(session_id, round_id, logical_id, 'reflect', fingerprint)
        if cached is not None:
            http_response.headers['Cache-Control'] = 'no-store'
            return cached
        claimed_round = True
        completed_prompt = session_service.current_round(session_id, round_id)
        question = completed_prompt.prompt
        with _active_requests_lock:
            _active_requests[session_id] = (asyncio.get_running_loop(), task, cancelled_by_end)
        # If termination raced with registration, fail before starting inference.
        session_service.validate_current_round(session_id, round_id)
        try:
            config = load_diarization_config()
        except ValueError as error:
            raise HTTPException(status_code=503, detail="Conversation processing is unavailable. Please try again.", headers={'X-Together-Retry-State': 'failed'}) from error
        try:
            transcription_active = transcription_enabled()
        except ValueError as error:
            raise HTTPException(status_code=503, detail="Conversation processing is unavailable. Please try again.", headers={'X-Together-Retry-State': 'failed'}) from error
        if config.enabled and not transcription_active:
            raise HTTPException(status_code=503, detail="Conversation processing is unavailable. Please try again.", headers={'X-Together-Retry-State': 'failed'})
        async with audio_validator.validated_files(session_id, uploads) as validated_files:
            if transcription_active:
                try:
                    # The round result is internal and never returned to the frontend.
                    transcription_result = await transcription_client.transcribe(validated_files)
                    session_service.validate_current_round(session_id, round_id)
                    # Kept only in this request, ready for a future in-process consumer.
                    round_result = await process_round(session_id, round_id, question, transcription_result, validated_files, config, started_at)
                except NoSpeechDetectedError as error:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="No speech was detected. Continue the discussion and try again when ready.") from error
                except TranscriptionTimeoutError as error:
                    raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="Local transcription timed out. Please try again.", headers={'X-Public-Test-Failure': 'transcription_timeout'} if public_test and diagnostics_enabled() else None) from error
                except TranscriptionUnavailableError as error:
                    headers = {'X-Together-Retry-State': 'failed'}
                    if public_test and diagnostics_enabled(): headers['X-Public-Test-Failure'] = 'transcription_unavailable'
                    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Local transcription is unavailable. Please try again.", headers=headers) from error
                except TranscriptionClientError as error:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The recording could not be transcribed. Please try again.") from error
                except DiarizationFailure as error:
                    safe_code = error.code if error.code in {'insufficient_memory', 'timeout', 'unavailable', 'busy', 'worker_failed', 'no_speakers', 'invalid_result', 'timeline_mismatch', 'audio_durations_unavailable', 'alignment_failed'} else 'processing_failed'
                    headers = {'X-Together-Retry-State': 'failed'}
                    if public_test and diagnostics_enabled(): headers['X-Public-Test-Failure'] = safe_code
                    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Conversation processing is unavailable. Please try again.", headers=headers) from error

            response = session_service.complete_request(session_id, round_id, logical_id)
            claimed_round = False
            if public_test and diagnostics_enabled() and transcription_active:
                aliases = session_service.participant_aliases(session_id)
                annotated = round_result.annotated_transcript
                response.public_test_debug = {
                    'round_id': round_id, 'audio_duration_seconds': round_result.audio_duration_seconds,
                    'processing_seconds': time.perf_counter() - started_at,
                    'detected_speakers': round_result.detected_speakers,
                    'diarization_status': round_result.diarization_status, 'matching_status': round_result.matching_status,
                    'aggregate_transcript': round_result.aggregate_transcript,
                    'llm_ready_transcript': round_result.llm_ready_transcript,
                    'matching': [{'speaker_label': m['speaker_label'], 'participant_alias': aliases.get(m.get('participant_id')),
                                  'status': m['match_status'], 'similarity': m.get('similarity_score'),
                                  'margin': m.get('confidence_margin'), 'clean_seconds': m.get('clean_speech_seconds')} for m in round_result.speaker_mapping],
                    'utterances': [{'start': u.start_time, 'end': u.end_time, 'participant_alias': aliases.get(u.participant_id),
                                    'speaker_label': u.speaker_label, 'attribution': u.attribution_status,
                                    'overlap': u.overlapping_speech, 'text': u.text} for u in annotated.utterances] if annotated else [],
                }
            http_response.headers['Cache-Control'] = 'no-store'
            return response
    except asyncio.CancelledError:
        if cancelled_by_end[0]:
            raise HTTPException(status_code=410, detail="This session has ended.")
        raise
    finally:
        with _active_requests_lock:
            active = _active_requests.get(session_id)
            if active and active[1] is task:
                _active_requests.pop(session_id, None)
        if claimed_round:
            session_service.fail_request(session_id, round_id, logical_id)
        for upload in uploads:
            await upload.close()


@router.post("/conversation/skip", response_model=ConversationResponse, response_model_exclude_none=True)
async def skip_question(request: SkipQuestionRequest, http_request: Request, x_voice_session_token: Annotated[str | None, Header()] = None) -> ConversationResponse:
    session_service.require_voice_owner(request.session_id, x_voice_session_token)
    if session_service.is_public_test(request.session_id):
        if not public_testing_enabled(): raise HTTPException(404, 'Not found.')
        require_local(http_request)
    logical_id = request.request_id or uuid4().hex
    cached = session_service.begin_request(request.session_id, request.round_id, logical_id, 'skip', '')
    if cached is not None:
        return cached
    try:
        return session_service.complete_request(request.session_id, request.round_id, logical_id)
    finally:
        session_service.fail_request(request.session_id, request.round_id, logical_id)


@router.post("/session/end", status_code=status.HTTP_204_NO_CONTENT)
async def end_session(request: EndSessionRequest, http_request: Request, x_voice_session_token: Annotated[str | None, Header()] = None) -> Response:
    session_service.require_voice_owner(request.session_id, x_voice_session_token)
    if session_service.is_public_test(request.session_id):
        require_local(http_request)
    session_service.end_session(request.session_id)
    from routes.voice import cancel_session_jobs
    cancel_session_jobs(request.session_id)
    with _active_requests_lock:
        active = _active_requests.get(request.session_id)
        if active:
            loop, task, cancelled = active
            cancelled[0] = True
            loop.call_soon_threadsafe(task.cancel)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
