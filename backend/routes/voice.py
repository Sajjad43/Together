"""Authenticated session-local enrollment; no biometric values in responses."""
import asyncio
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, Response, UploadFile
from models.voice_api import ParticipantNameRequest, VoiceParticipantStatus, VoiceStatusResponse
from models.voice_enrollment import EnrollmentStatus
from services.audio_validation import audio_validator
from services.session_service import session_service
from services.voice_profiles import voice_profile_service
from services.voice_worker_client import VoiceWorkerError, voice_worker
from services.public_audio_testing import enabled as public_testing_enabled, require_local, require_public_audio

router = APIRouter(prefix='/api/voice', tags=['voice enrollment'])
_jobs, _jobs_lock = {}, Lock()


def cancel_session_jobs(session_id):
    with _jobs_lock:
        jobs = list(_jobs.get(session_id, set()))
    for loop, task in jobs:
        loop.call_soon_threadsafe(task.cancel)


def owner(session_id, token):
    session_service.require_voice_owner(session_id, token)


def checked_name(value):
    name = value.strip()
    if not name or any(ord(character) < 32 for character in name):
        raise HTTPException(status_code=422, detail='A valid display name is required.')
    return name


@router.post('/participant', response_model=VoiceParticipantStatus)
async def create_participant(body: ParticipantNameRequest, x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                             x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    participant = voice_profile_service.create_participant(x_session_id, checked_name(body.display_name))
    return next(item for item in voice_profile_service.get_status_details(x_session_id) if item['participant_id'] == participant.participant_id)


@router.patch('/participant/{participant_id}', response_model=VoiceParticipantStatus)
async def rename_participant(participant_id: str, body: ParticipantNameRequest, x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                             x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    voice_profile_service.rename_participant(x_session_id, participant_id, checked_name(body.display_name))
    return next(item for item in voice_profile_service.get_status_details(x_session_id) if item['participant_id'] == participant_id)


@router.post('/participant/{participant_id}/decline', response_model=VoiceParticipantStatus)
async def decline_participant(participant_id: str, x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                              x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    voice_profile_service.decline_enrollment(x_session_id, participant_id)
    return next(item for item in voice_profile_service.get_status_details(x_session_id) if item['participant_id'] == participant_id)


@router.post('/enroll', response_model=VoiceParticipantStatus)
async def enroll_voice(
    request: Request,
    session_id: Annotated[str, Form(min_length=1, max_length=100)],
    display_name: Annotated[str, Form(min_length=1, max_length=80)],
    audio_file: Annotated[UploadFile, File()],
    x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None,
    participant_id: Annotated[str | None, Form(max_length=100)] = None,
):
    owner(session_id, x_voice_session_token)
    if session_service.is_public_test(session_id):
        if not public_testing_enabled():
            raise HTTPException(404, 'Not found.')
        require_local(request)
        await require_public_audio(audio_file, enrollment=True)
    name = checked_name(display_name)
    task = asyncio.current_task()
    job = (asyncio.get_running_loop(), task)
    with _jobs_lock:
        _jobs.setdefault(session_id, set()).add(job)
    created, operation, vector = False, None, None
    try:
        async with audio_validator.validated_files(session_id, [audio_file]) as files:
            owner(session_id, x_voice_session_token)
            if participant_id is None:
                participant_id = voice_profile_service.create_participant(session_id).participant_id
                created = True
                replace = False
            else:
                statuses = {item['participant_id']: item['status'] for item in voice_profile_service.get_status_details(session_id)}
                if participant_id not in statuses:
                    raise HTTPException(status_code=404, detail='Participant not found in this session.')
                replace = statuses[participant_id] == EnrollmentStatus.ENROLLED
            operation = voice_profile_service.begin_enrollment(session_id, participant_id, replace=replace)
            result = await voice_worker.request({'operation': 'enroll', 'path': str(files[0].path)})
            vector = result.pop('vector')
            if not isinstance(vector, list):
                vector = None
                raise ValueError('Invalid voice result.')
            owner(session_id, x_voice_session_token)
            voice_profile_service.enroll_participant(session_id, participant_id, vector, model_id=result['model_id'],
                                                    operation_id=operation, display_name=name,
                                                    quality={'duration_seconds': result['duration_seconds']})
            operation = None
            return next(item for item in voice_profile_service.get_status_details(session_id) if item['participant_id'] == participant_id)
    except VoiceWorkerError as exc:
        if exc.code == 'insufficient_audio':
            raise HTTPException(status_code=422, detail='The recording is too short or quiet. Please try again.') from exc
        raise HTTPException(status_code=503, detail='Voice enrollment could not be completed. Please try again.') from exc
    except (ValueError, KeyError, TypeError, StopIteration) as exc:
        raise HTTPException(status_code=422, detail='The recording could not be used for voice enrollment.') from exc
    finally:
        if vector is not None:
            for index in range(len(vector)):
                vector[index] = 0.0
        if operation is not None:
            try:
                if created:
                    voice_profile_service.remove_participant(session_id, participant_id)
                else:
                    voice_profile_service.fail_enrollment(session_id, participant_id, operation)
            except HTTPException:
                pass
        with _jobs_lock:
            jobs = _jobs.get(session_id)
            if jobs:
                jobs.discard(job)
                if not jobs:
                    _jobs.pop(session_id, None)
        await audio_file.close()


@router.get('/status', response_model=VoiceStatusResponse)
async def voice_status(x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                       x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    return {'participants': voice_profile_service.get_status_details(x_session_id)}


@router.delete('/participant/{participant_id}', status_code=204)
async def remove_participant(participant_id: str, x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                             x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    voice_profile_service.remove_participant(x_session_id, participant_id)
    return Response(status_code=204)


@router.delete('/session', status_code=204)
async def clear_session(x_session_id: Annotated[str, Header(min_length=1, max_length=100)],
                        x_voice_session_token: Annotated[str | None, Header(max_length=256)] = None):
    owner(x_session_id, x_voice_session_token)
    voice_profile_service.clear_session_profiles(x_session_id)
    cancel_session_jobs(x_session_id)
    return Response(status_code=204)
