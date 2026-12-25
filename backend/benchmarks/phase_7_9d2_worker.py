"""Instrumented equivalent of the one-round production diarization worker."""
import json
import os
import sys
import time
from pathlib import Path

entry=time.perf_counter()
os.environ.update({'HF_HUB_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','PYANNOTE_METRICS_ENABLED':'0'})
import psutil
import torch
from pyannote.audio import Pipeline
from diarization.test_diarization import decode_audio
imports=time.perf_counter()-entry


def main():
    payload=json.load(sys.stdin)
    if psutil.virtual_memory().available < 1024**3:
        print(json.dumps({'error':'insufficient_memory'})); return 2
    torch.set_num_threads(4)
    started=time.perf_counter(); d=time.perf_counter()
    parts=[decode_audio(Path(p)) for p in payload['paths']]; decode=time.perf_counter()-d
    durations=[part.shape[1]/16000 for part in parts]
    d=time.perf_counter(); pipeline=Pipeline.from_pretrained(str(Path(__file__).resolve().parents[1]/'diarization/models/community-1'))
    if pipeline is None: raise RuntimeError('Model unavailable')
    pipeline.to(torch.device('cpu')); model_load=time.perf_counter()-d
    intervals=[]; offset=0.; d=time.perf_counter()
    for index,waveform in enumerate(parts,1):
        result=pipeline({'waveform':waveform,'sample_rate':16000},**payload['options']).speaker_diarization
        intervals.extend({'speaker':f'segment_{index:02d}::{label}','speaker_label':label,'source_segment_index':index,
                          'start':offset+segment.start,'end':offset+segment.end} for segment,_,label in result.itertracks(yield_label=True))
        offset+=durations[index-1]
    infer=time.perf_counter()-d; info=psutil.Process().memory_info()
    print(json.dumps({'durations':durations,'intervals':intervals,'processing_seconds':time.perf_counter()-started,
                      'imports_seconds':imports,'decode_seconds':decode,'model_load_seconds':model_load,'inference_seconds':infer,
                      'child_wall_seconds':time.perf_counter()-entry,'peak_working_set_bytes':getattr(info,'peak_wset',None)}))
    return 0


if __name__=='__main__': sys.exit(main())
