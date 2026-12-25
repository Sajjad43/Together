"""Explicit local development benchmark; prints sensitive text, never saves it."""
import argparse
import ctypes
import os
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from transcription.model_loader import load_model
from transcription.transcriber import transcribe_audio


def working_set_mib():
    if os.name != "nt":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [(name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb):
        return None
    return counters.PeakWorkingSetSize / 1024**2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    args = parser.parse_args()
    load_model()
    results = []
    for enabled in (False, True):
        started = time.perf_counter()
        result = transcribe_audio(args.audio, include_word_timestamps=enabled)
        results.append((result, time.perf_counter() - started, working_set_mib()))
    plain, timed = results
    print(f"Duration: {timed[0].duration_seconds:.3f} s")
    for label, (result, elapsed, peak) in zip(("disabled", "enabled"), results):
        memory = f"{peak:.1f} MiB" if peak is not None else "unavailable"
        print(f"{label}: inference={result.processing_time_seconds:.3f} s; total={elapsed:.3f} s; process peak={memory}; transcript words={len(result.transcript.split())}; timed words={len(result.words)}; missing word times={sum(w.start_seconds is None or w.end_seconds is None for w in result.words)}; segments missing word lists={len(result.segments_without_words)}")
    print(f"Inference overhead: {timed[0].processing_time_seconds - plain[0].processing_time_seconds:+.3f} s")
    print(f"Aggregate transcript identical: {plain[0].transcript == timed[0].transcript}")
    if plain[0].transcript != timed[0].transcript:
        print("Disabled transcript:", plain[0].transcript)
        print("Enabled transcript:", timed[0].transcript)
    print("Segment | Start | End | Probability | Word (sensitive)")
    previous = -1.0
    valid = True
    for word in timed[0].words:
        if word.start_seconds is not None and word.end_seconds is not None:
            valid &= previous <= word.start_seconds <= word.end_seconds <= timed[0].duration_seconds + 0.001
            previous = word.start_seconds
        print(f"{word.segment_index:7} | {str(word.start_seconds):>6} | {str(word.end_seconds):>6} | {str(word.probability):>11} | {word.text}")
    print(f"Present timestamps chronological and in bounds: {valid}")
    print("Memory figures are cumulative process peaks; enabled follows disabled in the same process.")


if __name__ == '__main__':
    main()
