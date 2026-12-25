"""Offline identification experiment. All audio and embeddings stay local.

Run from backend with .venv-diarization; see PHASE_7_5_ACCURACY_REPORT.md.
The manifest must provide manually annotated single-speaker speech intervals.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from pathlib import Path

from benchmarks.calibrate_voice_thresholds import calibrate
from benchmarks.voice_evaluation_metrics import conversation_durations, decide, identification_metrics, score_summary

SPLITS = {'enrollment', 'calibration', 'evaluation'}
AUDIO_SUFFIXES = {'.wav', '.m4a', '.webm', '.mp3', '.mp4', '.ogg'}
ID_PATTERN = re.compile(r'^P[0-9]+$')
DEFAULT_ROOT = Path(__file__).resolve().parent / 'test_audio'


def load_manifest(path, root):
    """Check paths, cross-split recording events and byte-identical recordings."""
    data = json.loads(path.read_text(encoding='utf-8'))
    rows = data['recordings']
    if not isinstance(rows, list) or not rows:
        raise ValueError('Manifest has no recordings.')
    root = root.resolve()
    ids, events, digests = set(), {}, {}
    for row in rows:
        if row.get('split') not in SPLITS or not ID_PATTERN.fullmatch(row.get('participant_id', '')):
            raise ValueError('Invalid split or pseudonymous participant ID.')
        record_id, event = row.get('recording_id'), row.get('recording_event')
        if not record_id or not event or record_id in ids:
            raise ValueError('Recording IDs must be unique and each recording event must be supplied.')
        ids.add(record_id)
        if event in events and events[event] != row['split']:
            raise ValueError('The same recording event occurs in multiple splits.')
        events[event] = row['split']
        file = (root / row['path']).resolve()
        if not file.is_relative_to(root) or file.suffix.lower() not in AUDIO_SUFFIXES or not file.is_file():
            raise ValueError('A recording path is missing, unsupported, or outside the test directory.')
        if file.stat().st_size == 0:
            raise ValueError('Empty recording.')
        with file.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').digest()
        if digest in digests:
            raise ValueError('Duplicate audio file content found; use independent recordings.')
        digests[digest] = row['split']
        intervals = row.get('speech_intervals')
        if not isinstance(intervals, list) or not intervals:
            raise ValueError('Each recording needs manually annotated non-overlapping speech intervals.')
        previous = 0.
        for interval in intervals:
            start, end = interval
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (start, end)) or start < previous or end <= start:
                raise ValueError('Invalid or overlapping annotated speech intervals.')
            previous = end
        row['_file'] = file
    if not SPLITS <= {row['split'] for row in rows}:
        raise ValueError('Enrollment, calibration and evaluation splits are all required.')
    return rows


def speech_waveform(row, duration=None):
    """Use actual annotated speech, never pad; return 16 kHz decoded samples."""
    import numpy as np
    from diarization.voice_embedding import SAMPLE_RATE, prepare_waveform
    waveform = prepare_waveform(row['_file'])
    chunks, remaining = [], duration
    for start, end in row['speech_intervals']:
        if end > len(waveform) / SAMPLE_RATE + 1e-8:
            raise ValueError('A speech interval extends beyond the decoded recording.')
        if remaining is not None and remaining <= 0:
            break
        length = end - start if remaining is None else min(end - start, remaining)
        chunk = waveform[round(start*SAMPLE_RATE):round((start+length)*SAMPLE_RATE)]
        chunks.append(chunk)
        if remaining is not None:
            remaining -= len(chunk)/SAMPLE_RATE
    if remaining is not None and remaining > 1 / SAMPLE_RATE:
        return None
    return np.concatenate(chunks) if chunks else None


def observed_grid(values):
    """Bounded candidate grid based exclusively on calibration observations."""
    vals = sorted(set(values))
    if not vals:
        raise ValueError('No calibration scores available.')
    indexes = sorted({round(i*(len(vals)-1)/8) for i in range(9)})
    return [vals[i] for i in indexes]


def build_trials(rows, profile_vectors, extractor, split, timings):
    from diarization.voice_embedding import VoiceEmbedding
    from diarization.voice_similarity import cosine_similarity
    trials = []
    for row in rows:
        if row['split'] != split:
            continue
        samples = speech_waveform(row)
        start = time.perf_counter()
        embedding = extractor.extract_recording(samples)
        timings['test_extraction'] += time.perf_counter() - start
        start = time.perf_counter()
        scores = {p: cosine_similarity(embedding, VoiceEmbedding(v, embedding.model_id, 0, 0)) for p, v in profile_vectors.items()}
        timings['similarity'] += time.perf_counter() - start
        trials.append({'split': split, 'expected': row['participant_id'], 'enrolled': row['participant_id'] in profile_vectors,
                       'scores': scores, 'speech_seconds': len(samples)/16000})
    return trials


def run_experiment(rows, args):
    import numpy as np
    import psutil
    import torch
    from diarization.voice_embedding import get_extractor, normalize_embedding, release_extractor
    torch.set_num_threads(4)
    started = time.perf_counter()
    extractor = get_extractor()
    enrolled = sorted({r['participant_id'] for r in rows if r['split'] == 'enrollment'})
    if args.single_candidate and len(enrolled) != 1:
        raise ValueError('--single-candidate requires exactly one enrolled participant.')
    if not args.single_candidate and len(enrolled) < 2:
        raise ValueError('Use --single-candidate to evaluate a one-enrollee session separately.')
    outputs = []
    for duration in args.enrollment_durations:
        timing = {'enrollment_extraction': 0., 'test_extraction': 0., 'similarity': 0., 'decisions': 0.}
        profiles = {}
        try:
            for person in enrolled:
                recordings = [r for r in rows if r['split'] == 'enrollment' and r['participant_id'] == person]
                if len(recordings) < args.enrollment_samples:
                    raise ValueError('Not enough enrollment recordings for every participant.')
                vectors = []
                for row in recordings[:args.enrollment_samples]:
                    samples = speech_waveform(row, duration)
                    if samples is None:
                        raise ValueError('Insufficient annotated speech for this duration.')
                    start = time.perf_counter()
                    vectors.append(extractor.extract_recording(samples).vector)
                    timing['enrollment_extraction'] += time.perf_counter()-start
                profiles[person] = normalize_embedding(np.mean(vectors, axis=0))
        except ValueError as exc:
            outputs.append({'enrollment_duration_seconds': duration, 'status': 'unavailable', 'reason': str(exc)})
            continue
        # The evaluation split is processed only after calibration has selected a policy.
        calibration = build_trials(rows, profiles, extractor, 'calibration', timing)
        score_candidates = args.similarities or observed_grid([s for t in calibration for s in t['scores'].values()])
        differences = [sorted(t['scores'].values(), reverse=True) for t in calibration]
        margin_candidates = args.margins or observed_grid([s[0]-s[1] for s in differences if len(s)>1] or [0.])
        durations = args.min_speech or observed_grid([t['speech_seconds'] for t in calibration])
        start = time.perf_counter()
        chosen = calibrate(calibration, score_candidates, margin_candidates, durations,
                           max_unknown_far=args.max_unknown_far, single_candidate=args.single_candidate)
        timing['decisions'] += time.perf_counter()-start
        if chosen is None:
            outputs.append({'enrollment_duration_seconds': duration, 'status': 'no_candidate_meets_constraint'})
            continue
        evaluation = build_trials(rows, profiles, extractor, 'evaluation', timing)
        start = time.perf_counter()
        predictions = [{**t, 'predicted': decide(t['scores'], t['speech_seconds'], similarity=chosen['similarity'],
                        margin=chosen['margin'], min_speech=chosen['min_speech'], single_candidate=args.single_candidate)} for t in evaluation]
        timing['decisions'] += time.perf_counter()-start
        def summary(trials):
            genuine = [score for t in trials if t['enrolled'] for p, score in t['scores'].items() if p == t['expected']]
            impostor = [score for t in trials if t['enrolled'] for p, score in t['scores'].items() if p != t['expected']]
            unknown = [score for t in trials if not t['enrolled'] for score in t['scores'].values()]
            margins = [s[0]-s[1] for t in trials if len(s := sorted(t['scores'].values(), reverse=True)) > 1]
            return {'genuine': score_summary(genuine), 'enrolled_impostor': score_summary(impostor),
                    'unenrolled_impostor': score_summary(unknown), 'top_two_margins': score_summary(margins, minimum=0, maximum=2)}
        outputs.append({'enrollment_duration_seconds': duration, 'enrollment_samples_per_person': args.enrollment_samples,
                        'status': 'complete', 'calibration_policy': chosen, 'calibration_scores': summary(calibration),
                        'evaluation_scores': summary(evaluation), 'evaluation': identification_metrics(predictions),
                        'timing_seconds': timing})
        profiles.clear()
    memory = psutil.Process().memory_info()
    peak = getattr(memory, 'peak_wset', None)
    result = {'enrolled_participants': len(enrolled), 'recordings_per_split': {s: sum(r['split'] == s for r in rows) for s in sorted(SPLITS)},
              'model_loading_seconds': extractor.model_loading_seconds, 'total_elapsed_seconds': time.perf_counter()-started,
              'peak_working_set_mib': peak/1024**2 if peak is not None else None, 'runs': outputs,
              'limitations': 'Confidence intervals assume independent trials; repeated people and sparse data violate this assumption. Verify speech annotations and recording independence manually.'}
    release_extractor()
    return result


def compare_conversations(reference, predictions):
    """Compare supplied outputs without treating anonymous labels as identities."""
    if not reference.get('recording_id') or not reference.get('intervals'):
        raise ValueError('A nonempty, recording-specific conversation reference is required.')
    expected = len({x['participant_id'] for x in reference['intervals'] if x['participant_id'] != 'UNKNOWN'})
    result = {}
    valid = {'anonymous_auto', 'anonymous_known', 'cluster', 'segment', 'hybrid'}
    for prediction in predictions:
        strategy = prediction.get('strategy')
        if prediction.get('recording_id') != reference['recording_id'] or strategy not in valid or strategy in result:
            raise ValueError('Conversation strategy or recording ID is invalid or duplicated.')
        intervals = prediction['intervals']
        if strategy.startswith('anonymous_'):
            # Anonymous labels carry no participant identity. Count only; no
            # identification accuracy or DER without a proper reference mapping.
            count = len({row['speaker'] for row in intervals if row['speaker'] != 'UNKNOWN'})
            result[strategy] = {'reference_speaker_count': expected, 'detected_speaker_count': count,
                                'speaker_count_matches': count == expected,
                                'diarization_error_rate': None, 'participant_identification': None}
        else:
            result[strategy] = {'participant_attribution': conversation_durations(reference['intervals'], intervals)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--enrollment-durations', type=float, nargs='+', default=[5, 10, 15, 20, 30])
    parser.add_argument('--enrollment-samples', type=int, default=1)
    parser.add_argument('--similarities', type=float, nargs='+')
    parser.add_argument('--margins', type=float, nargs='+')
    parser.add_argument('--min-speech', type=float, nargs='+')
    parser.add_argument('--max-unknown-far', type=float, required=True, help='Researcher-selected calibration constraint (0..1)')
    parser.add_argument('--single-candidate', action='store_true')
    parser.add_argument('--conversation-reference', type=Path, help='Optional reference interval JSON')
    parser.add_argument('--conversation-prediction', type=Path, nargs='+', help='Optional strategy prediction interval JSON files')
    args = parser.parse_args()
    if args.enrollment_samples < 1 or any(not math.isfinite(x) or x <= 0 for x in args.enrollment_durations):
        parser.error('Enrollment samples and durations must be positive.')
    if bool(args.conversation_reference) != bool(args.conversation_prediction):
        parser.error('Provide both conversation reference and prediction files.')
    try:
        rows = load_manifest(args.manifest, args.root)
        result = run_experiment(rows, args)
        if args.conversation_reference:
            refs = json.loads(args.conversation_reference.read_text(encoding='utf-8'))
            preds = [json.loads(path.read_text(encoding='utf-8')) for path in args.conversation_prediction]
            result['conversation_strategies'] = compare_conversations(refs, preds)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f'Benchmark unavailable: {exc}')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
