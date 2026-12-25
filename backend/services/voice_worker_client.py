"""Serialized process-local IPC to a reusable CPU voice worker."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VoiceWorkerError(RuntimeError):
    def __init__(self, message, code='unavailable'):
        super().__init__(message)
        self.code = code


class VoiceWorkerClient:
    def __init__(self):
        self._process = None
        self._lock = asyncio.Lock()

    async def _stop_locked(self):
        process, self._process = self._process, None
        if process and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    async def shutdown(self):
        async with self._lock:
            await self._stop_locked()

    @asynccontextmanager
    async def pause_for_diarization(self):
        """Prevent voice-model loading until the diarization subprocess exits."""
        async with self._lock:
            await self._stop_locked()
            yield

    async def request(self, payload, timeout=120):
        async with self._lock:
            process = self._process
            if process is None or process.returncode is not None:
                interpreter = ROOT / '.venv-diarization' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
                if not interpreter.is_file():
                    raise VoiceWorkerError('Voice processing is unavailable.')
                env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0', 'PYTHONUTF8': '1'}
                try:
                    process = await asyncio.create_subprocess_exec(str(interpreter), '-m', 'diarization.voice_worker',
                        cwd=str(ROOT), env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL, limit=512 * 1024)
                except (OSError, NotImplementedError) as exc:
                    raise VoiceWorkerError('Voice processing is unavailable.') from exc
                self._process = process
            try:
                encoded = json.dumps(payload, allow_nan=False, separators=(',', ':')).encode('utf-8') + b'\n'
                process.stdin.write(encoded)
                await asyncio.wait_for(process.stdin.drain(), timeout=timeout)
                line = await asyncio.wait_for(process.stdout.readline(), timeout=timeout)
                response = json.loads(line)
                if response.get('ok') is not True:
                    code = response.get('error')
                    if code not in ('insufficient_audio', 'model_unavailable', 'voice_processing_failed'):
                        code = 'voice_processing_failed'
                    raise VoiceWorkerError('Voice processing failed.', code)
                if not isinstance(response.get('result'), dict):
                    raise VoiceWorkerError('Voice processing failed.', 'voice_processing_failed')
                return response['result']
            except asyncio.CancelledError:
                await self._stop_locked()
                raise
            except VoiceWorkerError:
                raise
            except (asyncio.TimeoutError, OSError, ValueError, TypeError, AttributeError) as exc:
                await self._stop_locked()
                raise VoiceWorkerError('Voice processing is unavailable or failed.') from exc


voice_worker = VoiceWorkerClient()
