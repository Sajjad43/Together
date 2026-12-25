"""Configuration for isolated local Faster-Whisper model loading."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_CACHE = BACKEND_DIRECTORY / "transcription" / "models"
DEFAULT_MODEL_NAME = "tiny.en"
MODEL_REPOSITORIES = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "base.en": "Systran/faster-whisper-base.en",
}
DEFAULT_REPOSITORY_ID = MODEL_REPOSITORIES[DEFAULT_MODEL_NAME]
SUPPORTED_CPU_COMPUTE_TYPES = {"float32", "int8", "int8_float32"}


class ConfigurationError(ValueError):
    """Raised when a transcription environment variable is not safe to use."""


def word_timestamps_enabled() -> bool:
    value = os.getenv("WORD_TIMESTAMPS_ENABLED", "true").strip().lower()
    if value not in {"true", "false", "1", "0", "yes", "no"}:
        raise ConfigurationError("WORD_TIMESTAMPS_ENABLED must be true or false.")
    return value in {"true", "1", "yes"}


@dataclass(frozen=True)
class ModelConfiguration:
    model_name: str
    repository_id: str
    device: str
    compute_type: str
    cpu_threads: int
    num_workers: int
    beam_size: int
    language: str
    model_cache: Path


def _positive_integer(name: str, default: int) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as error:
        raise ConfigurationError(f"{name} must be a whole number.") from error
    if value < 1:
        raise ConfigurationError(f"{name} must be at least 1.")
    return value


def _cache_directory() -> Path:
    directory = Path(os.getenv("TOGETHER_STT_MODEL_CACHE", str(DEFAULT_MODEL_CACHE))).resolve()
    try:
        directory.relative_to(BACKEND_DIRECTORY)
    except ValueError as error:
        raise ConfigurationError("TOGETHER_STT_MODEL_CACHE must be inside the backend directory.") from error
    return directory


def load_model_configuration() -> ModelConfiguration:
    """Read configuration with conservative CPU-only defaults for this machine."""
    model_name = os.getenv("TOGETHER_STT_MODEL_NAME", DEFAULT_MODEL_NAME)
    configuration = ModelConfiguration(
        model_name=model_name,
        repository_id=os.getenv("TOGETHER_STT_MODEL_REPOSITORY", MODEL_REPOSITORIES.get(model_name, "")),
        device=os.getenv("TOGETHER_STT_DEVICE", "cpu").lower(),
        compute_type=os.getenv("TOGETHER_STT_COMPUTE_TYPE", "int8").lower(),
        cpu_threads=_positive_integer("TOGETHER_STT_CPU_THREADS", 4),
        num_workers=_positive_integer("TOGETHER_STT_NUM_WORKERS", 1),
        beam_size=_positive_integer("TOGETHER_STT_BEAM_SIZE", 1),
        language=os.getenv("TOGETHER_STT_LANGUAGE", "en").lower(),
        model_cache=_cache_directory(),
    )
    validate_configuration(configuration)
    return configuration


def validate_configuration(configuration: ModelConfiguration) -> None:
    """Fail early with clear messages instead of attempting unsupported inference."""
    expected_repository = MODEL_REPOSITORIES.get(configuration.model_name)
    if expected_repository is None:
        models = ", ".join(sorted(MODEL_REPOSITORIES))
        raise ConfigurationError(f"Supported local benchmark models are: {models}.")
    if configuration.repository_id != expected_repository:
        raise ConfigurationError(f"{configuration.model_name} must use its official Systran faster-whisper repository.")
    if configuration.device != "cpu":
        raise ConfigurationError("This computer has no supported NVIDIA CUDA device; use TOGETHER_STT_DEVICE=cpu.")
    if configuration.compute_type not in SUPPORTED_CPU_COMPUTE_TYPES:
        options = ", ".join(sorted(SUPPORTED_CPU_COMPUTE_TYPES))
        raise ConfigurationError(f"Unsupported CPU compute type. Choose one of: {options}.")
    if configuration.language != "en":
        raise ConfigurationError("This initial tiny.en setup supports English only; use TOGETHER_STT_LANGUAGE=en.")


def available_memory_gib() -> float | None:
    """Return currently available physical memory on Windows without extra packages."""
    if os.name != "nt":
        return None

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return round(status.available_physical / 1024**3, 2)
