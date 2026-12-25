"""Measure local Faster-Whisper performance without retaining audio or transcripts."""

from __future__ import annotations

import argparse
import csv
import ctypes
from ctypes import wintypes
import gc
import json
import re
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Iterable

from transcription.config import MODEL_REPOSITORIES, ModelConfiguration, available_memory_gib, load_model_configuration
from transcription.model_loader import ModelLoadError, clear_loaded_model, load_model
from transcription.smoke_test import generate_fictional_wav
from transcription.transcriber import TranscriptionError, _duration_and_signal, transcribe_audio

FRONTEND_TIMEOUT_SECONDS = 20.0
REQUESTED_DURATIONS = (15, 30, 60, 120, 300)
BASE_MODEL_MINIMUM_FREE_MEMORY_GIB = 4.0
DEFAULT_CSV = Path(__file__).resolve().parent / "output" / "benchmark_metrics.csv"


@dataclass(frozen=True)
class BenchmarkMeasurement:
    model: str
    sample: str
    actual_duration_seconds: float
    repeat: int
    decode_seconds: float
    total_transcription_seconds: float
    real_time_factor: float
    frontend_timeout_seconds: float
    within_frontend_timeout: bool
    peak_process_memory_mib: float | None
    available_memory_before_gib: float | None
    available_memory_after_gib: float | None
    segment_count: int
    word_count: int
    status: str
    word_error_rate_percent: float | None


def peak_process_memory_mib() -> float | None:
    """Read peak working-set memory on Windows without a third-party package."""
    if sys.platform != "win32":
        return None

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("page_fault_count", wintypes.DWORD),
            ("peak_working_set_size", ctypes.c_size_t),
            ("working_set_size", ctypes.c_size_t),
            ("quota_peak_paged_pool_usage", ctypes.c_size_t),
            ("quota_paged_pool_usage", ctypes.c_size_t),
            ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
            ("quota_non_paged_pool_usage", ctypes.c_size_t),
            ("pagefile_usage", ctypes.c_size_t),
            ("peak_pagefile_usage", ctypes.c_size_t),
            ("private_usage", ctypes.c_size_t),
        ]

    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(ProcessMemoryCounters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD)
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    process = kernel32.GetCurrentProcess()
    if not psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
        return None
    return round(counters.peak_working_set_size / 1024**2, 2)


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text.lower()))


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Calculate WER only when a caller explicitly supplies a local reference."""
    expected = re.findall(r"[A-Za-z0-9']+", reference.lower())
    actual = re.findall(r"[A-Za-z0-9']+", hypothesis.lower())
    if not expected:
        return 0.0 if not actual else 100.0
    previous = list(range(len(actual) + 1))
    for row, expected_word in enumerate(expected, start=1):
        current = [row]
        for column, actual_word in enumerate(actual, start=1):
            current.append(min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (expected_word != actual_word)))
        previous = current
    return round(previous[-1] / len(expected) * 100, 2)


def load_references(entries: Iterable[str]) -> dict[int, str]:
    references: dict[int, str] = {}
    for entry in entries:
        try:
            index_text, path_text = entry.split("=", maxsplit=1)
            index = int(index_text)
        except ValueError as error:
            raise ValueError("Each --reference must use SAMPLE_INDEX=PATH, for example 1=.\\reference.txt.") from error
        path = Path(path_text).expanduser()
        if not path.is_file():
            raise ValueError(f"Reference file for sample {index} does not exist.")
        references[index] = path.read_text(encoding="utf-8")
    return references


def requested_duration_gaps(durations: list[float]) -> list[int]:
    """Identify requested duration bands without trusting a filename."""
    missing: list[int] = []
    for target in REQUESTED_DURATIONS:
        tolerance = max(3.0, target * 0.2)
        if not any(abs(duration - target) <= tolerance for duration in durations):
            missing.append(target)
    return missing


def model_configuration(model_name: str) -> ModelConfiguration:
    current = load_model_configuration()
    return replace(current, model_name=model_name, repository_id=MODEL_REPOSITORIES[model_name])


def measure_model_load(configuration: ModelConfiguration) -> tuple[float, float | None, float | None]:
    clear_loaded_model()
    gc.collect()
    memory_before = available_memory_gib()
    started_at = time.perf_counter()
    load_model(configuration, local_files_only=True)
    return round(time.perf_counter() - started_at, 3), memory_before, available_memory_gib()


def benchmark_model(
    configuration: ModelConfiguration,
    audio_paths: list[Path],
    references: dict[int, str],
    requested_repeats: int,
) -> tuple[dict[str, object], list[BenchmarkMeasurement]]:
    cold_load_seconds, load_memory_before, load_memory_after = measure_model_load(configuration)

    # One warm-up runs after the cold load and is deliberately excluded from measurements.
    transcribe_audio(audio_paths[0], configuration=configuration)
    measurements: list[BenchmarkMeasurement] = []

    for index, audio_path in enumerate(audio_paths, start=1):
        decode_started = time.perf_counter()
        actual_duration, _has_signal = _duration_and_signal(audio_path)
        decode_seconds = round(time.perf_counter() - decode_started, 3)
        repeats = 1 if actual_duration > 60 else requested_repeats

        for repeat in range(1, repeats + 1):
            memory_before = available_memory_gib()
            started_at = time.perf_counter()
            result = transcribe_audio(audio_path, configuration=configuration)
            total_seconds = round(time.perf_counter() - started_at, 3)
            reference = references.get(index)
            measurements.append(
                BenchmarkMeasurement(
                    model=configuration.model_name,
                    sample=f"sample_{index}",
                    actual_duration_seconds=actual_duration,
                    repeat=repeat,
                    decode_seconds=decode_seconds,
                    total_transcription_seconds=total_seconds,
                    real_time_factor=round(total_seconds / actual_duration, 3),
                    frontend_timeout_seconds=FRONTEND_TIMEOUT_SECONDS,
                    within_frontend_timeout=total_seconds <= FRONTEND_TIMEOUT_SECONDS,
                    peak_process_memory_mib=peak_process_memory_mib(),
                    available_memory_before_gib=memory_before,
                    available_memory_after_gib=available_memory_gib(),
                    segment_count=len(result.segments),
                    word_count=count_words(result.transcript),
                    status=result.status,
                    word_error_rate_percent=(word_error_rate(reference, result.transcript) if reference is not None else None),
                )
            )

    cold_start = {
        "model": configuration.model_name,
        "cold_model_load_seconds": cold_load_seconds,
        "available_memory_before_load_gib": load_memory_before,
        "available_memory_after_load_gib": load_memory_after,
    }
    return cold_start, measurements


def write_csv(path: Path, measurements: list[BenchmarkMeasurement]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not measurements:
        return
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(asdict(measurements[0]).keys()))
        writer.writeheader()
        writer.writerows(asdict(measurement) for measurement in measurements)


def print_table(measurements: list[BenchmarkMeasurement]) -> None:
    headers = ("model", "sample", "duration", "repeat", "decode", "total", "RTF", "<20s", "segments", "words", "peak MiB", "WER")
    rows = [headers]
    for item in measurements:
        rows.append(
            (
                item.model,
                item.sample,
                f"{item.actual_duration_seconds:.2f}s",
                str(item.repeat),
                f"{item.decode_seconds:.3f}s",
                f"{item.total_transcription_seconds:.3f}s",
                f"{item.real_time_factor:.3f}",
                "yes" if item.within_frontend_timeout else "no",
                str(item.segment_count),
                str(item.word_count),
                "n/a" if item.peak_process_memory_mib is None else f"{item.peak_process_memory_mib:.1f}",
                "n/a" if item.word_error_rate_percent is None else f"{item.word_error_rate_percent:.2f}%",
            )
        )
    widths = [max(len(row[column]) for row in rows) for column in range(len(headers))]
    for row_number, row in enumerate(rows):
        print(" | ".join(value.ljust(widths[index]) for index, value in enumerate(row)))
        if row_number == 0:
            print("-+-".join("-" * width for width in widths))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio_paths", nargs="*", type=Path, help="Local fictional audio recordings to benchmark.")
    parser.add_argument("--reference", action="append", default=[], metavar="SAMPLE_INDEX=PATH", help="Optional local reference transcript; never saved to CSV.")
    parser.add_argument("--repeats", type=int, default=2, help="Warm measurements per recording up to 60 seconds (default: 2).")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Ignored development CSV destination for metrics only.")
    parser.add_argument("--generate-fictional-audio", action="store_true", help="Generate one temporary fictional speech WAV for a smoke benchmark.")
    arguments = parser.parse_args()

    if arguments.repeats < 1:
        parser.error("--repeats must be at least 1.")
    if arguments.audio_paths and arguments.generate_fictional_audio:
        parser.error("Provide recordings or use --generate-fictional-audio, not both.")
    if not arguments.audio_paths and not arguments.generate_fictional_audio:
        parser.error("Provide one or more fictional recordings, or use --generate-fictional-audio.")

    temporary_audio: Path | None = None
    if arguments.generate_fictional_audio:
        with tempfile.NamedTemporaryFile(prefix="together-fictional-benchmark-", suffix=".wav", delete=False) as file:
            temporary_audio = Path(file.name)
        generate_fictional_wav(temporary_audio)
        audio_paths = [temporary_audio]
    else:
        audio_paths = [path.expanduser().resolve() for path in arguments.audio_paths]

    try:
        references = load_references(arguments.reference)
        durations = [_duration_and_signal(path)[0] for path in audio_paths]
        print(f"Actual requested-duration gaps: {requested_duration_gaps(durations)} seconds")
        initial_memory = available_memory_gib()
        models = ["tiny.en"]
        if initial_memory is not None and initial_memory >= BASE_MODEL_MINIMUM_FREE_MEMORY_GIB:
            models.append("base.en")
        else:
            print(f"base.en skipped: {initial_memory} GiB free RAM is below the {BASE_MODEL_MINIMUM_FREE_MEMORY_GIB} GiB benchmark threshold.")

        all_measurements: list[BenchmarkMeasurement] = []
        cold_starts: list[dict[str, object]] = []
        for model_name in models:
            cold_start, measurements = benchmark_model(model_configuration(model_name), audio_paths, references, arguments.repeats)
            cold_starts.append(cold_start)
            all_measurements.extend(measurements)

        print("Cold-start measurements:")
        print(json.dumps(cold_starts, indent=2))
        print("Warm transcription measurements:")
        print_table(all_measurements)
        write_csv(arguments.csv.resolve(), all_measurements)
        print(f"Metrics-only CSV: {arguments.csv.resolve()}")
        return 0
    except (ModelLoadError, TranscriptionError, ValueError, OSError) as error:
        print(f"Benchmark failed: {error}", file=sys.stderr)
        return 1
    finally:
        clear_loaded_model()
        if temporary_audio:
            temporary_audio.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
