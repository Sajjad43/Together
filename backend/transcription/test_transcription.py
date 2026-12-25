"""Explicit development-only command-line test for local transcription."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from transcription.smoke_test import generate_fictional_wav
from transcription.transcriber import TranscriptionError, transcribe_audio


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe a local fictional audio file for development testing.")
    parser.add_argument("audio_path", nargs="?", type=Path, help="Path to a local fictional WAV, WebM, MP3, MP4, M4A, or OGG file.")
    parser.add_argument(
        "--generate-fictional-audio",
        action="store_true",
        help="Generate temporary fictional speech locally with Windows Speech API, then delete it after testing.",
    )
    arguments = parser.parse_args()

    if arguments.audio_path and arguments.generate_fictional_audio:
        parser.error("Choose either a local audio path or --generate-fictional-audio, not both.")
    if not arguments.audio_path and not arguments.generate_fictional_audio:
        parser.error("Provide a fictional local audio path or use --generate-fictional-audio.")

    temporary_audio: Path | None = None
    if arguments.generate_fictional_audio:
        with tempfile.NamedTemporaryFile(prefix="together-fictional-", suffix=".wav", delete=False) as file:
            temporary_audio = Path(file.name)
        generate_fictional_wav(temporary_audio)
        audio_path = temporary_audio
    else:
        audio_path = arguments.audio_path

    try:
        result = transcribe_audio(audio_path)
        # Transcript output is intentionally limited to this explicit development script.
        print(json.dumps(result.to_dict(), indent=2))
        return 0
    except TranscriptionError as error:
        print(json.dumps({"status": "error", "code": error.code, "message": str(error)}, indent=2), file=sys.stderr)
        return 1
    finally:
        if temporary_audio:
            temporary_audio.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
