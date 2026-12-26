from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import uuid4
from collections import OrderedDict
import secrets

from fastapi import HTTPException, status

from models.conversation import ConversationResponse
from models.voice_enrollment import EnrollmentStatus, VoiceProfile

SESSION_TTL = timedelta(minutes=30)
MAX_RECOVERY_RECORDS = 64


@dataclass
class RecoveryRecord:
    operation: str
    round_id: str
    fingerprint: str
    state: str = 'processing'
    response: ConversationResponse | None = field(default=None, repr=False)

SCRIPTED_PROMPTS = [
    "What was different about Saturday for each of you?",
    "How did spending that afternoon together feel for each of you?",
    "What did you learn from hearing each other's experiences?",
    "How could you make family activities enjoyable for everyone?",
    "What would you like to try together next week?",
]


@dataclass
class ConversationSession:
    session_id: str
    prompt_index: int = 0
    round_number: int = 1
    submitted_rounds: set[str] = field(default_factory=set)
    processing_rounds: set[str] = field(default_factory=set)
    recovery: OrderedDict[str, RecoveryRecord] = field(default_factory=OrderedDict, repr=False)
    voice_profiles: dict[str, VoiceProfile] = field(default_factory=dict, repr=False)
    participant_aliases: dict[str, str] = field(default_factory=dict, repr=False)
    next_alias_number: int = 1
    public_test: bool = False
    voice_access_token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    expires_at: datetime = field(default_factory=lambda: datetime.now(UTC) + SESSION_TTL)


class InMemorySessionService:
    """Short-lived, process-local session state. Audio is never stored here."""

    def __init__(self) -> None:
        self._sessions: dict[str, ConversationSession] = {}
        self._expired_session_ids: set[str] = set()
        self._lock = Lock()

    def start_session(self, *, public_test: bool = False) -> ConversationResponse:
        with self._lock:
            self._remove_expired_sessions()
            session_id = f"S-{uuid4().hex[:12].upper()}"
            session = ConversationSession(session_id=session_id, public_test=public_test)
            self._sessions[session_id] = session
            return self._response_for(session)

    def submit_round(self, session_id: str, round_id: str) -> ConversationResponse:
        with self._lock:
            session = self._validate_current_round(session_id, round_id)
            if round_id in session.processing_rounds:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This discussion round is already being processed.")
            session.submitted_rounds.add(round_id)
            session.prompt_index = (session.prompt_index + 1) % len(SCRIPTED_PROMPTS)
            session.round_number += 1
            session.expires_at = datetime.now(UTC) + SESSION_TTL
            return self._response_for(session)

    def begin_request(self, session_id: str, round_id: str, request_id: str, operation: str, fingerprint: str) -> ConversationResponse | None:
        """Atomically reserve a logical action, or recover a still-current response."""
        with self._lock:
            session = self._get_active_session(session_id)
            record = session.recovery.get(request_id)
            if record:
                if (record.round_id, record.operation, record.fingerprint) != (round_id, operation, fingerprint):
                    raise HTTPException(409, 'Request conflicts with an earlier action.')
                if record.state == 'completed':
                    if record.response and record.response.round_id == self._round_id(session.round_number - 1):
                        return record.response.model_copy(deep=True)
                    raise HTTPException(409, 'The discussion has already moved on.')
                if record.state == 'processing':
                    raise HTTPException(409, 'This discussion round is already being processed.', headers={'Retry-After': '1'})
            self._validate_current_round(session_id, round_id)
            if round_id in session.processing_rounds:
                raise HTTPException(409, 'This discussion round is already being processed.', headers={'Retry-After': '1'})
            if record is None:
                while len(session.recovery) >= MAX_RECOVERY_RECORDS:
                    oldest = next((key for key, value in session.recovery.items() if value.state != 'processing'), None)
                    if oldest is None:
                        raise HTTPException(503, 'Conversation processing is busy.')
                    del session.recovery[oldest]
                record = RecoveryRecord(operation, round_id, fingerprint)
                session.recovery[request_id] = record
            else:
                record.state = 'processing'
            session.processing_rounds.add(round_id)
            return None

    def complete_request(self, session_id: str, round_id: str, request_id: str) -> ConversationResponse:
        with self._lock:
            session = self._validate_current_round(session_id, round_id)
            record = session.recovery.get(request_id)
            if not record or record.state != 'processing' or round_id not in session.processing_rounds:
                raise HTTPException(409, 'This discussion round is not reserved for processing.')
            session.processing_rounds.remove(round_id)
            session.submitted_rounds.add(round_id)
            session.prompt_index = (session.prompt_index + 1) % len(SCRIPTED_PROMPTS)
            session.round_number += 1
            session.expires_at = datetime.now(UTC) + SESSION_TTL
            response = self._response_for(session)
            record.state = 'completed'
            record.response = response.model_copy(deep=True)
            return response

    def fail_request(self, session_id: str, round_id: str, request_id: str) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session:
                record = session.recovery.get(request_id)
                if record and record.state == 'processing' and record.round_id == round_id:
                    record.state = 'failed'
                    session.processing_rounds.discard(round_id)

    def voice_token_for_new_session(self, session_id: str) -> str:
        with self._lock:
            return self._get_active_session(session_id).voice_access_token

    def participant_aliases(self, session_id: str) -> dict[str, str]:
        """Snapshot the live registration-order aliases without names or audio."""
        with self._lock:
            return dict(self._get_active_session(session_id).participant_aliases)

    def is_public_test(self, session_id: str) -> bool:
        with self._lock:
            return self._get_active_session(session_id).public_test

    def require_voice_owner(self, session_id: str, token: str | None) -> None:
        with self._lock:
            try:
                session = self._get_active_session(session_id)
            except HTTPException:
                session = None
            # One response for missing, expired, ended and mismatched sessions.
            expected = session.voice_access_token if session else 'unavailable-session-token'
            supplied = token if token and token.isascii() else ''
            valid = secrets.compare_digest(expected, supplied)
            if session is None or not valid:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Voice session access denied.')

    def claim_round(self, session_id: str, round_id: str) -> None:
        """Reserve one round so retries cannot start duplicate transcription work."""
        with self._lock:
            session = self._validate_current_round(session_id, round_id)
            if round_id in session.processing_rounds:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This discussion round is already being processed.")
            session.processing_rounds.add(round_id)

    def complete_claimed_round(self, session_id: str, round_id: str) -> ConversationResponse:
        """Advance only a still-active round that this request previously reserved."""
        with self._lock:
            session = self._validate_current_round(session_id, round_id)
            if round_id not in session.processing_rounds:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This discussion round is not reserved for processing.")
            session.processing_rounds.remove(round_id)
            session.submitted_rounds.add(round_id)
            session.prompt_index = (session.prompt_index + 1) % len(SCRIPTED_PROMPTS)
            session.round_number += 1
            session.expires_at = datetime.now(UTC) + SESSION_TTL
            return self._response_for(session)

    def release_round_claim(self, session_id: str, round_id: str) -> None:
        """Make an unsuccessful round retryable without advancing it."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session:
                session.processing_rounds.discard(round_id)

    def validate_current_round(self, session_id: str, round_id: str) -> None:
        """Reject invalid or duplicate rounds before temporary audio processing begins."""
        with self._lock:
            self._validate_current_round(session_id, round_id)

    def current_prompt(self, session_id: str, round_id: str) -> str:
        with self._lock:
            session = self._validate_current_round(session_id, round_id)
            return SCRIPTED_PROMPTS[session.prompt_index]

    def current_round(self, session_id: str, round_id: str) -> ConversationResponse:
        with self._lock:
            return self._response_for(self._validate_current_round(session_id, round_id))

    def end_session(self, session_id: str) -> None:
        with self._lock:
            session = self._get_active_session(session_id)
            self._clear_profiles(session)
            session.voice_access_token = ''
            del self._sessions[session_id]
            self._expired_session_ids.add(session_id)

    def clear_for_tests(self) -> None:
        with self._lock:
            for session in self._sessions.values():
                self._clear_profiles(session)
                session.voice_access_token = ''
            self._sessions.clear()
            self._expired_session_ids.clear()

    def _get_active_session(self, session_id: str) -> ConversationSession:
        self._remove_expired_sessions()
        session = self._sessions.get(session_id)
        if session:
            return session
        if session_id in self._expired_session_ids:
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="This session has expired or ended.")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")

    def _validate_current_round(self, session_id: str, round_id: str) -> ConversationSession:
        session = self._get_active_session(session_id)
        expected_round_id = self._round_id(session.round_number - 1)
        if round_id in session.submitted_rounds:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This discussion round was already submitted.")
        if round_id != expected_round_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This round does not match the current discussion.")
        return session

    def _remove_expired_sessions(self) -> None:
        now = datetime.now(UTC)
        expired_ids = [session_id for session_id, session in self._sessions.items() if session.expires_at <= now]
        for session_id in expired_ids:
            self._clear_profiles(self._sessions[session_id])
            self._sessions[session_id].voice_access_token = ''
            del self._sessions[session_id]
            self._expired_session_ids.add(session_id)

    def cleanup_expired_sessions(self) -> None:
        with self._lock:
            self._remove_expired_sessions()

    def shutdown(self) -> None:
        with self._lock:
            for session_id, session in self._sessions.items():
                self._clear_profiles(session)
                session.voice_access_token = ''
                self._expired_session_ids.add(session_id)
            self._sessions.clear()

    @staticmethod
    def _clear_profiles(session: ConversationSession) -> None:
        for profile in session.voice_profiles.values():
            profile.clear_embedding()
            profile.display_name = None
            profile.status = EnrollmentStatus.REVOKED
        session.voice_profiles.clear()
        session.participant_aliases.clear()
        session.recovery.clear()
        session.processing_rounds.clear()

    @staticmethod
    def _round_id(prompt_index: int) -> str:
        return f"R{prompt_index + 1:03d}"

    def _response_for(self, session: ConversationSession) -> ConversationResponse:
        context = (
            "Your family was more active on Saturday than on other days this week."
            if session.prompt_index == 0
            else "You mentioned spending time outdoors."
        )
        return ConversationResponse(
            session_id=session.session_id,
            round_id=self._round_id(session.round_number - 1),
            topic="Physical activity",
            context=context,
            prompt=SCRIPTED_PROMPTS[session.prompt_index],
        )


session_service = InMemorySessionService()
