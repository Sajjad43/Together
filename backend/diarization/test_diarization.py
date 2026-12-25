"""Run local Community-1 diarization on an audio file; never upload audio."""
import argparse
import os
import time
from pathlib import Path

# Set before importing pyannote or Hugging Face libraries.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["PYANNOTE_METRICS_ENABLED"] = "0"

import av
import numpy as np
import psutil
import torch
from pyannote.audio import Pipeline


def decode_audio(path: Path) -> torch.Tensor:
    """Decode to mono 16 kHz PCM in memory using PyAV's bundled libraries."""
    frames = []
    with av.open(str(path)) as container:
        if not container.streams.audio:
            raise ValueError("The file does not contain an audio stream.")
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
        for frame in container.decode(audio=0):
            frames.extend(item.to_ndarray().reshape(-1) for item in resampler.resample(frame))
        frames.extend(item.to_ndarray().reshape(-1) for item in resampler.resample(None))
    if not frames:
        raise ValueError("The audio file is empty or could not be decoded.")
    return torch.from_numpy(np.concatenate(frames)).reshape(1, -1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="Path to a local audio recording")
    parser.add_argument("--speakers", type=int, help="Known exact number of speakers")
    parser.add_argument("--min-speakers", type=int, default=2, help="Minimum automatic speaker count (default: 2)")
    parser.add_argument("--max-speakers", type=int, default=5, help="Maximum automatic speaker count (default: 5)")
    args = parser.parse_args()
    if args.speakers is not None and args.speakers < 1:
        parser.error("--speakers must be a positive integer.")
    if args.min_speakers < 1 or args.max_speakers < args.min_speakers:
        parser.error("Speaker bounds must be positive, and the maximum must be at least the minimum.")
    if not args.audio.is_file():
        parser.error("Audio file not found.")
    model_path = Path(__file__).resolve().parent / "models" / "community-1"
    torch.set_num_threads(4)
    started = time.perf_counter()
    pipeline = Pipeline.from_pretrained(str(model_path))
    if pipeline is None:
        raise RuntimeError("Could not load the local diarization model.")
    pipeline.to(torch.device("cpu"))
    waveform = decode_audio(args.audio)
    inference_started = time.perf_counter()
    options = {"num_speakers": args.speakers} if args.speakers is not None else {"min_speakers": args.min_speakers, "max_speakers": args.max_speakers}
    result = pipeline({"waveform": waveform, "sample_rate": 16000}, **options)
    inference_seconds = time.perf_counter() - inference_started
    # speaker_diarization, unlike exclusive_speaker_diarization, keeps overlaps.
    annotation = result.speaker_diarization
    totals: dict[str, float] = {}
    print("\nSpeaker intervals (seconds; overlaps are preserved)")
    print(f"{'Speaker':<18}{'Start':>12}{'End':>12}{'Duration':>12}")
    for interval, _, speaker in annotation.itertracks(yield_label=True):
        duration = interval.end - interval.start
        totals[speaker] = totals.get(speaker, 0.0) + duration
        print(f"{speaker:<18}{interval.start:>12.2f}{interval.end:>12.2f}{duration:>12.2f}")
    print("\nTotal speaking time by speaker (overlap counted for each speaker)")
    for speaker, duration in sorted(totals.items()):
        print(f"{speaker:<18}{duration:>12.2f} s")
    memory = psutil.Process().memory_info()
    peak = getattr(memory, "peak_wset", None)
    print(f"\nDetected speakers: {len(totals)}")
    print(f"Audio duration: {waveform.shape[1] / 16000:.2f} s")
    print(f"Diarization time: {inference_seconds:.2f} s")
    print(f"Total elapsed including model loading and decoding: {time.perf_counter() - started:.2f} s")
    print(f"Peak process working set: {peak / 1024**2:.1f} MiB" if peak is not None else "Peak process working set: unavailable on this platform")


if __name__ == "__main__":
    main()
