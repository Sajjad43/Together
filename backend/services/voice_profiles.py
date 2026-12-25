"""Session-scoped in-memory profile management; never an HTTP response."""
from __future__ import annotations
import hashlib
import math
from itertools import islice
from array import array
from datetime import UTC, datetime
from numbers import Real
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from models.voice_enrollment import EnrollmentStatus, VoiceProfile
from services.session_service import InMemorySessionService, session_service

MODEL_PATH = Path(__file__).resolve().parents[1] / 'diarization/models/community-1/embedding/pytorch_model.bin'
EXPECTED_DIMENSIONS = 256
MODEL_PREFIX = 'community1-wespeaker-sha256:'
ALLOWED_QUALITY_KEYS = {'duration_seconds', 'rms', 'snr_db'}


class VoiceProfileService:
    def __init__(self, sessions: InMemorySessionService = session_service, *, expected_model_id: str | None = None):
        self._sessions = sessions
        self._expected_model_id = expected_model_id

    def _model_id(self) -> str:
        if self._expected_model_id is None:
            try:
                with MODEL_PATH.open('rb') as model:
                    self._expected_model_id = MODEL_PREFIX + hashlib.file_digest(model, 'sha256').hexdigest()
            except OSError as exc:
                raise ValueError('The configured local voice model is unavailable.') from exc
        return self._expected_model_id

    def _participant(self, session_id, participant_id):
        session = self._sessions._get_active_session(session_id)
        profile = session.voice_profiles.get(participant_id)
        if profile is None:
            raise HTTPException(status_code=404, detail='Participant not found in this session.')
        return profile

    def create_participant(self, session_id, display_name=None):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            while True:
                participant_id = 'P-' + uuid4().hex
                if participant_id not in session.voice_profiles:
                    break
            profile = VoiceProfile(session_id, participant_id)
            profile.display_name = display_name
            session.voice_profiles[participant_id] = profile
            session.participant_aliases[participant_id] = f'P{session.next_alias_number:02d}'
            session.next_alias_number += 1
            return profile.public_status()

    def rename_participant(self, session_id, participant_id, display_name):
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            if profile.status == EnrollmentStatus.ENROLLING:
                raise HTTPException(status_code=409, detail='Enrollment is in progress.')
            profile.display_name = display_name

    def begin_enrollment(self, session_id, participant_id, *, replace=False):
        """Reserve an operation before async extraction; return an opaque token."""
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            if profile.status == EnrollmentStatus.ENROLLING:
                raise HTTPException(status_code=409, detail='Enrollment is already in progress.')
            if profile.status == EnrollmentStatus.ENROLLED and not replace:
                raise HTTPException(status_code=409, detail='Participant is already enrolled.')
            if replace and profile.status != EnrollmentStatus.ENROLLED:
                raise HTTPException(status_code=409, detail='No enrollment is available to replace.')
            profile._operation_id = uuid4().hex
            profile.status = EnrollmentStatus.ENROLLING
            return profile._operation_id

    def _validate(self, embedding, model_id, model_revision, quality):
        expected = self._model_id()
        if not isinstance(model_id, str) or model_id != expected:
            raise ValueError('Embedding model is incompatible.')
        revision = expected.removeprefix(MODEL_PREFIX)
        if model_revision is not None and model_revision != revision:
            raise ValueError('Embedding model revision is incompatible.')
        try:
            values = list(islice(iter(embedding), EXPECTED_DIMENSIONS + 1))
        except TypeError as exc:
            raise ValueError('Embedding must be a numeric vector.') from exc
        if len(values) != EXPECTED_DIMENSIONS or any(not isinstance(v, Real) or isinstance(v, bool) or not math.isfinite(float(v)) for v in values):
            raise ValueError('Embedding must contain 256 finite numeric values.')
        norm = math.sqrt(math.fsum(float(v) ** 2 for v in values))
        if not math.isfinite(norm) or norm <= 1e-12 or abs(norm - 1.0) > 1e-3:
            raise ValueError('Embedding must be nonzero and L2-normalized.')
        if quality is not None and (not isinstance(quality, dict) or set(quality) - ALLOWED_QUALITY_KEYS or any(not isinstance(v, Real) or isinstance(v, bool) or not math.isfinite(float(v)) for v in quality.values())):
            raise ValueError('Enrollment quality information is invalid.')
        return array('f', values), revision, {k: float(v) for k, v in (quality or {}).items()}

    def enroll_participant(self, session_id, participant_id, embedding, *, model_id, operation_id, model_revision=None, quality=None, display_name=None):
        # Validate outside the session lock, then commit only if the same live
        # session and reservation still exist. Late worker results cannot revive it.
        try:
            vector, revision, safe_quality = self._validate(embedding, model_id, model_revision, quality)
        except (ValueError, OverflowError):
            # A failed replacement leaves the old profile intact; a failed first
            # enrollment becomes FAILED. A stale operation never changes state.
            try:
                self.fail_enrollment(session_id, participant_id, operation_id)
            except HTTPException:
                pass
            raise
        try:
            with self._sessions._lock:
                profile = self._participant(session_id, participant_id)
                if profile.status != EnrollmentStatus.ENROLLING or profile._operation_id != operation_id:
                    raise HTTPException(status_code=409, detail='Enrollment is no longer active.')
                profile.clear_embedding()
                profile._embedding = vector
                profile.model_id = model_id
                profile.model_revision = revision
                profile.dimensions = len(vector)
                profile.quality = safe_quality
                if display_name is not None:
                    profile.display_name = display_name
                profile.enrolled_at = datetime.now(UTC)
                profile.status = EnrollmentStatus.ENROLLED
                return profile.public_status()
        except BaseException:
            for index in range(len(vector)):
                vector[index] = 0.0
            raise

    def replace_enrollment(self, session_id, participant_id, new_embedding, *, model_id, operation_id, model_revision=None, quality=None):
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            if profile.status != EnrollmentStatus.ENROLLING or profile._operation_id != operation_id or profile._embedding is None:
                raise HTTPException(status_code=409, detail='No active replacement enrollment exists.')
        return self.enroll_participant(session_id, participant_id, new_embedding, model_id=model_id, operation_id=operation_id, model_revision=model_revision, quality=quality)

    def fail_enrollment(self, session_id, participant_id, operation_id):
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            if profile.status != EnrollmentStatus.ENROLLING or profile._operation_id != operation_id:
                raise HTTPException(status_code=409, detail='Enrollment is no longer active.')
            profile._operation_id = None
            profile.status = EnrollmentStatus.ENROLLED if profile._embedding is not None else EnrollmentStatus.FAILED
            return profile.public_status()

    def get_profile(self, session_id, participant_id):
        """Internal use only. Views may become invalidated/zeroed at any time."""
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            if profile.status != EnrollmentStatus.ENROLLED:
                raise HTTPException(status_code=409, detail='Participant is not enrolled.')
            return profile

    def get_enrolled_profiles(self, session_id):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            return tuple(p for p in session.voice_profiles.values() if p.status == EnrollmentStatus.ENROLLED)

    def matching_snapshot(self, session_id):
        """Internal short-lived IPC snapshot; never log or expose these vectors."""
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            return tuple({'participant_id': p.participant_id, 'display_name': p.display_name,
                          'model_id': p.model_id, 'enrolled_at': p.enrolled_at,
                          'vector': list(p.embedding_view())}
                         for p in session.voice_profiles.values() if p.status == EnrollmentStatus.ENROLLED)

    def snapshot_is_current(self, session_id, snapshot):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            current_ids = {p.participant_id for p in session.voice_profiles.values() if p.status == EnrollmentStatus.ENROLLED}
            if current_ids != {item['participant_id'] for item in snapshot}:
                return False
            for item in snapshot:
                profile = session.voice_profiles.get(item['participant_id'])
                if not profile or profile.status != EnrollmentStatus.ENROLLED or profile.enrolled_at != item['enrolled_at'] or profile.display_name != item['display_name']:
                    return False
            return True

    def get_enrollment_status(self, session_id):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            return tuple(p.public_status() for p in session.voice_profiles.values())

    def get_status_details(self, session_id):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            return tuple({'participant_id': p.participant_id, 'display_name': p.display_name,
                          'status': p.status, 'enrolled_at': p.enrolled_at}
                         for p in session.voice_profiles.values())

    def remove_participant(self, session_id, participant_id):
        with self._sessions._lock:
            session = self._sessions._get_active_session(session_id)
            profile = session.voice_profiles.pop(participant_id, None)
            if profile is None:
                raise HTTPException(status_code=404, detail='Participant not found in this session.')
            session.participant_aliases.pop(participant_id, None)
            profile.clear_embedding()
            profile.display_name = None
            profile.status = EnrollmentStatus.REVOKED

    def _clear_participant(self, session_id, participant_id, status):
        with self._sessions._lock:
            profile = self._participant(session_id, participant_id)
            profile.clear_embedding()
            if status == EnrollmentStatus.REVOKED:
                profile.display_name = None
            profile.status = status
            return profile.public_status()

    def decline_enrollment(self, session_id, participant_id):
        return self._clear_participant(session_id, participant_id, EnrollmentStatus.DECLINED)

    def revoke_enrollment(self, session_id, participant_id):
        return self._clear_participant(session_id, participant_id, EnrollmentStatus.REVOKED)

    def clear_session_profiles(self, session_id):
        with self._sessions._lock:
            self._sessions._clear_profiles(self._sessions._get_active_session(session_id))

    def cleanup_expired_profiles(self):
        self._sessions.cleanup_expired_sessions()


voice_profile_service = VoiceProfileService()
