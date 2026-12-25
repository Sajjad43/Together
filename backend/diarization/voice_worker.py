"""Private stdin/stdout worker. Never log audio, profiles or embeddings."""
from __future__ import annotations
import json
from contextlib import redirect_stdout
import math
import os
import sys

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'


class WorkerIssue(Exception):
    def __init__(self, code):
        self.code = code


def subtract_overlap_ranges(intervals, total_samples, *, sample_rate=16000, min_fragment_seconds=0.1):
    """Return disjoint sample ranges per speaker, excluding other speakers.

    Work in sample indices to avoid duplicate boundary samples and round
    exclusions outward so mixed audio is never retained by rounding.
    """
    by_speaker = {}
    for item in intervals:
        start, end, speaker = item['start'], item['end'], item['speaker']
        if not isinstance(speaker, str) or not speaker or not all(math.isfinite(v) for v in (start, end)) or start < 0 or end <= start or end > total_samples / sample_rate + .02:
            raise ValueError('Invalid diarization interval')
        a = min(total_samples, max(0, math.floor(start * sample_rate)))
        b = min(total_samples, max(0, math.ceil(end * sample_rate)))
        by_speaker.setdefault(speaker, []).append((a, b))

    def merge(ranges):
        result = []
        for a, b in sorted(ranges):
            if a >= b: continue
            if result and a <= result[-1][1]: result[-1] = (result[-1][0], max(result[-1][1], b))
            else: result.append((a, b))
        return result

    merged = {speaker: merge(ranges) for speaker, ranges in by_speaker.items()}
    minimum = math.ceil(min_fragment_seconds * sample_rate)
    clean = {}
    for speaker, own in merged.items():
        exclusions = merge([r for other, ranges in merged.items() if other != speaker for r in ranges])
        pieces = []
        for start, end in own:
            cursor = start
            for a, b in exclusions:
                if b <= cursor: continue
                if a >= end: break
                if a > cursor and a - cursor >= minimum: pieces.append((cursor, min(a, end)))
                cursor = max(cursor, b)
                if cursor >= end: break
            if end - cursor >= minimum: pieces.append((cursor, end))
        clean[speaker] = pieces
    return clean


def dispatch(request):
    if request.get('operation') not in ('enroll', 'match'):
        raise ValueError('Unknown operation')
    import numpy as np
    import torch
    from diarization.voice_embedding import EmbeddingError, get_extractor, prepare_waveform
    from diarization.voice_matching import Embedding, MatchingPolicy, match_speakers
    torch.set_num_threads(4)
    try:
        extractor = get_extractor()
    except EmbeddingError as exc:
        raise WorkerIssue('model_unavailable') from exc
    if request['operation'] == 'enroll':
        try:
            result = extractor.extract_recording(request['path'])
        except EmbeddingError as exc:
            if str(exc) in ('Audio is too short for this experimental extractor.', 'Audio is silent or too quiet for this experimental extractor.'):
                raise WorkerIssue('insufficient_audio') from exc
            raise WorkerIssue('voice_processing_failed') from exc
        return {'model_id': result.model_id, 'vector': result.vector.tolist(), 'duration_seconds': result.duration_seconds}
    parts = [prepare_waveform(path) for path in request['paths']]
    samples = np.concatenate(parts)
    total_seconds = len(samples) / 16000
    intervals = request['intervals']
    clean = {}
    strategy = request.get('clean_speech_mode', 'discard')
    if strategy not in ('discard', 'subtract'):
        raise ValueError('Invalid clean speech mode')
    for item in intervals:
        start, end, speaker = item['start'], item['end'], item['speaker']
        if not isinstance(speaker, str) or not speaker or not all(math.isfinite(v) for v in (start, end)) or start < 0 or end <= start or end > total_seconds + .02:
            raise ValueError('Invalid diarization interval')
        clean.setdefault(speaker, [])
        if strategy == 'subtract':
            continue
        if any(other['speaker'] != speaker and max(start, other['start']) < min(end, other['end']) for other in intervals):
            continue
        chunk = samples[round(start * 16000):min(len(samples), round(end * 16000))]
        if len(chunk):
            clean[speaker].append(chunk)
    if strategy == 'subtract':
        ranges = subtract_overlap_ranges(intervals, len(samples))
        clean = {speaker: [samples[a:b] for a, b in pieces] for speaker, pieces in ranges.items()}
    profiles = {p['participant_id']: Embedding(np.asarray(p['vector']), p['model_id'], 'mono16k-wespeaker-v1', 'request', 0)
                for p in request['profiles']}
    candidates, statuses = {}, {}
    for speaker, pieces in clean.items():
        duration = sum(len(piece) for piece in pieces) / 16000
        if duration < 1.0:
            statuses[speaker] = 'INSUFFICIENT_AUDIO'
            continue
        try:
            voice = extractor.extract_recording(np.concatenate(pieces))
        except EmbeddingError as exc:
            if str(exc) in ('Audio is too short for this experimental extractor.', 'Audio is silent or too quiet for this experimental extractor.'):
                statuses[speaker] = 'INSUFFICIENT_AUDIO'
                continue
            raise WorkerIssue('voice_processing_failed') from exc
        candidates[speaker] = Embedding(voice.vector, voice.model_id, 'mono16k-wespeaker-v1', 'request', duration)
    policy = MatchingPolicy(**request['policy'])
    ranks = match_speakers('request', candidates, profiles, policy)['matches']
    mixed = set()
    if policy.enabled:
        # If separately usable pieces in one cluster confidently identify
        # different participants, do not assign the whole cluster.
        for speaker, pieces in clean.items():
            usable = [piece for piece in pieces if len(piece) / 16000 >= max(1.0, policy.min_speech_seconds or 0)]
            # One usable piece cannot conflict with another identity.
            if len(usable) < 2:
                continue
            individual = {}
            for index, piece in enumerate(usable):
                try:
                    voice = extractor.extract_recording(piece)
                except EmbeddingError as exc:
                    if str(exc) in ('Audio is too short for this experimental extractor.', 'Audio is silent or too quiet for this experimental extractor.'):
                        continue
                    raise WorkerIssue('voice_processing_failed') from exc
                individual[str(index)] = Embedding(voice.vector, voice.model_id, 'mono16k-wespeaker-v1', 'request', len(piece)/16000)
            piece_matches = match_speakers('request', individual, profiles, policy)['matches']
            accepted = {item.participant_id for item in piece_matches.values() if item.reason == 'accepted' and item.margin is not None and item.margin > 1e-12}
            if len(accepted) > 1:
                mixed.add(speaker)
    result = []
    for speaker in clean:
        match = ranks.get(speaker)
        clean_seconds = sum(len(piece) for piece in clean[speaker]) / 16000
        if match is None:
            result.append({'speaker_label': speaker, 'participant_id': None, 'match_status': statuses[speaker], 'similarity_score': None, 'confidence_margin': None, 'clean_speech_seconds': clean_seconds})
            continue
        tied = match.margin is not None and match.margin <= 1e-12
        status = 'UNCERTAIN' if tied or speaker in mixed else 'MATCHED' if match.reason == 'accepted' else 'UNCERTAIN' if match.reason == 'ambiguous_margin' else 'INSUFFICIENT_AUDIO' if match.reason in ('no_usable_speech', 'insufficient_speech') else 'UNKNOWN'
        result.append({'speaker_label': speaker, 'participant_id': match.participant_id if status == 'MATCHED' else None,
                       'match_status': status, 'similarity_score': match.best_score, 'confidence_margin': match.margin, 'clean_speech_seconds': clean_seconds})
    return {'mapping': result}


def main():
    for line in sys.stdin:
        try:
            request = json.loads(line)
            with redirect_stdout(sys.stderr):
                result = dispatch(request)
            print(json.dumps({'ok': True, 'result': result}, allow_nan=False), flush=True)
        except WorkerIssue as exc:
            print(json.dumps({'ok': False, 'error': exc.code}), flush=True)
        except Exception:
            # No tracebacks or raw values cross the process boundary on failure.
            print(json.dumps({'ok': False, 'error': 'voice_processing_failed'}), flush=True)
        finally:
            request = result = line = None


if __name__ == '__main__':
    main()
