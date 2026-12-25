"""Run a local Faster-Whisper CPU smoke test with generated fictional speech.

The script never sends audio anywhere. On its first run it downloads the model
weights into this project's ignored ``transcription/models`` directory.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from faster_whisper import WhisperModel

MODEL_NAME = "tiny.en"
FICTIONAL_TEST_TEXT = "Hello. This is a fictional Together transcription test."
MODEL_CACHE = Path(__file__).resolve().parent / "models"


def generate_fictional_wav(destination: Path) -> None:
    """Use Windows' local speech engine to create non-participant test audio."""
    escaped_path = str(destination).replace("'", "''")
    escaped_text = FICTIONAL_TEST_TEXT.replace("'", "''")
    command = f"""
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$speaker.SetOutputToWaveFile('{escaped_path}')
$speaker.Speak('{escaped_text}')
$speaker.Dispose()
"""
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or "Windows could not generate fictional speech audio."
        raise RuntimeError(message)


def transcribe(audio_path: Path) -> str:
    """Load the small English model locally and transcribe a local WAV file."""
    MODEL_CACHE.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(
        MODEL_NAME,
        device="cpu",
        compute_type="int8",
        download_root=str(MODEL_CACHE),
    )
    segments, _info = model.transcribe(str(audio_path), beam_size=1, language="en")
    return " ".join(segment.text.strip() for segment in segments).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--audio",
        type=Path,
        help="Optional local fictional WAV/audio file. If omitted, generate temporary fictional speech.",
    )
    arguments = parser.parse_args()

    temporary_audio: Path | None = None
    if arguments.audio:
        audio_path = arguments.audio.resolve()
        if not audio_path.is_file():
            print("The supplied audio file does not exist.", file=sys.stderr)
            return 2
    else:
        with tempfile.NamedTemporaryFile(prefix="together-fictional-", suffix=".wav", delete=False) as file:
            temporary_audio = Path(file.name)
        generate_fictional_wav(temporary_audio)
        audio_path = temporary_audio

    try:
        print(f"Loading local {MODEL_NAME} model with CPU INT8 inference...")
        transcript = transcribe(audio_path)
        if not transcript:
            print("The smoke test completed, but no speech was recognized.", file=sys.stderr)
            return 1
        print("Local transcription succeeded.")
        print(f"Fictional source: {FICTIONAL_TEST_TEXT}")
        print(f"Transcript: {transcript}")
        return 0
    finally:
        if temporary_audio:
            temporary_audio.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
