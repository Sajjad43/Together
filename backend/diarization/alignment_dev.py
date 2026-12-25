"""Explicit local development comparison; prints sensitive transcripts, saves none.

Run from backend: .venv-diarization/Scripts/python -m diarization.alignment_dev file1 [file2 ...]
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'
ROOT = Path(__file__).resolve().parents[1]


def transcription_worker(paths):
    from dataclasses import asdict
    from transcription.transcriber import transcribe_audio
    from transcription.test_word_timestamps_dev import working_set_mib
    started = time.perf_counter()
    output = []
    for path in paths:
        result = transcribe_audio(path, include_word_timestamps=True)
        output.append(asdict(result))
    print(json.dumps({'results': output, 'seconds': time.perf_counter() - started, 'peak_mib': working_set_mib()}))


def diarization_worker(paths, speakers):
    import psutil
    import torch
    from pyannote.audio import Pipeline
    from diarization.test_diarization import decode_audio
    torch.set_num_threads(4)
    waveform_parts = [decode_audio(Path(path)) for path in paths]
    durations = [part.shape[1] / 16000 for part in waveform_parts]
    waveform = torch.cat(waveform_parts, dim=1)
    pipeline = Pipeline.from_pretrained(str(ROOT / 'diarization/models/community-1'))
    pipeline.to(torch.device('cpu'))
    results = []
    for options in ({}, {'num_speakers': speakers}):
        start = time.perf_counter()
        annotation = pipeline({'waveform': waveform, 'sample_rate': 16000}, **options).speaker_diarization
        intervals = [{'speaker': label, 'start': segment.start, 'end': segment.end} for segment, _, label in annotation.itertracks(yield_label=True)]
        results.append({'intervals': intervals, 'seconds': time.perf_counter() - start})
    peak = getattr(psutil.Process().memory_info(), 'peak_wset', None)
    print(json.dumps({'durations': durations, 'results': results, 'peak_mib': peak / 1024**2 if peak else None}))


def run_worker(interpreter, worker, paths, speakers):
    command = [str(interpreter), '-m', 'diarization.alignment_dev', '--worker', worker, '--speakers', str(speakers), *map(str, paths)]
    env = {**os.environ, 'PYTHONUTF8': '1'}
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(f'{worker} worker failed: {result.stderr}')
    if result.stderr.strip():
        print(f'{worker} worker warning: {result.stderr.strip()}', file=sys.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio', nargs='+', type=Path)
    parser.add_argument('--speakers', type=int, default=3, help='Exact count for comparison B only')
    parser.add_argument('--silence-threshold', type=float, default=1.0)
    parser.add_argument('--summary', action='store_true', help='Print turns and metrics without per-word details')
    parser.add_argument('--worker', choices=['transcription', 'diarization'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.speakers < 1 or any(not p.is_file() for p in args.audio):
        parser.error('Specify existing audio files and a positive speaker count.')
    if args.worker == 'transcription':
        transcription_worker(args.audio)
        return
    if args.worker == 'diarization':
        diarization_worker(args.audio, args.speakers)
        return
    from diarization.speaker_alignment import align_words
    paths = [p.resolve() for p in args.audio]
    stt = run_worker(ROOT / '.venv-stt/Scripts/python.exe', 'transcription', paths, args.speakers)
    dia = run_worker(ROOT / '.venv-diarization/Scripts/python.exe', 'diarization', paths, args.speakers)
    boundaries, offset, words, transcripts = [], 0.0, [], []
    for index, (result, duration) in enumerate(zip(stt['results'], dia['durations']), 1):
        if abs(result['duration_seconds'] - duration) > 0.02:
            raise ValueError('Decoded segment durations differ between environments; cannot safely align.')
        transcripts.append(result['transcript'])
        segments_with_missing = set(result['segments_without_words'])
        words_by_segment = {}
        for word in result['words']:
            words_by_segment.setdefault(word['segment_index'], []).append(word)
        for segment_index, segment in enumerate(result['segments']):
            entries = words_by_segment.get(segment_index, [])
            if segment_index in segments_with_missing or not entries:
                entries = [{'text': ' ' + segment['text'], 'start_seconds': None, 'end_seconds': None, 'segment_index': segment_index, 'probability': None}]
            for word in entries:
                words.append({**word, 'source_segment_index': index,
                              'start_seconds': offset + word['start_seconds'] if word['start_seconds'] is not None else None,
                              'end_seconds': offset + word['end_seconds'] if word['end_seconds'] is not None else None})
        offset += duration
        boundaries.append(offset)
    for name, result in zip(('A automatic', f'B exactly {args.speakers}'), dia['results']):
        start = time.perf_counter()
        aligned = align_words(words, result['intervals'], boundaries, ' '.join(t for t in transcripts if t), silence_threshold=args.silence_threshold)
        elapsed = time.perf_counter() - start
        aligned['processing_time_seconds'] = {'transcription_with_model_load': stt['seconds'], 'diarization': result['seconds'], 'alignment': elapsed}
        aligned['diarization_process_peak_mib'] = dia['peak_mib']
        aligned['transcription_process_peak_mib'] = stt['peak_mib']
        print(f'\n{name} (sensitive development output):')
        if args.summary:
            aligned.pop('words')
            aligned.pop('speaker_annotated_transcript')
        print(json.dumps(aligned, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
