"""Local enrollment/calibration ranking only; no evaluation or round audio read."""
from __future__ import annotations

import argparse
import csv
import json
import os
import time
import wave
from collections import Counter, defaultdict
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'
BACKEND = Path(__file__).resolve().parents[1]
REPORT = BACKEND.parent / 'PHASE_7_5A_DATASET_REPORT.md'
CONFIG = Path(__file__).with_name('together_voices_config.json')


def read_manifest(root, name, enrolled, unknown):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Manifest must be inside the dataset directory.')
    with path.open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    categories = Counter()
    durations = defaultdict(list)
    selected = {'enrollment': [], 'calibration': []}
    seen = set()
    for row in rows:
        relative = Path(row['file'])
        if relative.is_absolute() or '..' in relative.parts or len(relative.parts) != 2:
            raise ValueError('Manifest contains an invalid file path.')
        split = relative.parts[0]
        if split not in ('enrollment', 'calibration', 'evaluation', 'round_sources') or row['file'] in seen:
            raise ValueError('Unexpected split or duplicate manifest entry.')
        seen.add(row['file'])
        categories[(split, row['participant'])] += 1
        seconds = float(row['seconds'])
        if not 0 < seconds < 3600:
            raise ValueError('Invalid manifest duration.')
        durations[split].append(seconds)
        if split in selected:
            target = (root / relative).resolve()
            if not target.is_relative_to(root.resolve()) or not target.is_file():
                raise ValueError('An enrollment or calibration recording is missing.')
            selected[split].append({**row, '_path': target})
    if len(rows) != 54 or Counter({split: len(values) for split, values in durations.items()}) != Counter(enrollment=4, calibration=15, evaluation=15, round_sources=20):
        raise ValueError('The dataset does not have the expected split counts.')
    if {r['participant'] for r in selected['enrollment']} != set(enrolled) or len(selected['enrollment']) != len(enrolled):
        raise ValueError('Expected exactly one enrollment recording for each configured participant.')
    if Counter(r['participant'] for r in selected['calibration']) != Counter({p: 3 for p in [*enrolled, unknown]}):
        raise ValueError('Calibration must contain three recordings for each configured speaker.')
    return selected, categories, durations


def load_wav(path):
    import numpy as np
    with wave.open(str(path), 'rb') as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
            raise ValueError('A selected WAV is not 16 kHz, 16-bit mono.')
        data = audio.readframes(audio.getnframes())
    if not data:
        raise ValueError('A selected WAV is empty.')
    return np.frombuffer(data, dtype='<i2').astype(np.float32) / 32768.0


def run(root, config):
    import psutil
    available_before = psutil.virtual_memory().available
    if available_before < 1024**3:
        raise RuntimeError('Less than 1 GiB RAM is currently available; close applications before loading the model.')
    import torch
    from diarization.voice_embedding import get_extractor, release_extractor
    from diarization.voice_matching import Embedding, MatchingPolicy, match_speakers
    torch.set_num_threads(4)
    selected, categories, durations = read_manifest(root, config['manifest'], config['enrolled_participants'], config['unknown_calibration_participant'])
    started = time.perf_counter()
    extractor = get_extractor()
    enrollment, probes = {}, {}
    try:
        for row in selected['enrollment']:
            voice = extractor.extract_recording(load_wav(row['_path']))
            enrollment[row['participant']] = voice
        for row in selected['calibration']:
            voice = extractor.extract_recording(load_wav(row['_path']))
            probes[Path(row['file']).stem] = (row['participant'], voice)
        model_extraction_seconds = sum(v.extraction_seconds for v in enrollment.values()) + sum(v.extraction_seconds for _, v in probes.values())
        processing_before_similarity = time.perf_counter() - started
        def wrap(voice):
            return Embedding(voice.vector, voice.model_id, 'standalone-mono16k-v1', 'local-calibration', voice.duration_seconds)
        profiles = {person: wrap(voice) for person, voice in enrollment.items()}
        samples = {name: wrap(voice) for name, (_, voice) in probes.items()}
        score_start = time.perf_counter()
        result = match_speakers('local-calibration', samples, profiles, MatchingPolicy())
        score_seconds = time.perf_counter() - score_start
        info = psutil.Process().memory_info()
        return {'categories': categories, 'durations': durations, 'matrix': result['matrix'], 'matches': result['matches'],
                'expected': {key: person for key, (person, _) in probes.items()},
                'dimensions': next(iter(enrollment.values())).dimensions,
                'model_load_seconds': extractor.model_loading_seconds, 'inference_seconds': model_extraction_seconds,
                'pre_score_wall_seconds': processing_before_similarity, 'matching_seconds': score_seconds,
                'total_seconds': time.perf_counter() - started, 'available_before': available_before,
                'available_after': psutil.virtual_memory().available,
                'peak_working_set': getattr(info, 'peak_wset', None), 'rss_after': info.rss}
    finally:
        enrollment.clear(); probes.clear()
        release_extractor()


def report(result, root, config):
    enrolled = config['enrolled_participants']
    lines = ['# Phase 7.5A: Together-voices dataset and calibration', '',
             '## Verification and scope', '',
             f'Dataset: `{root}`. Run the supplied `verify.py` separately to verify all 54 recordings; this calibration command does not run that verifier. No evaluation or round-source audio was used in model inference, calibration ranking, or threshold selection.', '',
             'Split and participant counts, and duration ranges from the manifest:', '',
             '| Split | Participant counts | Duration range (seconds) | Total seconds |', '|---|---|---:|---:|']
    for split in ('enrollment', 'calibration', 'evaluation', 'round_sources'):
        counts = ', '.join(f'{p}: {n}' for (s, p), n in sorted(result['categories'].items()) if s == split)
        values = result['durations'][split]
        lines.append(f'| {split} | {counts} | {min(values):.2f}–{max(values):.2f} | {sum(values):.2f} |')
    lines += ['', '## Actual calibration similarity matrix', '',
              'Cosine scores are not identity probabilities. The highest score is a ranking, not an accepted identity. P06 was not enrolled and must remain an unknown speaker.', '',
              '| Calibration recording | Expected | P01 | P02 | P03 | P04 | Highest | Second | Margin | Expected ranked first? |',
              '|---|---|---:|---:|---:|---:|---|---|---:|---|']
    correct, known = 0, 0
    for name, scores in sorted(result['matrix'].items()):
        match = result['matches'][name]
        expected = result['expected'][name]
        is_known = expected in enrolled
        good = is_known and match.best_participant_id == expected
        correct += int(good); known += int(is_known)
        flag = ('yes' if good else 'no') if is_known else 'N/A — unknown'
        values = ' | '.join(f'{scores[p]:.4f}' for p in enrolled)
        lines.append(f'| {name} | {expected} | {values} | {match.best_participant_id} ({match.best_score:.4f}) | {match.second_participant_id} ({match.second_score:.4f}) | {match.margin:.4f} | {flag} |')
    peak = result['peak_working_set']
    peak_text = f"{peak / 1024**2:.1f} MiB" if peak is not None else 'Unavailable on this platform'
    lines += ['', '## Observations and performance', '',
              f'- Known-speaker top-ranked matches: **{correct} of {known} calibration recordings**. This is a small, repeated-speaker sample and is not independent evaluation accuracy.',
              '- The three P06 recordings are unknown-speaker trials; their highest-ranked enrolled participant is not a correct identification.',
              '- No acceptance threshold or similarity margin was calibrated or applied; all actual matching decisions remain UNKNOWN by default.',
              f"- Actual embedding dimensions: **{result['dimensions']}**. Nineteen recordings were embedded (4 enrollment, 15 calibration).",
              f"- Model load: {result['model_load_seconds']:.3f} s. Sum of embedding inference times: {result['inference_seconds']:.3f} s. Wall time through extraction, including model load and decoding: {result['pre_score_wall_seconds']:.3f} s.",
              f"- Similarity matrix and ranking: {result['matching_seconds']:.6f} s. Total measured wall time after imports: {result['total_seconds']:.3f} s.",
              f"- Peak process working set: {peak_text}; process RSS after scoring: {result['rss_after'] / 1024**2:.1f} MiB. Available system RAM before/after: {result['available_before'] / 1024**3:.2f}/{result['available_after'] / 1024**3:.2f} GiB.",
              '', '## Errors', '', 'No model or calibration error occurred during this run.', '', '## Limitations and next step', '',
              'No embeddings, recordings or transcripts were saved by this comparison; scores and pseudonymous IDs appear above. Python and operating-system memory cannot be guaranteed to be securely erased. The dataset uses read speech and cannot establish performance on family conversations or children. Three recordings per speaker and shared reading conditions limit generalization.', '',
              'The held-out evaluation and round-source audio have not been processed by the model. Calibrate experimental thresholds and margins on calibration data only before opening evaluation audio for inference. The verified round-source recordings are available for the next simulated-conversation step, but reference speaker and speech boundaries must be established for accuracy claims.', '',
              'Run again from `backend`:', '', '```powershell', '.\\.venv-diarization\\Scripts\\python.exe -m benchmarks.together_voices_calibration', '```', '',
              'The verifier and path-availability checks were performed separately before this run. The script itself reads only the manifest, enrollment and calibration audio.', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--dataset-root', type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    root = (args.dataset_root or Path(config['dataset_root'])).expanduser().resolve()
    result = run(root, config)
    text = report(result, root, config)
    REPORT.write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
