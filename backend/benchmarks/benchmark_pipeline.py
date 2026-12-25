"""Local, staged CPU benchmark. CSV contains metrics only, never conversation text.

Warm runs keep one model loaded in its own process; the two model processes are
sequential, so request-level latency is reconstructed from measured stages and
reported IPC/startup amortization rather than claimed as a live service timing.
"""
from __future__ import annotations
import argparse
import csv
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'


def stt_worker(path, repeats, words):
    from dataclasses import asdict
    from transcription.config import available_memory_gib
    from transcription.model_loader import load_model
    from transcription.transcriber import transcribe_audio, _duration_and_signal
    from transcription.test_word_timestamps_dev import working_set_mib
    before = available_memory_gib()
    start = time.perf_counter()
    load_model()
    load_seconds = time.perf_counter() - start
    rows = []
    for _ in range(repeats):
        start = time.perf_counter()
        duration, _ = _duration_and_signal(path)
        decode = time.perf_counter() - start
        start = time.perf_counter()
        result = transcribe_audio(path, include_word_timestamps=words)
        wall = time.perf_counter() - start
        rows.append({'duration': duration, 'decode_probe': decode, 'transcription': result.processing_time_seconds,
                     'stt_call_wall': wall, 'result': asdict(result)})
    print(json.dumps({'rows': rows, 'load': load_seconds, 'peak': working_set_mib(), 'available_before': before, 'available_after': available_memory_gib()}))


def diar_worker(path, repeats, speakers, reference=None):
    import psutil
    import torch
    from pyannote.audio import Pipeline
    from diarization.test_diarization import decode_audio
    torch.set_num_threads(4)
    before = psutil.virtual_memory().available / 1024**3
    start = time.perf_counter()
    pipeline = Pipeline.from_pretrained(str(ROOT / 'diarization/models/community-1'))
    pipeline.to(torch.device('cpu'))
    load = time.perf_counter() - start
    rows = []
    for _ in range(repeats):
        start = time.perf_counter()
        waveform = decode_audio(path)
        decode = time.perf_counter() - start
        start = time.perf_counter()
        options = {'num_speakers': speakers} if speakers else {}
        annotation = pipeline({'waveform': waveform, 'sample_rate': 16000}, **options).speaker_diarization
        duration = time.perf_counter() - start
        scores = None
        if reference:
            from pyannote.database.util import load_rttm
            from pyannote.metrics.diarization import DiarizationErrorRate
            references = load_rttm(str(reference))
            if len(references) != 1:
                raise ValueError('Reference RTTM must contain exactly one recording.')
            scores = DiarizationErrorRate(collar=0.0, skip_overlap=False)(next(iter(references.values())), annotation, detailed=True)
        rows.append({'duration': waveform.shape[1] / 16000, 'decode': decode, 'diarization': duration,
                     'intervals': [{'speaker': label, 'start': seg.start, 'end': seg.end} for seg, _, label in annotation.itertracks(yield_label=True)], 'scores': scores})
    peak = getattr(psutil.Process().memory_info(), 'peak_wset', None)
    print(json.dumps({'rows': rows, 'load': load, 'peak': peak / 1024**2 if peak else None,
                      'available_before': before, 'available_after': psutil.virtual_memory().available / 1024**3}))


def launch(interpreter, task, path, repeats, speakers, words, reference=None):
    import psutil
    command = [str(interpreter), '-m', 'benchmarks.benchmark_pipeline', '--worker', task,
               '--repeats', str(repeats), '--speakers', str(speakers), '--words', str(int(words)), str(path)]
    if reference:
        command += ['--reference-rttm', str(reference.resolve())]
    start = time.perf_counter()
    result = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', env={**os.environ, 'PYTHONUTF8': '1'})
    parent = psutil.Process()
    stopped = threading.Event()
    peak = [0]
    def sample():
        while not stopped.is_set():
            try:
                processes = [parent] + parent.children(recursive=True)
                total = sum(p.memory_info().rss for p in processes if p.is_running())
                peak[0] = max(peak[0], total)
            except (psutil.Error, OSError):
                pass
            stopped.wait(.05)
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    stdout, stderr = result.communicate()
    stopped.set()
    sampler.join()
    elapsed = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(f'{task} worker failed: {stderr}')
    if stderr.strip():
        print(f'{task} worker warning: {stderr.strip()}', file=sys.stderr)
    return json.loads(stdout.strip().splitlines()[-1]), elapsed, peak[0] / 1024**2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio', nargs='+', type=Path, help='Independent fictional recordings, one round per file')
    parser.add_argument('--speakers', type=int, default=3)
    parser.add_argument('--repeats', type=int, default=4, help='One cold followed by at least three model-warm runs')
    parser.add_argument('--worker', choices=['stt', 'dia'], help=argparse.SUPPRESS)
    parser.add_argument('--words', type=int, default=0, help=argparse.SUPPRESS)
    parser.add_argument('--reference-rttm', type=Path, help='Optional single-recording RTTM, for one input')
    args = parser.parse_args()
    if args.speakers < 1 or args.repeats < 4 or any(not p.is_file() for p in args.audio):
        parser.error('Use existing audio files, a positive speaker count, and at least four runs.')
    if args.worker == 'stt':
        stt_worker(args.audio[0], args.repeats, bool(args.words)); return
    if args.worker == 'dia':
        diar_worker(args.audio[0], args.repeats, args.speakers if args.words else None, args.reference_rttm); return
    if args.reference_rttm and (len(args.audio) != 1 or not args.reference_rttm.is_file()):
        parser.error('RTTM must exist and be supplied with exactly one input.')
    from diarization.speaker_alignment import align_words
    rows = []
    stt_python = ROOT / '.venv-stt/Scripts/python.exe'
    dia_python = ROOT / '.venv-diarization/Scripts/python.exe'
    for sample_index, input_path in enumerate(args.audio, 1):
        path = input_path.resolve()
        for config in ('A', 'B', 'C'):
            print(f'Sample {sample_index}, configuration {config}: transcription...', flush=True)
            stt, stt_wall, stt_combined_peak = launch(stt_python, 'stt', path, args.repeats, args.speakers, config != 'A')
            dia, dia_wall = None, 0.0
            dia_combined_peak = 0.0
            if config != 'A':
                print(f'Sample {sample_index}, configuration {config}: diarization...', flush=True)
                dia, dia_wall, dia_combined_peak = launch(dia_python, 'dia', path, args.repeats, args.speakers, config == 'C', args.reference_rttm)
            for index, stt_row in enumerate(stt['rows']):
                result = stt_row['result']
                duration = stt_row['duration']
                dia_row = dia['rows'][index] if dia else None
                aligned, align_time = None, 0.0
                if dia_row:
                    if abs(duration - dia_row['duration']) > .02:
                        raise ValueError('Decoded durations differ; refusing to align.')
                    words = [{**w, 'source_segment_index': 1} for w in result['words']]
                    start = time.perf_counter()
                    aligned = align_words(words, dia_row['intervals'], [dia_row['duration']], result['transcript'])
                    align_time = time.perf_counter() - start
                    if index == 0:
                        print(f'\nConfiguration {config}: annotated transcript (fictional test only)')
                        for turn in aligned['turns']:
                            print(f"{turn['speaker']}{' [review]' if turn['uncertain'] else ''}: {turn['text'].strip()}")
                # Worker wall times include process startup, model load, all runs and IPC.
                # Shared overhead is amortized across runs; stage timings are measured.
                stt_overhead = max(0, stt_wall - stt['load'] - sum(r['decode_probe'] + r['stt_call_wall'] for r in stt['rows'])) / args.repeats
                dia_overhead = max(0, dia_wall - dia['load'] - sum(r['decode'] + r['diarization'] for r in dia['rows'])) / args.repeats if dia else 0
                cold = index == 0
                scores = dia_row['scores'] if dia_row else None
                reference_time = scores.get('total', 0) if scores else 0
                der = (scores.get('false alarm', 0) + scores.get('missed detection', 0) + scores.get('confusion', 0)) / reference_time if reference_time else None
                confusion = scores.get('confusion', 0) / reference_time if reference_time else None
                estimated_total = stt_row['decode_probe'] + stt_row['stt_call_wall'] + stt_overhead + (stt['load'] if cold else 0) + align_time
                if dia_row:
                    estimated_total += dia_row['decode'] + dia_row['diarization'] + dia_overhead + (dia['load'] if cold else 0)
                rows.append({'sample': sample_index, 'configuration': config, 'run': 'cold' if cold else f'warm_{index}',
                    'audio_duration_s': duration, 'stt_decode_probe_s': stt_row['decode_probe'], 'diar_decode_s': dia_row['decode'] if dia else None,
                    'model_load_s': stt['load'] + (dia['load'] if dia else 0) if cold else 0,
                    'transcription_s': stt_row['transcription'], 'stt_call_wall_s': stt_row['stt_call_wall'],
                    'diarization_s': dia_row['diarization'] if dia else None, 'alignment_s': align_time,
                    'amortized_process_ipc_overhead_s': stt_overhead + dia_overhead, 'estimated_pipeline_s': estimated_total,
                    'real_time_factor_estimate': estimated_total / duration if duration else None,
                    'stt_worker_peak_mib': stt['peak'], 'diar_worker_peak_mib': dia['peak'] if dia else None,
                    'combined_peak_mib': max(stt_combined_peak, dia_combined_peak), 'available_before_gib': min(stt['available_before'], dia['available_before']) if dia else stt['available_before'],
                    'detected_speakers': aligned['detected_speakers'] if aligned else None, 'turns': len(aligned['turns']) if aligned else None,
                    'unassigned_words': aligned['unassigned_word_count'] if aligned else None, 'ambiguous_words': aligned['ambiguous_word_count'] if aligned else None,
                    'der': der, 'speaker_confusion_rate': confusion})
    output = ROOT / 'benchmarks/benchmark_results.csv'
    with output.open('w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader(); writer.writerows(rows)
    print('\nConfiguration | audio s | cold estimated s | warm avg/min/max estimated s | speakers | unassigned')
    for sample in range(1, len(args.audio) + 1):
        for config in ('A', 'B', 'C'):
            values = [r for r in rows if r['sample'] == sample and r['configuration'] == config]
            warm = [r['estimated_pipeline_s'] for r in values[1:]]
            print(f"{sample}/{config:<12} | {values[0]['audio_duration_s']:.2f} | {values[0]['estimated_pipeline_s']:.2f} | {statistics.mean(warm):.2f}/{min(warm):.2f}/{max(warm):.2f} | {values[0]['detected_speakers']} | {values[0]['unassigned_words']}")
    print(f'\nMetrics-only CSV: {output}')
    print('Pipeline totals are reconstructed stage timings with amortized process/IPC overhead, not measured request-level wall times. Model-warm runs reuse each model in its own sequential worker.')
    if not args.reference_rttm:
        print('No reference RTTM provided; DER and speaker attribution accuracy are unavailable.')


if __name__ == '__main__':
    main()
