from datetime import datetime
from pydantic import BaseModel, Field
from models.voice_enrollment import EnrollmentStatus


class VoiceParticipantStatus(BaseModel):
    participant_id: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=80)
    status: EnrollmentStatus
    enrolled_at: datetime | None = None


class VoiceStatusResponse(BaseModel):
    participants: list[VoiceParticipantStatus]


class ParticipantNameRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
