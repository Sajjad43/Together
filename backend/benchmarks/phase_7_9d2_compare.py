"""Offline four-way comparison. Match, align, and score are separate stages."""
import argparse
import asyncio
import csv
import hashlib
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

os.environ.update({'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1', 'PYANNOTE_METRICS_ENABLED': '0'})
BASE = Path(__file__).resolve().parents[2]
ROOT = Path.home() / 'Downloads' / 'Together-rounds'
OUT = BASE/'phase_7_9d2_output'
POLICY = BASE/'PHASE_7_9B_FROZEN_CONFIG.json'
PREV = BASE/'phase_7_9c_results'
STT = BASE/'phase_7_9d_output'
CONFIGS = {'A': ('discard', 0.0), 'B': ('subtract', 0.0), 'C': ('discard', 0.2), 'D': ('subtract', 0.2)}


def read(path): return json.loads(path.read_text(encoding='utf-8'))
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path, data):
    temp = path.with_suffix('.tmp'); temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8'); os.replace(temp, path)


def verified(i):
    path = ROOT/'audio'/f'round_{i:02}.wav'
    from benchmarks.phase_7_9d_transcription import require_public_round
    require_public_round(path)
    prediction = read(PREV/f'round_{i:02}_A.json')
    transcript = read(STT/f'round_{i:02}_whisper.json')
    if prediction['status'] != 'ok' or prediction['audio_sha256'] != sha(path) or transcript['audio_sha256'] != sha(path) or prediction['config_sha256'] != sha(POLICY):
        raise ValueError('Cached artifact hash mismatch')
    if (transcript['model'], transcript['device'], transcript['compute_type']) != ('tiny.en', 'cpu', 'int8') or not transcript['whisper']['words']:
        raise ValueError('Incompatible cached transcript')
    cfg=read(POLICY)
    if (cfg['min_similarity'], cfg['min_margin'], cfg['min_speech_seconds']) != (0.4, 0.1, 1): raise ValueError('Frozen policy changed')
    return path, prediction, transcript, cfg


def match():
    import numpy as np
    import psutil
    import torch
    from diarization.voice_worker import dispatch, subtract_overlap_ranges
    from diarization.voice_embedding import release_extractor, prepare_waveform
    import diarization.voice_matching as matching
    if psutil.virtual_memory().available < 1024**3: raise RuntimeError('Insufficient available RAM for model load')
    torch.set_num_threads(4); OUT.mkdir(exist_ok=True)
    config=read(POLICY); profiles=[]; original=matching.match_speakers
    try:
        for name in ('P01','P02','P03','P04'):
            enrollment = ROOT/'enrollment'/f'{name}_enroll.wav'
            original_enrollment = Path.home() / 'Downloads' / 'Together-voices' / 'enrollment' / enrollment.name
            if sha(enrollment) != sha(original_enrollment): raise ValueError('Enrollment does not match calibration')
            voice=dispatch({'operation':'enroll','path':str(enrollment)})
            profiles.append({'participant_id':name,'model_id':voice['model_id'],'vector':voice['vector']})
        for i in range(1,12):
            path, previous, transcript, config=verified(i)
            intervals=previous['intervals']; samples=prepare_waveform(path)
            policy={'enabled':True,'mode':'cluster','min_similarity':config['min_similarity'],'min_margin':config['min_margin'],
                    'min_speech_seconds':config['min_speech_seconds'],'allow_single_candidate':False}
            for mode in ('discard','subtract'):
                target=OUT/f'round_{i:02}_match_{mode}.json'
                if target.exists():
                    old=read(target)
                    if old['audio_sha256'] != sha(path) or old['policy_sha256'] != sha(POLICY): raise ValueError('Existing output mismatch')
                    continue
                captured=[]
                def observe(session,candidates,enrolled,match_policy):
                    result=original(session,candidates,enrolled,match_policy)
                    captured.append({'matrix':result['matrix'],'durations':{key:v.speech_seconds for key,v in candidates.items()}})
                    return result
                start=time.perf_counter(); matching.match_speakers=observe
                try: mapping=dispatch({'operation':'match','paths':[str(path)],'intervals':intervals,'profiles':profiles,'policy':policy,'clean_speech_mode':mode})['mapping']
                finally: matching.match_speakers=original
                if mode == 'subtract': ranges=subtract_overlap_ranges(intervals,len(samples))
                else:
                    ranges={s:[] for s in {x['speaker'] for x in intervals}}
                    for item in intervals:
                        if not any(o['speaker'] != item['speaker'] and max(item['start'],o['start']) < min(item['end'],o['end']) for o in intervals):
                            ranges[item['speaker']].append((round(item['start']*16000),min(len(samples),round(item['end']*16000))))
                fragments={s:{'count':len(v),'seconds':sum(b-a for a,b in v)/16000} for s,v in ranges.items()}
                save(target,{'audio_sha256':sha(path),'policy_sha256':sha(POLICY),'mode':mode,'matching_seconds':time.perf_counter()-start,
                             'mapping':mapping,'scores':captured[0] if captured else {},'fragments':fragments})
                print(f'round {i:02}: {mode} complete',flush=True)
            del samples
    finally:
        matching.match_speakers=original
        for p in profiles:
            for j in range(len(p['vector'])): p['vector'][j]=0.0
        profiles.clear(); release_extractor()


def align():
    from benchmarks.phase_7_9d_transcription import convert
    from services.session_service import InMemorySessionService
    from services.voice_profiles import VoiceProfileService
    from services.transcript_alignment import scope_intervals, align_transcript, llm_ready
    store=InMemorySessionService(); service=VoiceProfileService(store); session=store.start_session().session_id
    names={}
    for name in ('P01','P02','P03','P04'):
        p=service.create_participant(session, 'private display '+name); names[name]=p.participant_id
    aliases=store.participant_aliases(session)
    assert [aliases[names[n]] for n in ('P01','P02','P03','P04')] == ['P01','P02','P03','P04']
    for i in range(1,12):
        path, previous, transcript, config=verified(i); tr=convert(transcript)
        intervals=scope_intervals(previous['intervals'],tr.audio_segment_durations)
        for label,(mode,guard) in CONFIGS.items():
            measured=read(OUT/f'round_{i:02}_match_{mode}.json')
            mappings=[{'speaker_label':'segment_01::'+m['speaker_label'], 'participant_id':names.get(m['participant_id']),
                       'display_name':m['participant_id'], 'match_status':m['match_status']} for m in measured['mapping']]
            started=time.perf_counter()
            annotated=align_transcript(session,f'R{i}',tr,intervals,mappings,boundary_guard_seconds=guard)
            formatter=llm_ready(annotated,aliases); alignment_seconds=time.perf_counter()-started
            if ''.join(u.text for u in annotated.utterances) != tr.transcript: raise ValueError('Aggregate transcript changed')
            if 'private display' in formatter: raise ValueError('Display name leaked')
            def stamp(t):
                if t is None: return '--:--'
                t=max(0,int(t)); return f'{t//60:02}:{t%60:02}'
            rendered='\n'.join(f"[{stamp(u.start_time)}–{stamp(u.end_time)}] {aliases.get(u.participant_id, 'AMBIGUOUS' if u.attribution_status=='AMBIGUOUS' else 'UNKNOWN')}: {u.text.strip()}" for u in annotated.utterances)
            save(OUT/f'round_{i:02}_{label}.json',{'round':i,'config':label,'mode':mode,'guard_seconds':guard,'audio_sha256':sha(path),
                 'policy_sha256':sha(POLICY),'aggregate':tr.transcript,'utterances':[asdict(u) for u in annotated.utterances],
                 'llm_ready':formatter,'rendered':rendered,'alignment_seconds':alignment_seconds})
            (OUT/f'round_{i:02}_{label}.txt').write_text(rendered+'\n',encoding='utf-8')
        print(f'round {i:02}: four alignments complete',flush=True)
    # Verify production formatter aliases against changed order, a silent third
    # enrollee, repeated turns, and separate rounds without transcript history.
    from models.annotated_transcript import AnnotatedTranscript, AnnotatedUtterance
    def u(pid,text): return AnnotatedUtterance('segment_01','speaker',pid,'private display', 'MATCHED', text=text,attribution_status='RELIABLE')
    first=llm_ready(AnnotatedTranscript(session,'r1','one two one',(u(names['P01'],'one'),u(names['P02'],'two'),u(names['P01'],'one'))),aliases)
    second=llm_ready(AnnotatedTranscript(session,'r2','four two',(u(names['P04'],'four'),u(names['P02'],'two'))),aliases)
    assert first == 'P01: one\nP02: two\nP01: one' and second == 'P04: four\nP02: two' and 'one' not in second
    save(OUT/'alias_check.json',{'passed':True,'checks':['registration order','different speaking order','silent participant','returning participant','round-local output','no display names']})
    store.end_session(session)


def score():
    # References are deliberately read only after all four predictions exist.
    from benchmarks.phase_7_9d_transcription import convert
    rows=[]; alias_observations={name:0 for name in ('P01','P02','P03','P04')}; alias_failures=[]
    for i in range(1,12):
        path, previous, transcript, config=verified(i); tr=convert(transcript)
        ref=read(ROOT/'references'/f'round_{i:02}.json'); turns=ref['turns']; words=transcript['whisper']['words']
        for label,(mode,guard) in CONFIGS.items():
            result=read(OUT/f'round_{i:02}_{label}.json'); matched=read(OUT/f'round_{i:02}_match_{mode}.json')
            formatted=result['llm_ready'].splitlines()
            if len(formatted) != len(result['utterances']): raise ValueError('Formatter output line count mismatch')
            for utterance,line in zip(result['utterances'],formatted):
                label_text=line.split(':',1)[0]
                if utterance['participant_id']:
                    expected_alias=utterance['display_name']
                    if expected_alias in alias_observations: alias_observations[expected_alias]+=1
                    if label_text != expected_alias: alias_failures.append(f'{i:02}{label}')
                elif not label_text.startswith('Unknown_'): alias_failures.append(f'{i:02}{label}-unknown')
            spans=[]; cursor=0
            for u in result['utterances']: spans.append((cursor,cursor+len(u['text']),u)); cursor+=len(u['text'])
            positions={}; pos=0
            for seg_idx, seg in enumerate(transcript['whisper']['segments']):
                indexes=[j for j,w in enumerate(words) if w['segment_index']==seg_idx]
                if ''.join(words[j]['text'] for j in indexes).strip()!=seg['text']: raise ValueError('Word reconstruction failed')
                for n,j in enumerate(indexes):
                    token=words[j]['text']; token=token.lstrip() if n==0 else token; token=token.rstrip() if n==len(indexes)-1 else token
                    if n==0 and seg_idx: token=' '+token
                    relevant=[u for a,b,u in spans if max(a,pos)<min(b,pos+len(token))]
                    positions[j]=relevant[0] if len(relevant)==1 else None; pos+=len(token)
            if pos != len(tr.transcript): raise ValueError('Text offsets invalid')
            counts={'correct':0,'wrong':0,'known_unassigned':0,'unknown_rejected':0,'unknown_accepted':0,'excluded':0,'ambiguous':0}
            word_rows=[]
            for j,w in enumerate(words):
                u=positions[j]; start=w['start_seconds']; end=w['end_seconds']
                if u and u['attribution_status']=='AMBIGUOUS': counts['ambiguous']+=1
                if start is None or end is None or end<=start: counts['excluded']+=1; continue
                hits=[(max(0,min(end,t['end'])-max(start,t['start'])),t) for t in turns]
                hits=[h for h in hits if h[0]>0]
                if len(hits)!=1 or hits[0][0]<.5*(end-start): counts['excluded']+=1; continue
                truth=hits[0][1]['expected_id']; predicted=u['display_name'] if u and u['participant_id'] and u['match_status']=='MATCHED' else None
                if truth=='UNKNOWN': outcome='unknown_accepted' if predicted else 'unknown_rejected'
                elif not predicted: outcome='known_unassigned'
                elif predicted==truth: outcome='correct'
                else: outcome='wrong'
                counts[outcome]+=1
                word_rows.append({'text':w['text'],'start':start,'end':end,'expected':truth,'predicted':predicted,'outcome':outcome})
            detected=len({x['speaker'] for x in previous['intervals']})
            identified=sorted({m['participant_id'] for m in matched['mapping'] if m['participant_id']})
            expected=sorted({t['expected_id'] for t in turns if t['expected_id']!='UNKNOWN'})
            assigned=counts['correct']+counts['wrong']+counts['unknown_accepted']; eligible=len(words)-counts['excluded']
            fresh_path=OUT/f'fresh_{i:02}_{label}.json'
            fresh=read(fresh_path) if fresh_path.is_file() else {}
            diag=fresh.get('diarization',{})
            rows.append({'round':f'{i:02}','group':'original' if i<=7 else 'paired','config':label,'expected_speaker_count':len({t['speaker'] for t in turns}),
                         'detected_speaker_count':detected,'expected_participants':' '.join(expected),'identified_participants':' '.join(identified),
                         'correctly_identified_participants':' '.join(sorted({w['expected'] for w in word_rows if w['outcome']=='correct'})),
                         'incorrect_participant_ids':' '.join(sorted({w['predicted'] for w in word_rows if w['outcome'] in ('wrong','unknown_accepted')})),
                         'words':len(words), **counts,'eligible_words':eligible,'assigned_words':assigned,
                         'coverage':assigned/eligible if eligible else None,'accuracy_among_assigned':counts['correct']/assigned if assigned else None,
                         'insufficient_clusters':sum(m['match_status']=='INSUFFICIENT_AUDIO' for m in matched['mapping']),
                         'clean_speech_json':json.dumps(matched['fragments'],separators=(',',':')),'match_json':json.dumps(matched['mapping'],separators=(',',':')),
                         'alignment_seconds':result['alignment_seconds'],'matching_seconds':matched['matching_seconds'],'text_preserved':''.join(u['text'] for u in result['utterances'])==tr.transcript,
                         'fresh_status':fresh.get('status'), 'fresh_total_seconds':fresh.get('wall_seconds'), 'fresh_rtf':fresh.get('rtf'),
                         'fresh_whisper_seconds':fresh.get('whisper_processing_seconds'), 'fresh_diarization_startup_ipc_seconds':diag.get('startup_and_ipc_seconds'),
                         'fresh_diarization_import_seconds':diag.get('imports_seconds'), 'fresh_diarization_model_load_seconds':diag.get('model_load_seconds'),
                         'fresh_diarization_inference_seconds':diag.get('inference_seconds'), 'fresh_voice_startup_seconds':fresh.get('voice_startup_probe_seconds'),
                         'fresh_voice_matching_seconds':fresh.get('voice_matching_seconds'), 'fresh_alignment_seconds':fresh.get('annotation_alignment_seconds'),
                         'fresh_diarization_peak_bytes':diag.get('peak_working_set_bytes')})
            save(OUT/f'round_{i:02}_{label}_word_scores.json',word_rows)
    with (OUT/'per_round.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    alias_result=read(OUT/'alias_check.json');alias_result.update({'actual_identified_utterances':alias_observations,'actual_formatter_mismatches':alias_failures})
    save(OUT/'alias_check.json',alias_result)
    if alias_failures: raise ValueError('Session alias mismatch in actual outputs')
    print(f'Scored {len(rows)} configurations',flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['match','align','score']);arg=parser.parse_args()
    if not POLICY.is_file(): raise SystemExit('Original frozen configuration is missing; provide the original artifact, not the example.')
    {'match':match,'align':align,'score':score}[arg.stage]()
