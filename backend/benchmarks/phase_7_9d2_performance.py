"""Fresh sequential A/D performance; isolated process, no reference inputs."""
import asyncio
import csv
import json
import os
import time
from pathlib import Path

os.environ.update({'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','PYANNOTE_METRICS_ENABLED':'0'})
from benchmarks.phase_7_9d2_compare import ROOT, OUT, POLICY, read, save, verified
from services.session_service import session_service
from services.voice_profiles import voice_profile_service
from services.voice_worker_client import voice_worker, VoiceWorkerError
from services.transcription_client import transcription_client
from services.audio_validation import ValidatedAudioFile
from services.diarization_config import DiarizationConfig
import services.conversation_processing as processing


async def main():
    cfg=read(POLICY); assert (cfg['min_similarity'],cfg['min_margin'],cfg['min_speech_seconds']) == (0.4,0.1,1)
    os.environ.update({'VOICE_MATCHING_ENABLED':'true','VOICE_MATCH_CALIBRATED':'true','VOICE_MATCH_MIN_SIMILARITY':'0.4',
                       'VOICE_MATCH_MIN_MARGIN':'0.1','VOICE_MATCH_MIN_SPEECH_SECONDS':'1','TRANSCRIPTION_SERVICE_URL':'http://127.0.0.1:8001'})
    session=session_service.start_session().session_id
    try:
        for name in ('P01','P02','P03','P04'):
            p=voice_profile_service.create_participant(session,name); op=voice_profile_service.begin_enrollment(session,p.participant_id)
            v=await voice_worker.request({'operation':'enroll','path':str(ROOT/'enrollment'/f'{name}_enroll.wav')})
            vec=v.pop('vector')
            try: voice_profile_service.enroll_participant(session,p.participant_id,vec,model_id=v['model_id'],operation_id=op,display_name=name)
            finally:
                for j in range(len(vec)): vec[j]=0.0
        # Same warm local transcription service; workers restart under the
        # normal serialized low-memory lifecycle after each diarization.
        for index in (1,8,10,11):
            for label,mode,guard in (('A','discard','0'),('D','subtract','0.2')):
                path,old,transcript,_=verified(index); target=OUT/f'fresh_{index:02}_{label}.json'
                if target.exists(): print(f'Skip fresh {index:02} {label}',flush=True); continue
                os.environ['VOICE_CLEAN_SPEECH_MODE']=mode; os.environ['TRANSCRIPT_BOUNDARY_GUARD_SECONDS']=guard
                diag={}; timings={}; started=time.perf_counter(); status='ok'; error=None
                print(f'Fresh {index:02} {label}',flush=True)
                original_diag=processing.diarize; original_match=processing.match_round; original_align=processing.align_transcript
                async def timed_diarize(files,options):
                    parent=time.perf_counter()
                    exe=Path(__file__).resolve().parents[1]/'.venv-diarization/Scripts/python.exe'
                    process=await asyncio.create_subprocess_exec(str(exe),'-m','benchmarks.phase_7_9d2_worker',cwd=str(exe.parents[2]),
                        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                    try: stdout,_=await asyncio.wait_for(process.communicate(json.dumps({'paths':[str(f.path) for f in files],'options':{}}).encode()),timeout=180)
                    except (asyncio.TimeoutError,asyncio.CancelledError):
                        process.kill();await process.wait();raise
                    if process.returncode:
                        raise processing.DiarizationFailure('insufficient_memory' if b'insufficient_memory' in stdout else 'worker_failed')
                    data=json.loads(stdout);diag.update(data)
                    diag['parent_wall_seconds']=time.perf_counter()-parent
                    diag['startup_and_ipc_seconds']=max(0.,diag['parent_wall_seconds']-data['child_wall_seconds'])
                    return data
                async def timed_match(*args):
                    # A harmless invalid request starts the normal voice worker;
                    # it is rejected before importing the model. Matching then
                    # includes voice-model load and actual extraction.
                    t=time.perf_counter()
                    try: await voice_worker.request({'operation':'benchmark_startup_probe'})
                    except VoiceWorkerError: pass
                    timings['voice_startup_probe_seconds']=time.perf_counter()-t
                    t=time.perf_counter()
                    try: return await original_match(*args)
                    finally: timings['voice_matching_seconds']=time.perf_counter()-t
                def timed_align(*args,**kwargs):
                    t=time.perf_counter()
                    try: return original_align(*args,**kwargs)
                    finally: timings['annotation_alignment_seconds']=time.perf_counter()-t
                processing.diarize=timed_diarize;processing.match_round=timed_match;processing.align_transcript=timed_align
                try:
                    file=ValidatedAudioFile(path,'wav',path.stat().st_size)
                    t=time.perf_counter(); tr=await transcription_client.transcribe([file]); timings['whisper_request_wall_seconds']=time.perf_counter()-t
                    timings['whisper_processing_seconds']=tr.processing_time_seconds
                    t=time.perf_counter(); result=await processing.process_round(session,f'R{index}', 'benchmark', tr,[file],DiarizationConfig(True,'auto',None,1,5,False,180.),t)
                    timings['process_round_wall_seconds']=time.perf_counter()-t
                    if result.diarization_status!='completed' or result.matching_status!='completed': raise RuntimeError('Fresh matching or diarization failed')
                    timings['legacy_alignment_seconds']=result.alignment_seconds
                    timings['text_preserved']=''.join(x.text for x in result.annotated_transcript.utterances)==tr.transcript
                except Exception as exc:
                    status='failed';error=f'{type(exc).__name__}: {exc}'
                finally:
                    processing.diarize=original_diag;processing.match_round=original_match;processing.align_transcript=original_align
                total=time.perf_counter()-started
                save(target,{'round':index,'config':label,'status':status,'error':error,'audio_seconds':old['duration'],
                             'wall_seconds':total,'rtf':total/old['duration'],'diarization':{k:v for k,v in diag.items() if k not in ('intervals','durations')},**timings})
                print(f'Fresh {index:02} {label}: {status} {total:.2f}s',flush=True)
    finally:
        await voice_worker.shutdown();session_service.end_session(session)


if __name__=='__main__': asyncio.run(main())
