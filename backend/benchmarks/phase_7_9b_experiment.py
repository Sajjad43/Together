"""Offline calibration and frozen-policy evaluation; never write embeddings."""
import argparse
import csv
import hashlib
import json
import os
import time
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'

ROOT = Path.home() / 'Downloads' / 'Together-voices'
OUT = Path(__file__).resolve().parents[2]
CONFIG = OUT / 'PHASE_7_9B_FROZEN_CONFIG.json'
PARTICIPANTS = ['P01', 'P02', 'P03', 'P04']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['calibration', 'evaluation'])
    args = parser.parse_args()
    if args.stage == 'evaluation' and not CONFIG.is_file():
        raise SystemExit('Original frozen configuration is missing; provide the original artifact, not the example.')
    import numpy as np
    import psutil
    import torch
    from benchmarks.together_voices_calibration import load_wav
    from diarization.voice_embedding import get_extractor, release_extractor
    from diarization.voice_matching import Embedding, MatchingPolicy, match_speakers
    torch.set_num_threads(4)
    config = None
    if args.stage == 'calibration' and CONFIG.exists():
        raise RuntimeError('Frozen configuration already exists; refusing to overwrite.')
    if args.stage == 'evaluation':
        config = json.loads(CONFIG.read_text(encoding='utf-8'))
        if config['manifest_sha256'] != hashlib.sha256((ROOT / 'manifest.csv').read_bytes()).hexdigest():
            raise RuntimeError('Manifest changed after calibration.')
    with (ROOT / 'manifest.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    selected = [r for r in rows if r['file'].startswith(args.stage + '/')]
    enroll = [r for r in rows if r['file'].startswith('enrollment/')]
    assert len(enroll) == 4 and len(selected) == 15
    started = time.perf_counter(); memory_before = psutil.virtual_memory().available
    extractor = get_extractor()
    profiles = {}
    results = []
    try:
        for row in enroll:
            v = extractor.extract_recording(load_wav(ROOT / row['file']))
            profiles[row['participant']] = Embedding(v.vector, v.model_id, 'mono16k', 'experiment', v.duration_seconds)
        for row in selected:
            audio = load_wav(ROOT / row['file'])
            durations = [None, 1, 2, 3, 5] if args.stage == 'calibration' else [None]
            for duration in durations:
                samples = audio if duration is None else audio[:duration * 16000]
                v = extractor.extract_recording(samples)
                speaker = Embedding(v.vector, v.model_id, 'mono16k', 'experiment', v.duration_seconds)
                policy = MatchingPolicy() if config is None else MatchingPolicy(True, 'cluster', config['min_similarity'], config['min_margin'], config['min_speech_seconds'])
                result = match_speakers('experiment', {'probe': speaker}, profiles, policy)
                m = result['matches']['probe']
                results.append({'file': row['file'], 'expected': row['participant'], 'duration_requested': duration,
                                'duration': v.duration_seconds, 'scores': result['matrix']['probe'],
                                'predicted': m.participant_id, 'reason': m.reason, 'margin': m.margin})
        if args.stage == 'calibration':
            candidates = []
            for similarity in [0.3, 0.4, 0.5, 0.6, 0.7]:
                for margin in [0.05, 0.1, 0.2, 0.3]:
                    for minimum in [1, 2, 3, 5]:
                        decisions = []
                        for r in results:
                            ranked = sorted(r['scores'].items(), key=lambda x: -x[1])
                            decision = ranked[0][0] if r['duration'] >= minimum and ranked[0][1] >= similarity and ranked[0][1] - ranked[1][1] >= margin else 'UNKNOWN'
                            decisions.append((r['expected'], decision))
                        wrong = sum(pred != 'UNKNOWN' and pred != exp for exp, pred in decisions)
                        correct = sum(pred == exp for exp, pred in decisions)
                        candidates.append({'similarity': similarity, 'margin': margin, 'minimum': minimum, 'wrong': wrong, 'correct': correct})
            # Minimize false identifications first, then maximize known coverage;
            # tie-break to a moderate similarity, margin and duration.
            best = min(candidates, key=lambda c: (c['wrong'], -c['correct'], abs(c['similarity']-.5), abs(c['margin']-.1), abs(c['minimum']-3)))
            config = {'dataset': str(ROOT), 'manifest_sha256': hashlib.sha256((ROOT / 'manifest.csv').read_bytes()).hexdigest(),
                      'enrolled': PARTICIPANTS, 'unknown_calibration': 'P06', 'unknown_evaluation': 'P05',
                      'min_similarity': best['similarity'], 'min_margin': best['margin'], 'min_speech_seconds': best['minimum'],
                      'selection': 'Grid on full calibration clips and 1, 2, 3, 5 second prefixes: minimize false IDs, maximize correct IDs, tie-break toward 0.5 similarity, 0.1 margin, 3 seconds. Prefixes are correlated; clip duration includes silence.',
                      'candidate_grid': {'similarity': [0.3, 0.4, 0.5, 0.6, 0.7], 'margin': [0.05, 0.1, 0.2, 0.3], 'min_seconds': [1, 2, 3, 5]}}
            CONFIG.write_text(json.dumps(config, indent=2), encoding='utf-8')
        info = psutil.Process().memory_info()
        output = {'stage': args.stage, 'config_sha256': hashlib.sha256(CONFIG.read_bytes()).hexdigest(), 'model_load_seconds': extractor.model_loading_seconds,
                  'wall_seconds': time.perf_counter()-started, 'available_ram_before_bytes': memory_before,
                  'peak_working_set_bytes': getattr(info, 'peak_wset', None), 'results': results}
        target = OUT / f'PHASE_7_9B_{args.stage.upper()}_SCORES.json'
        if target.exists(): raise RuntimeError('Output exists; refusing to overwrite.')
        target.write_text(json.dumps(output, indent=2), encoding='utf-8')
        print(json.dumps({'output': str(target), 'config': config, 'wall_seconds': output['wall_seconds'], 'trials': len(results), 'peak_working_set_bytes': output['peak_working_set_bytes']}))
    finally:
        for p in profiles.values(): p.vector.fill(0)
        profiles.clear(); release_extractor()


if __name__ == '__main__': main()
