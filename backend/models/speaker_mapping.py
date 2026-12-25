"""Internal mapping for a single diarized discussion round."""
from typing import Literal, NotRequired, TypedDict

MatchStatus = Literal['MATCHED', 'UNKNOWN', 'UNCERTAIN', 'INSUFFICIENT_AUDIO', 'NO_ENROLLMENT']


class SpeakerMapping(TypedDict):
    speaker_label: str
    participant_id: str | None
    display_name: str | None
    match_status: MatchStatus
    similarity_score: float | None
    confidence_margin: float | None
    clean_speech_seconds: NotRequired[float | None]
