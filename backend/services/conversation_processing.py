"""Ephemeral round-scoped transcription/diarization orchestration."""
import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from diarization.speaker_alignment import align_words
from models.speaker_mapping import SpeakerMapping
from models.annotated_transcript import AnnotatedTranscript
from services.diarization_config import DiarizationConfig
from services.transcription_client import TranscriptionResult
from services.speaker_matching import match_round
from services.voice_worker_client import voice_worker
from services.session_service import session_service
from fastapi import HTTPException
from services.transcript_alignment import align_transcript, llm_ready, scope_intervals

ROOT = Path(__file__).resolve().parents[1]
_worker_lock = asyncio.Lock()


class DiarizationFailure(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ConversationProcessingResult:
    session_id: str
    round_id: str
    question: str = field(repr=False)
    aggregate_transcript: str = field(repr=False)
    speaker_annotated_transcript: list = field(repr=False)
    turns: list = field(repr=False)
    detected_speakers: int
    speaker_intervals: list
    speaking_duration_per_speaker: dict
    word_count_per_speaker: dict
    unassigned_words: list = field(repr=False)
    ambiguous_words: list = field(repr=False)
    audio_duration_seconds: float
    transcription_seconds: float
    diarization_seconds: float
    alignment_seconds: float
    total_processing_seconds: float
    diarization_status: str
    fallback_status: str | None
    speaker_mapping: list[SpeakerMapping] = field(default_factory=list, repr=False)
    matching_status: str = 'disabled'
    annotated_transcript: AnnotatedTranscript | None = field(default=None, repr=False)
    llm_ready_transcript: str = field(default='', repr=False)


async def diarize(files, config: DiarizationConfig):
    if _worker_lock.locked():
        raise DiarizationFailure('busy')
    async with _worker_lock:
        interpreter = ROOT / '.venv-diarization' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        if not interpreter.is_file():
            raise DiarizationFailure('unavailable')
        options = {} if config.mode == 'auto' else ({'num_speakers': config.num_speakers} if config.mode == 'fixed' else {'min_speakers': config.min_speakers, 'max_speakers': config.max_speakers})
        env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0', 'PYTHONUTF8': '1'}
        try:
            process = await asyncio.create_subprocess_exec(str(interpreter), '-m', 'diarization.worker', cwd=str(ROOT), env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except (OSError, NotImplementedError) as exc:
            raise DiarizationFailure('unavailable') from exc
        try:
            payload = json.dumps({'paths': [str(file.path) for file in files], 'options': options}).encode()
            stdout, _ = await asyncio.wait_for(process.communicate(payload), timeout=config.timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            if process.returncode is None:
                process.kill()
            await process.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise DiarizationFailure('timeout') from exc
        if process.returncode != 0:
            try:
                status = json.loads(stdout).get('error')
            except (ValueError, TypeError):
                status = None
            raise DiarizationFailure('insufficient_memory' if status == 'insufficient_memory' else 'worker_failed')
        try:
            result = json.loads(stdout)
            if not result['intervals']:
                raise DiarizationFailure('no_speakers')
            return result
        except (ValueError, KeyError, TypeError) as exc:
            raise DiarizationFailure('invalid_result') from exc


async def process_round(session_id, round_id, question, transcription: TranscriptionResult, files, config, started_at):
    status, fallback_status, diarization_time, alignment_time = 'disabled', None, 0.0, 0.0
    intervals, scoped_intervals, aligned = [], [], None
    speaker_mapping, matching_status = [], 'disabled'
    if config.enabled:
        try:
            if len(transcription.audio_segment_durations) != len(files):
                raise DiarizationFailure('audio_durations_unavailable')
            # Serialize the CPU voice worker and diarization worker so their
            # large models are not resident in parallel on the tablet laptop.
            async with voice_worker.pause_for_diarization():
                diarization = await diarize(files, config)
            durations = diarization['durations']
            if len(durations) != len(files) or any(abs(a - b) > .02 for a, b in zip(durations, transcription.audio_segment_durations)):
                raise DiarizationFailure('timeline_mismatch')
            boundaries, offset = [], 0.0
            for duration in durations:
                offset += duration
                boundaries.append(offset)
            words = [asdict(word) for word in transcription.words]
            scoped_intervals = scope_intervals(diarization['intervals'], durations)
            intervals = [{**item, 'speaker': item['speaker_label']} for item in scoped_intervals]
            diarization_time = float(diarization['processing_seconds'])
            started = time.perf_counter()
            aligned = align_words(words, intervals, boundaries, transcription.transcript)
            alignment_time = time.perf_counter() - started
            status = 'completed'
            try:
                matching_status, speaker_mapping = await match_round(session_id, files, scoped_intervals)
            except Exception:
                # Matching must never suppress an otherwise usable transcript.
                matching_status, speaker_mapping = 'failed', []
        except DiarizationFailure as exc:
            if not config.fallback:
                raise
            status, fallback_status = 'failed', exc.code
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            if not config.fallback:
                raise DiarizationFailure('alignment_failed') from exc
            status, fallback_status = 'failed', 'alignment_failed'
    aligned = aligned or {}
    try:
        merge_gap = float(os.getenv('TRANSCRIPT_MERGE_GAP_SECONDS', '1.0'))
        boundary_guard = float(os.getenv('TRANSCRIPT_BOUNDARY_GUARD_SECONDS', '0'))
        annotated = align_transcript(session_id, round_id, transcription, scoped_intervals, speaker_mapping, merge_gap_seconds=merge_gap, boundary_guard_seconds=boundary_guard)
    except (ValueError, KeyError, TypeError, IndexError):
        # Preserve the original aggregate even if alignment inputs are invalid.
        from models.annotated_transcript import AnnotatedUtterance
        annotated = AnnotatedTranscript(session_id, round_id, transcription.transcript,
            (AnnotatedUtterance(None, None, None, None, text=transcription.transcript),) if transcription.transcript else ())
    try:
        aliases = session_service.participant_aliases(session_id)
    except HTTPException:
        # Never invent stable identities after a session has disappeared.
        aliases = {}
    pseudonymous = llm_ready(annotated, aliases)
    return ConversationProcessingResult(
        session_id, round_id, question, transcription.transcript,
        aligned.get('speaker_annotated_transcript', []), aligned.get('turns', []), aligned.get('detected_speakers', 0), intervals,
        aligned.get('speaking_duration_per_speaker', {}), aligned.get('word_count_per_speaker', {}),
        [w for w in aligned.get('words', []) if w['speaker'] == 'UNKNOWN'], [w for w in aligned.get('words', []) if w['ambiguous']],
        transcription.audio_duration_seconds, transcription.processing_time_seconds, diarization_time, alignment_time,
        time.perf_counter() - started_at, status, fallback_status, speaker_mapping, matching_status, annotated, pseudonymous)
