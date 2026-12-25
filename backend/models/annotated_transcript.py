"""Internal, round-local transcript schemas; never use in a public response."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TranscriptSource:
    audio_segment_index: int | None
    transcription_segment_index: int | None


@dataclass(frozen=True)
class AnnotatedUtterance:
    segment_id: str | None
    speaker_label: str | None
    participant_id: str | None
    display_name: str | None = field(repr=False)
    match_status: str = 'UNKNOWN'
    start_time: float | None = None
    end_time: float | None = None
    text: str = field(default='', repr=False)
    overlapping_speech: bool = False
    attribution_status: str = 'UNKNOWN'
    candidate_speakers: tuple[str, ...] = ()
    source_references: tuple[TranscriptSource, ...] = ()


@dataclass(frozen=True)
class AnnotatedTranscript:
    session_id: str = field(repr=False)
    round_id: str = field(repr=False)
    aggregate_transcript: str = field(repr=False)
    utterances: tuple[AnnotatedUtterance, ...] = field(repr=False)
