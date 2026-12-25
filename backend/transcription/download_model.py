"""Download and verify the official tiny.en Faster-Whisper model locally."""

from __future__ import annotations

import json
import time
from pathlib import Path

from faster_whisper.utils import download_model

from transcription.config import ModelConfiguration, available_memory_gib, load_model_configuration
from transcription.model_loader import ModelLoadError, load_model


def directory_size_bytes(directory: Path) -> int:
    """Return the total size of a local model cache or model snapshot."""
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def download(config: ModelConfiguration) -> Path:
    """Fetch the official model repository into the dedicated ignored cache."""
    config.model_cache.mkdir(parents=True, exist_ok=True)
    try:
        return Path(
            download_model(
                config.repository_id,
                cache_dir=str(config.model_cache),
                local_files_only=False,
            )
        )
    except Exception as error:
        raise ModelLoadError(
            "Could not download tiny.en. Check your network connection and free disk space, then try again."
        ) from error


def run_initialization_test() -> dict[str, object]:
    """Download if needed, then prove the model can load in offline-only mode."""
    config = load_model_configuration()
    size_before = directory_size_bytes(config.model_cache) if config.model_cache.exists() else 0
    snapshot_path = download(config)
    size_after_download = directory_size_bytes(config.model_cache)
    memory_before_load = available_memory_gib()

    started_at = time.perf_counter()
    first_instance = load_model(config, local_files_only=True)
    load_seconds = round(time.perf_counter() - started_at, 3)
    memory_after_load = available_memory_gib()
    reused_instance = load_model(config, local_files_only=True) is first_instance

    return {
        "model_name": config.model_name,
        "repository": config.repository_id,
        "model_location": str(snapshot_path),
        "model_size_mib": round(directory_size_bytes(snapshot_path) / 1024**2, 2),
        "cache_size_change_mib": round((size_after_download - size_before) / 1024**2, 2),
        "model_load_seconds": load_seconds,
        "available_memory_before_load_gib": memory_before_load,
        "available_memory_after_load_gib": memory_after_load,
        "memory_change_gib": (
            round(memory_before_load - memory_after_load, 2)
            if memory_before_load is not None and memory_after_load is not None
            else None
        ),
        "device": config.device,
        "compute_type": config.compute_type,
        "cpu_threads": config.cpu_threads,
        "num_workers": config.num_workers,
        "language": config.language,
        "offline_loading_verified": True,
        "singleton_reused": reused_instance,
    }


def main() -> int:
    try:
        print(json.dumps(run_initialization_test(), indent=2))
    except (ModelLoadError, ValueError) as error:
        print(f"Model initialization failed: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
