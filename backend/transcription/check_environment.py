"""Report the isolated Faster-Whisper environment without downloading a model."""

from __future__ import annotations

import ctypes
import json
import platform
import sys
from importlib.metadata import PackageNotFoundError, version


def installed_version(package_name: str) -> str:
    """Return an installed package version without importing model code."""
    try:
        return version(package_name)
    except PackageNotFoundError:
        return "not installed"


def available_memory() -> dict[str, float | str]:
    """Read physical-memory information with the Windows API when available."""
    if platform.system() != "Windows":
        return {"available_gib": "unavailable outside Windows"}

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
        return {"available_gib": "could not read"}
    return {
        "total_gib": round(status.total_physical / 1024**3, 2),
        "available_gib": round(status.available_physical / 1024**3, 2),
    }


def cpu_compute_types() -> tuple[list[str], str | None]:
    """Ask CTranslate2 which CPU computation modes this installation supports."""
    try:
        import ctranslate2

        return sorted(ctranslate2.get_supported_compute_types("cpu")), None
    except Exception as error:  # A report should remain useful if the library cannot load.
        return [], f"{type(error).__name__}: {error}"


def main() -> None:
    compute_types, compute_error = cpu_compute_types()
    report = {
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "faster_whisper_version": installed_version("faster-whisper"),
        "ctranslate2_version": installed_version("ctranslate2"),
        "pyav_version": installed_version("av"),
        "cpu_compute_types": compute_types,
        "int8_cpu_inference_supported": "int8" in compute_types,
        "available_system_memory": available_memory(),
    }
    if compute_error:
        report["compute_type_check_error"] = compute_error
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
