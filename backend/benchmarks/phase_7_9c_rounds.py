"""Offline round benchmark. Prediction and reference scoring are separate stages."""
import argparse
import csv
import gc
import hashlib
import json
import os
import time
import wave
from collections import Counter, defaultdict
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'
ROOT = Path.home() / 'Downloads' / 'Together-rounds'
BASE = Path(__file__).resolve().parents[2]
CONFIG = BASE / 'PHASE_7_9B_FROZEN_CONFIG.json'
OUTPUT = BASE / 'phase_7_9c_results'
MODEL = Path(__file__).resolve().parents[1] / 'diarization/models/community-1'
MODES = {'A': {}, 'B': {'min_speakers': 1, 'max_speakers': 5}, 'C': {'num_speakers': 3}}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    source = Path.home() / 'Downloads' / 'Together-voices' / 'enrollment'
    checks = []
    for person in ('P01', 'P02', 'P03', 'P04'):
        name = f'{person}_enroll.wav'
        a, b = ROOT / 'enrollment' / name, source / name
        if digest(a) != digest(b): raise ValueError(f'Enrollment mismatch: {name}')
        checks.append(name)
    for i in range(1, 12):
        path = ROOT / 'audio' / f'round_{i:02}.wav'
        if not (ROOT / 'references' / f'round_{i:02}.json').is_file(): raise ValueError('Missing reference')
        with wave.open(str(path), 'rb') as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000) or w.getnframes() == 0:
                raise ValueError(f'Invalid audio: {path.name}')
            raw = w.readframes(w.getnframes())
            if not any(raw): raise ValueError(f'Silent audio: {path.name}')
        checks.append(path.name)
    return checks


def predict(config):
    import numpy as np
    import psutil
    import torch
    from pyannote.audio import Pipeline
    from diarization.test_diarization import decode_audio
    from diarization.voice_embedding import release_extractor
    from diarization.voice_worker import dispatch
    import diarization.voice_matching as matching
    torch.set_num_threads(4)
    if psutil.virtual_memory().available < 1024**3: raise RuntimeError('Less than 1 GiB RAM available')
    OUTPUT.mkdir(exist_ok=True)
    config_hash = digest(CONFIG)
    profiles = []
    try:
        for person in ('P01', 'P02', 'P03', 'P04'):
            voice = dispatch({'operation': 'enroll', 'path': str(ROOT / 'enrollment' / f'{person}_enroll.wav')})
            profiles.append({'participant_id': person, 'model_id': voice['model_id'], 'vector': voice['vector']})
        pipeline = Pipeline.from_pretrained(str(MODEL))
        if pipeline is None: raise RuntimeError('Diarization model unavailable')
        pipeline.to(torch.device('cpu'))
        pipeline.segmentation_batch_size = 1
        pipeline.embedding_batch_size = 1
        policy = {'enabled': True, 'mode': 'cluster', 'min_similarity': config['min_similarity'], 'min_margin': config['min_margin'], 'min_speech_seconds': config['min_speech_seconds'], 'allow_single_candidate': False}
        original = matching.match_speakers
        for i in range(1, 12):
            path = ROOT / 'audio' / f'round_{i:02}.wav'
            for mode, options in MODES.items():
                target = OUTPUT / f'round_{i:02}_{mode}.json'
                if target.exists():
                    previous = json.loads(target.read_text(encoding='utf-8'))
                    if previous['config_sha256'] != config_hash or previous['audio_sha256'] != digest(path): raise ValueError('Resume mismatch')
                    if previous['status'] == 'ok':
                        print(f'Skip completed round {i:02} {mode}', flush=True); continue
                print(f'Processing round {i:02} {mode}', flush=True)
                started = time.perf_counter(); captured = []
                def observe(session_id, candidates, enrolled, match_policy):
                    result = original(session_id, candidates, enrolled, match_policy)
                    captured.append({'matrix': result['matrix'], 'durations': {k: v.speech_seconds for k, v in candidates.items()}})
                    return result
                try:
                    if psutil.virtual_memory().available < 768*1024**2: raise RuntimeError('Less than 768 MiB available')
                    waveform = decode_audio(path)
                    duration = waveform.shape[1] / 16000
                    result = pipeline({'waveform': waveform, 'sample_rate': 16000}, **options)
                    intervals = [{'speaker': speaker, 'start': float(item.start), 'end': float(item.end)} for item, _, speaker in result.speaker_diarization.itertracks(yield_label=True)]
                    matching.match_speakers = observe
                    try: mapping = dispatch({'operation': 'match', 'paths': [str(path)], 'intervals': intervals, 'profiles': profiles, 'policy': policy})['mapping']
                    finally: matching.match_speakers = original
                    payload = {'status': 'ok', 'round': i, 'strategy': mode, 'audio_sha256': digest(path), 'config_sha256': config_hash,
                               'duration': duration, 'intervals': intervals, 'mapping': mapping, 'scores': captured[0] if captured else {},
                               'seconds': time.perf_counter()-started, 'peak_working_set_bytes': getattr(psutil.Process().memory_info(), 'peak_wset', None),
                               'available_ram_bytes': psutil.virtual_memory().available}
                    del waveform, result
                except Exception as exc:
                    matching.match_speakers = original
                    payload = {'status': 'failed', 'round': i, 'strategy': mode, 'audio_sha256': digest(path), 'config_sha256': config_hash,
                               'error': f'{type(exc).__name__}: {exc}', 'seconds': time.perf_counter()-started}
                tmp = target.with_suffix('.tmp')
                tmp.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding='utf-8')
                os.replace(tmp, target)
                print(f'Finished round {i:02} {mode}: {payload["status"]} {payload["seconds"]:.1f}s', flush=True)
                gc.collect()
    finally:
        for p in profiles:
            for j in range(len(p['vector'])): p['vector'][j] = 0.0
        profiles.clear(); release_extractor(); gc.collect()


def evaluate():
    # This stage is deliberately separate: references are not opened in predict().
    index = {row['file']: row for row in csv.DictReader((ROOT / 'index.csv').open(encoding='utf-8-sig', newline=''))}
    rows = []
    for i in range(1, 12):
        ref = json.loads((ROOT / 'references' / f'round_{i:02}.json').read_text(encoding='utf-8'))
        for mode in MODES:
            file = OUTPUT / f'round_{i:02}_{mode}.json'
            if not file.exists(): continue
            pred = json.loads(file.read_text(encoding='utf-8'))
            row = {'round': f'{i:02}', 'group': 'independent' if i <= 7 else 'paired', 'strategy': mode, 'status': pred['status']}
            if pred['status'] != 'ok': row['error'] = pred['error']; rows.append(row); continue
            turns = ref['turns']; intervals = pred['intervals']; maps = {x['speaker_label']: x for x in pred['mapping']}
            expected_ids = {t['expected_id'] for t in turns}
            predicted_ids = {x['participant_id'] for x in pred['mapping'] if x['participant_id']}
            correct = wrong = unknown_rejected = unknown_false = missed = 0
            correctly_identified_people = set()
            turn_details = []
            sequence = []
            for turn in turns:
                # Sum overlap by prediction, excluding reference overlap regions.
                totals = defaultdict(float)
                boundaries = sorted({turn['start'], turn['end']} | {max(turn['start'], min(turn['end'], v)) for item in intervals + turns for v in (item['start'], item['end'])})
                for a, b in zip(boundaries, boundaries[1:]):
                    mid = (a+b)/2
                    if sum(t['start'] <= mid < t['end'] for t in turns) != 1: continue
                    active = [x for x in intervals if x['start'] <= mid < x['end']]
                    if len(active) == 1:
                        m = maps.get(active[0]['speaker'], {})
                        identity = m.get('participant_id') or 'UNKNOWN'
                        totals[identity] += b-a
                if not totals: decision = 'MISSED'; missed += 1
                else: decision = max(sorted(totals), key=lambda k: totals[k])
                sequence.append(decision)
                truth = turn['expected_id']
                turn_details.append({'expected': truth, 'decision': decision, 'start': turn['start'], 'end': turn['end'], 'detected_seconds_by_decision': dict(totals)})
                if truth == 'UNKNOWN':
                    if decision == 'UNKNOWN': unknown_rejected += 1
                    elif decision != 'MISSED': unknown_false += 1
                elif decision == truth: correct += 1; correctly_identified_people.add(truth)
                elif decision not in ('UNKNOWN', 'MISSED'): wrong += 1
            ref_overlap = sum(max(0., min(a['end'], b['end'])-max(a['start'], b['start'])) for n,a in enumerate(turns) for b in turns[n+1:])
            clean_seconds = defaultdict(float)
            for interval in intervals:
                clean_seconds.setdefault(interval['speaker'], 0.0)
                if not any(other['speaker'] != interval['speaker'] and max(interval['start'], other['start']) < min(interval['end'], other['end']) for other in intervals):
                    clean_seconds[interval['speaker']] += interval['end'] - interval['start']
            row.update({'expected_count': int(index[f'round_{i:02}.wav']['speakers']), 'detected_count': len({v['speaker'] for v in intervals}),
                        'expected_sequence': ' '.join(t['expected_id'] for t in turns), 'predicted_sequence': ' '.join(sequence),
                        'known_turns': sum(t['expected_id'] != 'UNKNOWN' for t in turns), 'unknown_turns': sum(t['expected_id'] == 'UNKNOWN' for t in turns),
                        'correct_turns': correct, 'wrong_turns': wrong, 'unknown_rejected': unknown_rejected, 'unknown_false': unknown_false,
                        'missed_turns': missed, 'missed_known_participants': len((expected_ids - {'UNKNOWN'}) - correctly_identified_people),
                        'insufficient_speakers': sum(x['match_status'] == 'INSUFFICIENT_AUDIO' for x in pred['mapping']),
                        'overlap_placement_seconds': round(ref_overlap, 3), 'seconds': round(pred['seconds'], 3), 'audio_seconds': pred['duration'],
                        'rtf': round(pred['seconds']/pred['duration'], 3), 'peak_working_set_bytes': pred['peak_working_set_bytes'],
                        'mapping_json': json.dumps(pred['mapping'], separators=(',', ':')), 'scores_json': json.dumps(pred['scores'], separators=(',', ':')),
                        'clean_seconds_json': json.dumps(dict(clean_seconds), separators=(',', ':')),
                        'turn_details_json': json.dumps(turn_details, separators=(',', ':'))})
            rows.append(row)
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with (BASE / 'PHASE_7_9C_PER_ROUND.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
    print(json.dumps({'rows': len(rows), 'successful': sum(r['status'] == 'ok' for r in rows)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('stage', choices=['verify', 'predict', 'evaluate']); args = parser.parse_args()
    if args.stage != 'verify' and not CONFIG.is_file():
        raise SystemExit('Original frozen configuration is missing; provide the original artifact, not the example.')
    if args.stage == 'verify': print(json.dumps({'verified_files': verify()}))
    elif args.stage == 'predict':
        verify(); predict(json.loads(CONFIG.read_text(encoding='utf-8')))
    else: evaluate()
