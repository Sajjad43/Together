"""One-round local worker: read file paths and options from stdin, output intervals."""
import json
import os
import sys
import time
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'


def main():
    import psutil
    import torch
    from pyannote.audio import Pipeline
    from diarization.test_diarization import decode_audio
    payload = json.load(sys.stdin)
    if psutil.virtual_memory().available < 1024 ** 3:
        print(json.dumps({'error': 'insufficient_memory'}))
        return 2
    torch.set_num_threads(4)
    started = time.perf_counter()
    parts = [decode_audio(Path(path)) for path in payload['paths']]
    durations = [part.shape[1] / 16000 for part in parts]
    pipeline = Pipeline.from_pretrained(str(Path(__file__).resolve().parent / 'models/community-1'))
    if pipeline is None:
        raise RuntimeError('Model unavailable')
    pipeline.to(torch.device('cpu'))
    intervals = []
    offset = 0.0
    for index, waveform in enumerate(parts, 1):
        result = pipeline({'waveform': waveform, 'sample_rate': 16000}, **payload['options']).speaker_diarization
        intervals.extend({'speaker': f'segment_{index:02d}::{label}', 'speaker_label': label,
                          'source_segment_index': index, 'start': offset + segment.start, 'end': offset + segment.end}
                         for segment, _, label in result.itertracks(yield_label=True))
        offset += durations[index - 1]
    print(json.dumps({'durations': durations, 'intervals': intervals, 'processing_seconds': time.perf_counter() - started}))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except MemoryError:
        print(json.dumps({'error': 'insufficient_memory'}))
        sys.exit(2)
