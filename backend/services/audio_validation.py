import hashlib
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator

import av
from fastapi import HTTPException, UploadFile, status
from starlette.concurrency import run_in_threadpool

MAX_SEGMENT_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 60 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024

ALLOWED_SIGNATURES = {
    "webm": b"\x1a\x45\xdf\xa3",
    "wav": b"RIFF",
    "mp4": b"ftyp",
    "ogg": b"OggS",
}


@dataclass(frozen=True)
class ValidatedAudioSegment:
    format_name: str
    size_bytes: int


@dataclass(frozen=True)
class ValidatedAudioFile:
    """A validated, request-scoped temporary file. Never retain after its context closes."""

    path: Path
    format_name: str
    size_bytes: int


class TemporaryAudioValidator:
    """Validates short-lived uploads without retaining recordings after a request."""

    @asynccontextmanager
    async def validated_files(self, session_id: str, uploads: list[UploadFile]) -> AsyncIterator[list[ValidatedAudioFile]]:
        """Yield valid temporary files, then delete them after the caller finishes using them."""
        safe_session_directory = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
        root = Path(tempfile.gettempdir()) / "together-audio"
        root.mkdir(mode=0o700, exist_ok=True)
        if root.is_symlink() or getattr(root, 'is_junction', lambda: False)():
            raise RuntimeError('Audio temporary directory must not be a link.')
        session_directory = root / safe_session_directory
        session_directory.mkdir(mode=0o700, exist_ok=True)
        if session_directory.is_symlink() or getattr(session_directory, 'is_junction', lambda: False)():
            raise RuntimeError('Audio temporary directory must not be a link.')
        request_directory = Path(tempfile.mkdtemp(prefix='request-', dir=session_directory))
        total_bytes = 0
        validated_files: list[ValidatedAudioFile] = []
        try:
            for index, upload in enumerate(uploads, start=1):
                temporary_path, size_bytes = await self._copy_with_limits(upload, request_directory, index, total_bytes)
                total_bytes += size_bytes
                if total_bytes > MAX_TOTAL_BYTES:
                    raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="The combined recording is too large.")
                metadata = await run_in_threadpool(self._decode_and_validate, temporary_path, size_bytes)
                validated_files.append(ValidatedAudioFile(path=temporary_path, format_name=metadata.format_name, size_bytes=metadata.size_bytes))
            yield validated_files
        finally:
            shutil.rmtree(request_directory, ignore_errors=True)
            for parent in (request_directory.parent, request_directory.parent.parent):
                try:
                    parent.rmdir()
                except OSError:
                    pass

    async def validate(self, session_id: str, uploads: list[UploadFile]) -> list[ValidatedAudioSegment]:
        """Compatibility helper for callers that need validation without file access."""
        async with self.validated_files(session_id, uploads) as validated_files:
            return [ValidatedAudioSegment(format_name=file.format_name, size_bytes=file.size_bytes) for file in validated_files]

    async def _copy_with_limits(self, upload: UploadFile, directory: Path, index: int, current_total: int) -> tuple[Path, int]:
        temporary_path = directory / f"segment-{index}"
        size_bytes = 0
        try:
            with os.fdopen(os.open(temporary_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as destination:
                while chunk := await upload.read(CHUNK_SIZE):
                    size_bytes += len(chunk)
                    if size_bytes > MAX_SEGMENT_BYTES or current_total + size_bytes > MAX_TOTAL_BYTES:
                        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="The recording is too large.")
                    destination.write(chunk)
        except HTTPException:
            temporary_path.unlink(missing_ok=True)
            raise
        if size_bytes == 0:
            temporary_path.unlink(missing_ok=True)
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Audio segments cannot be empty.")
        return temporary_path, size_bytes

    @staticmethod
    def _decode_and_validate(path: Path, size_bytes: int) -> ValidatedAudioSegment:
        with path.open("rb") as audio_file:
            header = audio_file.read(16)
        detected_format = TemporaryAudioValidator._detect_format(header)
        if detected_format is None:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Only WebM, WAV, MP4, and OGG audio files are supported.")
        try:
            with av.open(str(path), mode="r") as container:
                audio_streams = [stream for stream in container.streams if stream.type == "audio"]
                if not audio_streams:
                    raise ValueError("No audio stream found")
                decoded_frames = 0
                for packet in container.demux(audio_streams[0]):
                    for _frame in packet.decode():
                        decoded_frames += 1
                        break
                    if decoded_frames:
                        break
                if decoded_frames == 0:
                    raise ValueError("No decodable audio frames found")
        except (av.FFmpegError, OSError, ValueError) as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The uploaded audio could not be decoded.") from error
        return ValidatedAudioSegment(format_name=detected_format, size_bytes=size_bytes)

    @staticmethod
    def _detect_format(header: bytes) -> str | None:
        if header.startswith(ALLOWED_SIGNATURES["webm"]):
            return "webm"
        if header.startswith(ALLOWED_SIGNATURES["wav"]) and header[8:12] == b"WAVE":
            return "wav"
        if len(header) >= 8 and header[4:8] == ALLOWED_SIGNATURES["mp4"]:
            return "mp4"
        if header.startswith(ALLOWED_SIGNATURES["ogg"]):
            return "ogg"
        return None


audio_validator = TemporaryAudioValidator()
