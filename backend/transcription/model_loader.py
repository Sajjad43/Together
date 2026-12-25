"""Reusable, process-local Faster-Whisper model loader."""

from __future__ import annotations

from threading import Lock

import ctranslate2
from faster_whisper import WhisperModel
from faster_whisper.utils import download_model

from transcription.config import ModelConfiguration, available_memory_gib, load_model_configuration

MINIMUM_FREE_MEMORY_GIB = 1.0


class ModelLoadError(RuntimeError):
    """Raised when the configured local model cannot be loaded safely."""


_loaded_model: WhisperModel | None = None
_loaded_configuration: ModelConfiguration | None = None
_load_lock = Lock()


def _local_model_path(configuration: ModelConfiguration) -> str:
    """Resolve an already-downloaded official model without permitting network access."""
    try:
        return download_model(
            configuration.repository_id,
            cache_dir=str(configuration.model_cache),
            local_files_only=True,
        )
    except Exception as error:
        raise ModelLoadError(
            f"The local {configuration.model_name} model is unavailable. "
            "Run `python -m transcription.download_model` while online first."
        ) from error


def load_model(configuration: ModelConfiguration | None = None, *, local_files_only: bool = True) -> WhisperModel:
    """Return one CPU INT8 model instance per process.

    ``local_files_only`` defaults to True so normal application use never starts
    a model download unexpectedly.
    """
    if not local_files_only:
        raise ModelLoadError("Use download_model.py to download models; the reusable loader is offline-only.")
    active_configuration = configuration or load_model_configuration()

    with _load_lock:
        global _loaded_model, _loaded_configuration
        if _loaded_model is not None:
            if _loaded_configuration != active_configuration:
                raise ModelLoadError("A different transcription model configuration is already loaded in this process.")
            return _loaded_model

        free_memory = available_memory_gib()
        if free_memory is not None and free_memory < MINIMUM_FREE_MEMORY_GIB:
            raise ModelLoadError(
                f"Only {free_memory} GiB RAM is currently free. Close applications until at least "
                f"{MINIMUM_FREE_MEMORY_GIB} GiB is available, then try again."
            )

        try:
            supported_types = ctranslate2.get_supported_compute_types(active_configuration.device)
            if active_configuration.compute_type not in supported_types:
                raise ModelLoadError(
                    f"{active_configuration.compute_type} is not supported for {active_configuration.device}. "
                    f"Available types: {', '.join(sorted(supported_types))}."
                )
            local_path = _local_model_path(active_configuration)
            _loaded_model = WhisperModel(
                local_path,
                device=active_configuration.device,
                compute_type=active_configuration.compute_type,
                cpu_threads=active_configuration.cpu_threads,
                num_workers=active_configuration.num_workers,
            )
            _loaded_configuration = active_configuration
            return _loaded_model
        except ModelLoadError:
            raise
        except MemoryError as error:
            raise ModelLoadError("Not enough memory was available to load the transcription model. Close other applications and retry.") from error
        except Exception as error:
            raise ModelLoadError(f"Could not load the local {active_configuration.model_name} model: {error}") from error


def clear_loaded_model() -> None:
    """Release the process-local reference; intended only for controlled tests."""
    global _loaded_model, _loaded_configuration
    with _load_lock:
        _loaded_model = None
        _loaded_configuration = None
