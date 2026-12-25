import asyncio
import json

import pytest
from services.voice_worker_client import VoiceWorkerClient, VoiceWorkerError


def test_voice_worker_restarts_after_invalid_response(monkeypatch):
    class Input:
        def write(self, _value): pass
        async def drain(self): pass
    class Output:
        def __init__(self, value): self.value = value
        async def readline(self): return self.value
    class Process:
        def __init__(self, value): self.returncode = None; self.stdin = Input(); self.stdout = Output(value); self.killed = False
        def kill(self): self.killed = True; self.returncode = -1
        async def wait(self): return self.returncode
    broken = Process(b'not json\n')
    recovered = Process(json.dumps({'ok': True, 'result': {'status': 'ok'}}).encode() + b'\n')
    processes = iter((broken, recovered))
    async def create(*_args, **_kwargs): return next(processes)
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', create)
    async def scenario():
        client = VoiceWorkerClient()
        with pytest.raises(VoiceWorkerError): await client.request({'operation': 'test'})
        assert broken.killed and client._process is None
        assert await client.request({'operation': 'test'}) == {'status': 'ok'}
        await client.shutdown()
        assert recovered.killed
    asyncio.run(scenario())
