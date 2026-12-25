"""Offline two-round ranking; never open references or persist embeddings."""
from __future__ import annotations
import gc
import json
import os
import sys
import time
import wave
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'
ROOT = Path.home() / 'Downloads' / 'Together-rounds'
MODEL_ROOT = Path(__file__).resolve().parent / 'models/community-1'


def read_wav(path):
    import numpy as np
    with wave.open(str(path), 'rb') as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000):
            raise ValueError('Expected a mono 16 kHz 16-bit WAV.')
        data = audio.readframes(audio.getnframes())
    if not data:
        raise ValueError('The audio file is empty.')
    return np.frombuffer(data, dtype='<i2').astype(np.float32) / 32768.0


def compare_reference(round_result, reference):
    """Compare post-inference intervals with source-clip placements, not DER."""
    if reference.get('recording') != f"{round_result['round']}.wav":
        raise ValueError('Reference recording does not match the inferred round.')
    comparison = []
    for interval in sorted(round_result['intervals'], key=lambda item: (item['start'], item['end'])):
        overlaps = [(max(0., min(interval['end'], turn['end']) - max(interval['start'], turn['start'])), turn)
                    for turn in reference['turns']]
        best_overlap, expected = max(overlaps, key=lambda item: item[0], default=(0., None))
        rank = round_result['rankings'][interval['speaker']]
        expected_id = expected['expected_id'] if best_overlap > 0 and expected else 'UNKNOWN'
        comparison.append({'anonymous_speaker': interval['speaker'], 'start': interval['start'], 'end': interval['end'],
                           'reference_expected': expected_id, 'accepted_identity': rank['accepted_identity'],
                           'top_ranked_candidate': rank['top'],
                           'ranked_candidate_matches_reference': rank['top'] == expected_id if expected_id != 'UNKNOWN' and rank['top'] else None})
    return {'reference_type': reference.get('reference_type'),
            'reference_sequence': [turn['expected_id'] for turn in reference['turns']],
            'interval_comparison': comparison}


def main():
    import psutil
    available = psutil.virtual_memory().available
    if available < 768 * 1024**2:
        raise RuntimeError('Less than 768 MiB of system memory is available.')
    if available < 1024**3:
        print('Warning: less than 1 GiB of RAM is available; Windows may page heavily.', file=sys.stderr, flush=True)
    import numpy as np
    import torch
    import yaml
    from pyannote.audio import Pipeline
    from diarization.voice_embedding import get_extractor, release_extractor
    from diarization.voice_matching import Embedding, MatchingPolicy, match_speakers

    torch.set_num_threads(4)
    config = yaml.safe_load((MODEL_ROOT / 'config.yaml').read_text(encoding='utf-8'))
    if config['pipeline']['params']['embedding'] != '$model/embedding':
        raise ValueError('The pipeline does not use the expected local embedding checkpoint.')
    start = time.perf_counter()
    extractor = get_extractor()
    model_load = extractor.model_loading_seconds
    extraction_started = time.perf_counter()
    enrollment = {}
    try:
        for person in ('P01', 'P02', 'P03', 'P04'):
            enrollment[person] = extractor.extract_recording(read_wav(ROOT / 'enrollment' / f'{person}_enroll.wav'))
        extraction_time = time.perf_counter() - extraction_started
        model_id = extractor.model_id
        dimensions = next(iter(enrollment.values())).dimensions
        extractor = None
        release_extractor()
        gc.collect()
        print('Enrollment extracted; running automatic diarization locally...', file=sys.stderr, flush=True)
        pipeline_start = time.perf_counter()
        pipeline = Pipeline.from_pretrained(str(MODEL_ROOT))
        if pipeline is None:
            raise RuntimeError('Local diarization model could not be loaded.')
        pipeline.to(torch.device('cpu'))
        pipeline.segmentation_batch_size = 1
        pipeline.embedding_batch_size = 1
        pipeline_load = time.perf_counter() - pipeline_start
        profiles = {person: Embedding(voice.vector, model_id, 'shared-checkpoint-experimental', 'offline-rounds', voice.duration_seconds)
                    for person, voice in enrollment.items()}
        rounds = []
        for name in ('round_01', 'round_06'):
            # Only the requested WAV is read; no reference or expected count is used.
            print(f'Processing {name} with automatic speaker count...', file=sys.stderr, flush=True)
            audio = read_wav(ROOT / 'audio' / f'{name}.wav')
            run_start = time.perf_counter()
            output = pipeline({'waveform': torch.from_numpy(audio).unsqueeze(0), 'sample_rate': 16000})
            inference_time = time.perf_counter() - run_start
            annotation = output.speaker_diarization
            labels = list(annotation.labels())
            vectors = output.speaker_embeddings
            if labels and (vectors is None or len(vectors) != len(labels)):
                raise RuntimeError('Diarization did not return one embedding per detected speaker.')
            intervals = [{'speaker': speaker, 'start': item.start, 'end': item.end}
                         for item, _, speaker in annotation.itertracks(yield_label=True)]
            totals = {label: sum(i['end'] - i['start'] for i in intervals if i['speaker'] == label) for label in labels}
            candidates = {}
            invalid = []
            for label, vector in zip(labels, vectors if vectors is not None else []):
                vector = np.asarray(vector)
                if vector.ndim != 1 or not np.isfinite(vector).all() or float(np.linalg.norm(vector)) <= 1e-12:
                    invalid.append(label)
                else:
                    candidates[label] = Embedding(vector, model_id, 'shared-checkpoint-experimental', 'offline-rounds', totals[label])
            score_start = time.perf_counter()
            # Disabled policy permits rankings only, never acceptance of an ID.
            results = match_speakers('offline-rounds', candidates, profiles, MatchingPolicy())
            score_time = time.perf_counter() - score_start
            rankings = {label: {'scores': results['matrix'][label], 'top': results['matches'][label].best_participant_id,
                                 'top_score': results['matches'][label].best_score,
                                 'second': results['matches'][label].second_participant_id,
                                 'second_score': results['matches'][label].second_score,
                                 'margin': results['matches'][label].margin,
                                 'accepted_identity': results['matches'][label].participant_id} for label in candidates}
            for label in invalid:
                rankings[label] = {'scores': None, 'top': None, 'top_score': None, 'second': None,
                                   'second_score': None, 'margin': None, 'accepted_identity': 'UNKNOWN',
                                   'reason': 'invalid_embedding'}
            rounds.append({'round': name, 'duration_seconds': len(audio)/16000, 'detected_speakers': len(labels),
                           'intervals': intervals, 'rankings': rankings,
                           'diarization_seconds': inference_time, 'similarity_seconds': score_time})
            del output, candidates, vectors, audio
            gc.collect()
        info = psutil.Process().memory_info()
        peak = getattr(info, 'peak_wset', None)
        result = {'embedding_dimensions': dimensions, 'enrollment_model_load_seconds': model_load,
                  'enrollment_extraction_seconds': extraction_time, 'diarization_model_load_seconds': pipeline_load,
                  'total_seconds': time.perf_counter() - start,
                  'peak_working_set_mib': peak/1024**2 if peak else None,
                  'available_memory_gib': psutil.virtual_memory().available/1024**3,
                  'rounds': rounds,
                  'warning': 'Cluster centroids and full-recording embeddings share a checkpoint but score compatibility is not validated; rankings are not identity probabilities.'}
        # Both model calls and all ranking are finished before either reference is opened.
        for round_result in rounds:
            reference_path = ROOT / 'references' / f"{round_result['round']}.json"
            reference = json.loads(reference_path.read_text(encoding='utf-8'))
            round_result['reference_comparison'] = compare_reference(round_result, reference)
        print(json.dumps(result, allow_nan=False))
    finally:
        enrollment.clear()
        extractor = None
        release_extractor()
        gc.collect()


if __name__ == '__main__':
    main()
