"""Internal, non-serializable session voice profiles and public status only."""
from __future__ import annotations
from array import array
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Mapping


class EnrollmentStatus(str, Enum):
    NOT_ENROLLED = 'NOT_ENROLLED'
    ENROLLING = 'ENROLLING'
    ENROLLED = 'ENROLLED'
    DECLINED = 'DECLINED'
    FAILED = 'FAILED'
    REVOKED = 'REVOKED'


@dataclass(frozen=True)
class ParticipantEnrollmentStatus:
    """Safe metadata: no embedding, model fingerprint, or enrollment audio."""
    participant_id: str
    status: EnrollmentStatus
    enrolled_at: datetime | None


class VoiceProfile:
    """Internal only. Not a dataclass/Pydantic model; repr never shows vector."""
    __slots__ = ('session_id', 'participant_id', 'display_name', 'status', 'enrolled_at', 'model_id', 'model_revision', 'dimensions', 'quality', '_embedding', '_operation_id')

    def __init__(self, session_id: str, participant_id: str):
        self.session_id = session_id
        self.participant_id = participant_id
        self.display_name = None
        self.status = EnrollmentStatus.NOT_ENROLLED
        self.enrolled_at = None
        self.model_id = None
        self.model_revision = None
        self.dimensions = None
        self.quality: Mapping[str, float] = {}
        self._embedding: array | None = None
        self._operation_id: str | None = None

    def __repr__(self) -> str:
        return f'VoiceProfile(status={self.status.value}, embedding=<redacted>)'

    def public_status(self) -> ParticipantEnrollmentStatus:
        return ParticipantEnrollmentStatus(self.participant_id, self.status, self.enrolled_at)

    def clear_embedding(self) -> None:
        if self._embedding is not None:
            for index in range(len(self._embedding)):
                self._embedding[index] = 0.0
        self._embedding = None
        self.model_id = None
        self.model_revision = None
        self.dimensions = None
        self.quality = {}
        self.enrolled_at = None
        self._operation_id = None

    def embedding_view(self) -> memoryview:
        """Internal read-only view; callers must not retain beyond processing."""
        if self._embedding is None:
            raise ValueError('No enrolled voice profile is available.')
        return memoryview(self._embedding).toreadonly()
