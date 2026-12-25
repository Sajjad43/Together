"""Compare local Community-1 speaker-count settings without saving audio or results."""
import argparse
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["PYANNOTE_METRICS_ENABLED"] = "0"

CONFIGS = {
    "A automatic": {},
    "B exactly 3": {"num_speakers": 3},
    "C 2-3": {"min_speakers": 2, "max_speakers": 3},
    "D 1-3": {"min_speakers": 1, "max_speakers": 3},
}


def worker(audio, config, reference):
    import av
    import psutil
    import torch
    from pyannote.audio import Pipeline
    from test_diarization import decode_audio

    torch.set_num_threads(4)
    with av.open(audio) as container:
        stream = container.streams.audio[0]
        metadata = {"sample_rate": stream.codec_context.sample_rate,
                    "channels": stream.codec_context.channels,
                    "codec": stream.codec_context.name,
                    "container_duration": container.duration / av.time_base if container.duration is not None else None,
                    "stream_duration": float(stream.duration * stream.time_base) if stream.duration is not None else None}
    waveform = decode_audio(Path(audio))
    metadata["decoded_duration"] = waveform.shape[1] / 16000
    pipeline = Pipeline.from_pretrained(str(Path(__file__).resolve().parent / "models" / "community-1"))
    pipeline.to(torch.device("cpu"))
    start = time.perf_counter()
    annotation = pipeline({"waveform": waveform, "sample_rate": 16000}, **CONFIGS[config]).speaker_diarization
    elapsed = time.perf_counter() - start
    intervals = [{"speaker": label, "start": segment.start, "end": segment.end}
                 for segment, _, label in annotation.itertracks(yield_label=True)]
    scores = None
    if reference:
        from pyannote.database.util import load_rttm
        from pyannote.metrics.diarization import DiarizationErrorRate
        references = load_rttm(reference)
        if len(references) != 1:
            raise ValueError("Reference RTTM must contain exactly one recording.")
        metric = DiarizationErrorRate(collar=0.0, skip_overlap=False)
        scores = metric(next(iter(references.values())), annotation, detailed=True)
    mem = psutil.Process().memory_info()
    print(json.dumps({"metadata": metadata, "intervals": intervals, "seconds": elapsed,
                      "peak_mib": getattr(mem, "peak_wset", 0) / 1024**2 or None, "scores": scores}))


def report(name, data):
    rows = data["intervals"]
    totals = defaultdict(float)
    counts = defaultdict(int)
    print(f"\n{name}: {len(set(row['speaker'] for row in rows))} speakers; {data['seconds']:.2f} s; peak {data['peak_mib']:.1f} MiB")
    print(f"{'Speaker':<14}{'Start':>10}{'End':>10}{'Duration':>10}")
    for row in rows:
        duration = row["end"] - row["start"]
        totals[row["speaker"]] += duration
        counts[row["speaker"]] += 1
        print(f"{row['speaker']:<14}{row['start']:>10.2f}{row['end']:>10.2f}{duration:>10.2f}")
    for speaker in sorted(totals):
        print(f"  {speaker}: {totals[speaker]:.2f} s, {counts[speaker]} intervals")
    overlaps = []
    for i, left in enumerate(rows):
        for right in rows[i + 1:]:
            start, end = max(left['start'], right['start']), min(left['end'], right['end'])
            if left['speaker'] != right['speaker'] and start < end:
                overlaps.append(f"{start:.2f}-{end:.2f} s ({left['speaker']} + {right['speaker']})")
    print("  Overlaps: " + (", ".join(overlaps) if overlaps else "none detected"))
    print("  Timeline (each character is about 0.5 seconds; # indicates speech):")
    width = max(1, int(data['metadata']['decoded_duration'] * 2 + 0.999))
    for speaker in sorted(totals):
        line = ''.join('#' if any(r['speaker'] == speaker and r['start'] < (i + 1) / 2 and r['end'] > i / 2 for r in rows) else '.' for i in range(width))
        print(f"  {speaker:<14}{line}")
    if data['scores'] is not None:
        s = data['scores']
        total = s.get('total', 0)
        print(f"  DER: {(s.get('false alarm', 0) + s.get('missed detection', 0) + s.get('confusion', 0)) / total:.2%}; speaker confusion: {s.get('confusion', 0) / total:.2%} of reference speaker time" if total else "  Reference contains no scored speaker time.")
    return len(totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--reference-rttm", type=Path, help="Optional single-recording manually annotated RTTM")
    parser.add_argument("--worker", choices=CONFIGS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.audio.is_file() or (args.reference_rttm and not args.reference_rttm.is_file()):
        parser.error("Audio or reference file not found.")
    if args.worker:
        worker(str(args.audio.resolve()), args.worker, str(args.reference_rttm.resolve()) if args.reference_rttm else None)
        return
    results = {}
    for config in CONFIGS:
        print(f"Running {config}...", flush=True)
        command = [sys.executable, str(Path(__file__).resolve()), str(args.audio.resolve()), '--worker', config]
        if args.reference_rttm:
            command += ['--reference-rttm', str(args.reference_rttm.resolve())]
        completed = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace')
        if completed.returncode:
            print(f"{config} failed: {completed.stderr}", file=sys.stderr)
            continue
        if completed.stderr.strip():
            print(f"{config} warning: {completed.stderr.strip()}", file=sys.stderr)
        results[config] = json.loads(completed.stdout.strip().splitlines()[-1])
    if not results:
        raise SystemExit("All experiments failed.")
    meta = next(iter(results.values()))['metadata']
    print(f"\nInput: codec={meta['codec']}, sample rate={meta['sample_rate']} Hz, channels={meta['channels']}")
    print(f"Container duration={meta['container_duration']}, stream duration={meta['stream_duration']}, decoded mono 16 kHz duration={meta['decoded_duration']:.3f} s")
    print("Decoding succeeded. Resampling/downmixing are applied; speech preservation and diarization accuracy require listening. No application-level interval filtering is applied.")
    print("\nComparison: configuration | speakers | processing seconds | process peak MiB")
    for name, data in results.items():
        print(f"{name:<16} | {len(set(r['speaker'] for r in data['intervals'])):^8} | {data['seconds']:>18.2f} | {data['peak_mib'] or 0:>16.1f}")
    for name, data in results.items():
        report(name, data)
    if not args.reference_rttm:
        print("\nNo reference RTTM provided: DER and speaker confusion cannot be calculated.")
    if len(results) != len(CONFIGS):
        raise SystemExit("Some experiments failed; comparison is incomplete.")


if __name__ == '__main__':
    main()
