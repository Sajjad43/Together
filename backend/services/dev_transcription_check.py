"""Development-only local transcript inspector for fictional audio.

Never use this tool with participant recordings. Its normal API route does not
return transcript text to the frontend; this explicit command is the exception.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from services.audio_validation import ValidatedAudioFile
from services.transcription_client import transcription_client


def format_name(path: Path) -> str:
    suffixes = {".webm": "webm", ".wav": "wav", ".mp4": "mp4", ".m4a": "mp4", ".ogg": "ogg"}
    try:
        return suffixes[path.suffix.lower()]
    except KeyError as error:
        raise ValueError("Use a fictional WebM, WAV, MP4, M4A, or OGG file.") from error


async def inspect(audio_path: Path) -> None:
    path = audio_path.expanduser().resolve()
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Provide an existing non-empty fictional audio file.")
    result = await transcription_client.transcribe(
        [ValidatedAudioFile(path=path, format_name=format_name(path), size_bytes=path.stat().st_size)]
    )
    print(f"status: {result.status}")
    print(f"word_count: {result.word_count}")
    print(f"audio_duration_seconds: {result.audio_duration_seconds}")
    print(f"processing_time_seconds: {result.processing_time_seconds}")
    print(f"transcript: {result.transcript}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fictional_audio", type=Path)
    arguments = parser.parse_args()
    try:
        asyncio.run(inspect(arguments.fictional_audio))
    except (ValueError, RuntimeError) as error:
        print(f"Development transcription check failed: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
