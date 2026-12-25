"""Mock worker verifies separate inference and scoped labels across recordings."""
import io
import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from diarization import worker


def test_each_recording_has_independent_diarization_and_cumulative_offsets():
    calls = []
    class PipelineInstance:
        def to(self, _device): pass
        def __call__(self, data, **_options):
            calls.append(data['waveform'])
            interval = SimpleNamespace(start=.2, end=.8)
            annotation = SimpleNamespace(itertracks=lambda **_kwargs: [(interval, None, 'SPEAKER_00')])
            return SimpleNamespace(speaker_diarization=annotation)
    pipeline_type = SimpleNamespace(from_pretrained=lambda _path: PipelineInstance())
    pyannote_audio = ModuleType('pyannote.audio')
    pyannote_audio.Pipeline = pipeline_type
    fake_torch = SimpleNamespace(set_num_threads=lambda _count: None, device=lambda x: x)
    fake_psutil = SimpleNamespace(virtual_memory=lambda: SimpleNamespace(available=2*1024**3))
    fake_decoder = SimpleNamespace(decode_audio=lambda _path: SimpleNamespace(shape=(1, 32000)))
    payload = {'paths': ['segment-one', 'segment-two'], 'options': {}}
    stdout = io.StringIO()
    modules = {'pyannote': ModuleType('pyannote'), 'pyannote.audio': pyannote_audio, 'torch': fake_torch,
               'psutil': fake_psutil, 'diarization.test_diarization': fake_decoder}
    with patch.dict(sys.modules, modules), patch('sys.stdin', io.StringIO(json.dumps(payload))), patch('sys.stdout', stdout):
        assert worker.main() == 0
    result = json.loads(stdout.getvalue())
    assert len(calls) == 2
    assert result['durations'] == [2., 2.]
    assert [i['speaker'] for i in result['intervals']] == ['segment_01::SPEAKER_00', 'segment_02::SPEAKER_00']
    assert result['intervals'][1]['start'] == 2.2 and result['intervals'][1]['end'] == 2.8
