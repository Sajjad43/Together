"""Round-local, conservative alignment and privacy-aware formatting."""
from __future__ import annotations
import math
import json
from dataclasses import asdict, replace

from models.annotated_transcript import AnnotatedTranscript, AnnotatedUtterance, TranscriptSource


def scope_intervals(intervals, durations):
    """Clip global-time diarization intervals to independently recorded files."""
    bounds, total = [], 0.0
    for duration in durations:
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('Invalid recording duration.')
        bounds.append((total, total + duration))
        total += duration
    result = []
    for item in intervals:
        start, end = item['start'], item['end']
        if not all(math.isfinite(value) for value in (start, end)) or start < 0 or end <= start or end > total + .02:
            raise ValueError('Invalid diarization interval.')
        speaker = item.get('speaker')
        if not isinstance(speaker, str):
            raise ValueError('Invalid speaker label.')
        raw = item.get('speaker_label') or speaker.split('::', 1)[-1]
        if not isinstance(raw, str) or not raw:
            raise ValueError('Invalid speaker label.')
        index = item.get('source_segment_index')
        if index is not None and (not isinstance(index, int) or index < 1 or index > len(bounds)):
            raise ValueError('Invalid audio segment index.')
        if index is not None and (start < bounds[index-1][0] - .02 or end > bounds[index-1][1] + .02):
            raise ValueError('Diarization interval crosses a recording boundary.')
        for i, (begin, stop) in enumerate(bounds, 1):
            if index is not None and i != index:
                continue
            left, right = max(start, begin), min(end, stop)
            if left < right:
                result.append({'speaker': f'segment_{i:02d}::{raw}', 'speaker_label': raw,
                               'source_segment_index': i, 'start': left, 'end': right})
    return result


def _union_length(intervals):
    total, last = 0.0, None
    for start, end in sorted(intervals):
        if last is None or start > last:
            total += end - start
            last = end
        elif end > last:
            total += end - last
            last = end
    return total


def _attribution(start, end, source, intervals, boundary_guard_seconds=0.0):
    if start is None or end is None or not math.isfinite(start) or not math.isfinite(end) or end <= start:
        return None, (), False, 'UNKNOWN'
    ranges = {}
    for item in intervals:
        if item['source_segment_index'] != source:
            continue
        left, right = max(start, item['start']), min(end, item['end'])
        if left < right:
            ranges.setdefault(item['speaker'], []).append((left, right))
    scores = {speaker: _union_length(pieces) for speaker, pieces in ranges.items()}
    candidates = tuple(sorted(scores))
    overlap = any(max(a, c) < min(b, d) for i, name in enumerate(candidates) for other in candidates[i+1:]
                  for a, b in ranges[name] for c, d in ranges[other])
    if len(candidates) > 1:
        return None, candidates, overlap, 'AMBIGUOUS'
    if not candidates or scores[candidates[0]] < .5 * (end-start):
        return None, candidates, overlap, 'UNKNOWN'
    if boundary_guard_seconds > 0:
        # Guard only a word near a second *detected* speaker, never infer a
        # speaker change that diarization did not detect.
        primary = candidates[0]
        near = {item['speaker'] for item in intervals
                if item['source_segment_index'] == source and item['speaker'] != primary
                and item['start'] < end + boundary_guard_seconds
                and item['end'] > start - boundary_guard_seconds}
        if near:
            return None, tuple(sorted({primary, *near})), False, 'AMBIGUOUS'
    return candidates[0], candidates, overlap, 'RELIABLE'


def align_transcript(session_id, round_id, transcription, intervals, mappings, *, merge_gap_seconds=1.0, boundary_guard_seconds=0.0):
    if not math.isfinite(merge_gap_seconds) or merge_gap_seconds < 0:
        raise ValueError('Invalid merge gap.')
    if not math.isfinite(boundary_guard_seconds) or not 0 <= boundary_guard_seconds <= 1.0:
        raise ValueError('Invalid boundary guard.')
    if not intervals:
        # With no diarization, retain the aggregate as a single unknown item.
        return AnnotatedTranscript(session_id, round_id, transcription.transcript,
            (AnnotatedUtterance(None, None, None, None, text=transcription.transcript),) if transcription.transcript else ())
    mapping = {item['speaker_label']: item for item in mappings}
    words = {}
    for word in transcription.words:
        words.setdefault((word.source_segment_index, word.segment_index), []).append(word)
    missing = set(transcription.segments_without_words)
    source_counts = {}
    fragments = []
    bounds, elapsed = [], 0.0
    for duration in transcription.audio_segment_durations:
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('Invalid recording duration.')
        bounds.append((elapsed, elapsed + duration))
        elapsed += duration
    last_valid_start = -1.0
    transcript_segments = list(transcription.segments)
    # If segment text does not reconstruct the aggregate, keep the exact aggregate
    # as one unknown fragment rather than silently lose or duplicate any text.
    if ' '.join(segment.text for segment in transcript_segments) != transcription.transcript:
        return AnnotatedTranscript(session_id, round_id, transcription.transcript,
            (AnnotatedUtterance(None, None, None, None, text=transcription.transcript),) if transcription.transcript else ())
    if any(right.start_seconds < left.start_seconds for left, right in zip(transcript_segments, transcript_segments[1:])):
        return AnnotatedTranscript(session_id, round_id, transcription.transcript,
            (AnnotatedUtterance(None, None, None, None, text=transcription.transcript),) if transcription.transcript else ())
    for segment in transcript_segments:
        source = segment.source_segment_index
        index = source_counts.get(source, 0)
        source_counts[source] = index + 1
        source_ref = TranscriptSource(source, index)
        entries = words.get((source, index), [])
        joined = ''.join(word.text for word in entries)
        use_words = bool(entries) and (source, index) not in missing and joined.strip() == segment.text
        if use_words:
            pieces = [(word.text, word.start_seconds, word.end_seconds) for word in entries]
            pieces[0] = (pieces[0][0].lstrip(), pieces[0][1], pieces[0][2])
            pieces[-1] = (pieces[-1][0].rstrip(), pieces[-1][1], pieces[-1][2])
        else:
            pieces = [(segment.text, segment.start_seconds, segment.end_seconds)]
        if fragments and pieces:
            pieces[0] = (' ' + pieces[0][0], pieces[0][1], pieces[0][2])
        for text, start, end in pieces:
            valid = (isinstance(source, int) and 1 <= source <= len(bounds) and start is not None and end is not None
                     and math.isfinite(start) and math.isfinite(end) and bounds[source-1][0] - .02 <= start
                     and end <= bounds[source-1][1] + .02 and end > start and start >= last_valid_start)
            if valid:
                last_valid_start = start
            scoped, candidates, overlap, attribution = _attribution(start if valid else None, end if valid else None, source, intervals, boundary_guard_seconds)
            match = mapping.get(scoped, {}) if scoped else {}
            confirmed = match.get('match_status') == 'MATCHED' and bool(match.get('participant_id')) and attribution == 'RELIABLE' and not overlap
            status = match.get('match_status', 'UNKNOWN') if scoped else 'UNKNOWN'
            fragments.append(AnnotatedUtterance(segment_id=f'segment_{source:02d}',
                speaker_label=scoped.split('::', 1)[1] if scoped else None,
                participant_id=match.get('participant_id') if confirmed else None,
                display_name=match.get('display_name') if confirmed else None,
                match_status=status, start_time=start if valid else None, end_time=end if valid else None, text=text,
                overlapping_speech=overlap, attribution_status=attribution,
                candidate_speakers=tuple(name.split('::', 1)[1] for name in candidates),
                source_references=(source_ref,)))
    merged = []
    for fragment in fragments:
        prev = merged[-1] if merged else None
        if (prev and prev.attribution_status == fragment.attribution_status == 'RELIABLE'
            and not prev.overlapping_speech and not fragment.overlapping_speech
            and prev.segment_id == fragment.segment_id and prev.speaker_label == fragment.speaker_label
            and prev.participant_id == fragment.participant_id and prev.match_status == fragment.match_status
            and prev.end_time is not None and fragment.start_time is not None
            and 0 <= fragment.start_time - prev.end_time <= merge_gap_seconds):
            refs = prev.source_references + tuple(ref for ref in fragment.source_references if ref not in prev.source_references)
            merged[-1] = replace(prev, end_time=fragment.end_time, text=prev.text + fragment.text, source_references=refs)
        else:
            merged.append(fragment)
    return AnnotatedTranscript(session_id, round_id, transcription.transcript, tuple(merged))


def human_readable(transcript, *, authorized=False):
    if not authorized:
        raise PermissionError('Human-readable transcripts require authorized local use.')
    return '\n'.join(f"{utterance.display_name or utterance.speaker_label or 'Unknown speaker'}: {utterance.text.strip()}" for utterance in transcript.utterances)


def structured_json(transcript):
    """For authorized in-process use only; never publish this output."""
    return json.dumps(asdict(transcript), ensure_ascii=False, allow_nan=False)


def llm_ready(transcript, participant_aliases=None):
    """Use registration aliases; absent mappings fail closed to unknown."""
    participant_aliases = participant_aliases or {}
    unknowns, lines = {}, []
    for index, utterance in enumerate(transcript.utterances):
        if utterance.participant_id and utterance.match_status == 'MATCHED':
            alias = participant_aliases.get(utterance.participant_id)
        else:
            alias = None
        if alias is None:
            key = (utterance.segment_id, utterance.speaker_label) if utterance.speaker_label else ('ambiguous', index)
            alias = unknowns.setdefault(key, f'Unknown_{len(unknowns)+1:02d}')
        lines.append(f'{alias}: {utterance.text.strip()}')
    return '\n'.join(lines)
