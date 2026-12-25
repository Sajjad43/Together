"""CPU-only, local experimental evaluation against source-clip activity.

Clip activity is not a speech reference. Never interpret proxy metrics as DER.
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
DATA = Path(__file__).resolve().parent / 'data'
sys.path.insert(0, str(BACKEND))


def proxy_durations(reference, predictions):
    """Known source-clip activity proxy; excludes overlapping reference clips."""
    refs = reference['clip_activity']
    bounds = sorted({t for item in refs + predictions for t in (item['start'], item['end'])})
    counts = {'known_correct': 0., 'known_incorrect': 0., 'known_unknown': 0., 'unknown_rejected': 0., 'unknown_accepted': 0., 'reference_overlap_excluded': 0.}
    for start, end in zip(bounds, bounds[1:]):
        mid, length = (start+end)/2, end-start
        truth = next((r for r in refs if r['start'] <= mid < r['end']), None)
        if truth is None:
            continue
        if truth['overlap']:
            counts['reference_overlap_excluded'] += length
            continue
        expected = truth['speaker_ids'][0]
        active = {p['participant_id'] for p in predictions if p['start'] <= mid < p['end'] and p['participant_id'] != 'UNKNOWN'}
        predicted = next(iter(active)) if len(active) == 1 else 'UNKNOWN'
        if expected not in reference['enrolled_speakers']:
            category = 'unknown_rejected' if predicted == 'UNKNOWN' else 'unknown_accepted'
        else:
            category = 'known_unknown' if predicted == 'UNKNOWN' else 'known_correct' if predicted == expected else 'known_incorrect'
        counts[category] += length
    return counts


def run_worker(command, *, payload=None):
    env = {**os.environ, 'PYTHONUTF8': '1', 'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0'}
    result = subprocess.run(command, cwd=BACKEND, input=json.dumps(payload) if payload is not None else None,
                            capture_output=True, text=True, encoding='utf-8', env=env, timeout=600)
    if result.returncode:
        try:
            if json.loads(result.stdout.strip().splitlines()[-1]).get('error') == 'insufficient_memory':
                raise RuntimeError('The local diarization worker reported insufficient memory.')
        except (IndexError, json.JSONDecodeError):
            pass
        raise RuntimeError('A local model worker failed or had insufficient memory; check its environment and available RAM.')
    return json.loads(result.stdout.strip().splitlines()[-1])


def run(args):
    import psutil
    if psutil.virtual_memory().available < 1024 ** 3:
        raise RuntimeError('Less than 1 GiB RAM is available; close other applications before running models.')
    from diarization.voice_embedding import get_extractor, release_extractor
    from diarization.voice_matching import Embedding, MatchingPolicy, extract_segments, match_segments
    from diarization.speaker_alignment import align_words

    base = (DATA / args.prepared).resolve()
    if not base.is_relative_to(DATA.resolve()):
        raise ValueError('Prepared directory must be inside the development data directory.')
    if not args.scenario.replace('_', '').isalnum():
        raise ValueError('Invalid scenario name.')
    audio = base / 'conversations' / f'{args.scenario}.wav'
    ref = json.loads((base / 'conversations' / f'{args.scenario}.json').read_text(encoding='utf-8'))
    if not audio.is_file():
        raise ValueError('Scenario audio is missing.')
    if any(v is None for v in (args.similarity, args.margin, args.min_speech)) and any(v is not None for v in (args.similarity, args.margin, args.min_speech)):
        raise ValueError('Provide all three experimental thresholds or none.')
    policy = MatchingPolicy(enabled=args.similarity is not None, mode='segment', min_similarity=args.similarity,
                            min_margin=args.margin, min_speech_seconds=args.min_speech)
    started = time.perf_counter()
    stt = None
    if args.transcribe:
        # Transcription worker exits before diarization and enrollment models start.
        stt = run_worker([str(BACKEND / '.venv-stt/Scripts/python.exe'), '-m', 'diarization.alignment_dev',
                          '--worker', 'transcription', str(audio)])
    dia_start = time.perf_counter()
    opts = {'num_speakers': args.speakers} if args.speakers else {}
    dia = run_worker([str(BACKEND / '.venv-diarization/Scripts/python.exe'), '-m', 'diarization.worker'],
                     payload={'paths': [str(audio)], 'options': opts})
    diarization_wall = time.perf_counter() - dia_start
    intervals = dia['intervals']
    alignment = None
    if stt:
        stt_result = stt['results'][0]
        if abs(stt_result['duration_seconds'] - dia['durations'][0]) > .02:
            raise ValueError('Decoded transcription and diarization durations differ.')
        words_by_segment = {}
        for word in stt_result['words']:
            words_by_segment.setdefault(word['segment_index'], []).append(word)
        words = []
        for index, segment in enumerate(stt_result['segments']):
            entries = words_by_segment.get(index, [])
            if index in stt_result['segments_without_words'] or not entries:
                entries = [{'text': ' ' + segment['text'], 'start_seconds': None, 'end_seconds': None, 'segment_index': index, 'probability': None}]
            words.extend({**word, 'source_segment_index': 1} for word in entries)
        alignment = align_words(words, intervals, [dia['durations'][0]], stt_result['transcript'])
        alignment = {'word_count': len(words), 'unassigned_word_count': alignment['unassigned_word_count'],
                     'ambiguous_word_count': alignment['ambiguous_word_count'], 'warning': 'No word-level speech reference was provided.'}
    extractor = get_extractor()
    extraction_start = time.perf_counter()
    profiles = {}
    for person in ref['enrolled_speakers']:
        voice = extractor.extract_recording(base / 'enrollment' / f'{person}_10s.wav')
        profiles[person] = Embedding(voice.vector, voice.model_id, 'standalone-mono16k-v1', 'synthetic-session', voice.duration_seconds)
    enrollment_seconds = time.perf_counter() - extraction_start
    segment_start = time.perf_counter()
    segments = extract_segments(audio, intervals, extractor, session_id='synthetic-session', preprocessing_id='standalone-mono16k-v1', min_seconds=args.extract_min_seconds)
    extraction_seconds = time.perf_counter() - segment_start
    matching_start = time.perf_counter()
    matches = match_segments('synthetic-session', segments, profiles, policy)
    match_seconds = time.perf_counter() - matching_start
    predictions = [{'start': row['start'], 'end': row['end'], 'participant_id': row['match'].participant_id if row['match'] else 'UNKNOWN'} for row in matches]
    counts = proxy_durations(ref, predictions)
    known_total = counts['known_correct'] + counts['known_incorrect'] + counts['known_unknown']
    unknown_total = counts['unknown_rejected'] + counts['unknown_accepted']
    def rate(numerator, denominator):
        return {'numerator_seconds': numerator, 'denominator_seconds': denominator,
                'rate': numerator / denominator if denominator else None}
    rates = {'known_correct': rate(counts['known_correct'], known_total),
             'known_incorrect': rate(counts['known_incorrect'], known_total),
             'known_unassigned': rate(counts['known_unknown'], known_total),
             'unknown_false_acceptance': rate(counts['unknown_accepted'], unknown_total),
             'known_false_rejection': rate(counts['known_unknown'], known_total)}
    peak = getattr(psutil.Process().memory_info(), 'peak_wset', None)
    result = {'scenario': args.scenario, 'reference_speaker_count': ref['number_of_distinct_speakers'],
              'detected_speaker_count': len({x['speaker'] for x in intervals}), 'known_count_supplied': args.speakers,
              'matching_enabled': policy.enabled, 'clip_activity_proxy_seconds': counts,
              'clip_activity_proxy_rates': rates,
              'scored_segments': sum(row['match'] is not None for row in matches),
              'skipped_segments': sum(row['match'] is None for row in matches),
              'diarization_error_rate': None, 'speaker_alignment': alignment,
              'timing_seconds': {'diarization_worker_wall': diarization_wall, 'embedding_model_loading': extractor.model_loading_seconds, 'enrollment_embedding_extraction': enrollment_seconds,
                                 'conversation_segment_extraction': extraction_seconds, 'matching': match_seconds,
                                 'total_including_worker_startup': time.perf_counter() - started},
              'memory': {'parent_peak_working_set_mib': peak / 1024**2 if peak else None,
                         'diarization_worker_peak_mib': None},
              'limitations': ['Source clip activity is not ground-truth speech activity.',
                              'Overlapping reference clips are excluded from proxy attribution.',
                              'Segment duration is not verified speech duration.',
                              'No threshold or identification accuracy is validated by this controlled example.',
                              'Worker peak memory is not measured; no combined peak is claimed.']}
    profiles.clear()
    release_extractor()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared', default='prepared_v2')
    parser.add_argument('--scenario', default='01_two_speakers')
    parser.add_argument('--speakers', type=int, help='Optional exact count; omit for automatic detection')
    parser.add_argument('--transcribe', action='store_true', help='Also run local Faster-Whisper and word alignment')
    parser.add_argument('--extract-min-seconds', type=float, default=1.0, help='Experimental segment extraction gate, not verified speech duration')
    parser.add_argument('--similarity', type=float)
    parser.add_argument('--margin', type=float)
    parser.add_argument('--min-speech', type=float)
    args = parser.parse_args()
    if args.speakers is not None and args.speakers < 1:
        parser.error('Speaker count must be positive.')
    try:
        print(json.dumps(run(args), indent=2, allow_nan=False))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f'Experiment unavailable: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
