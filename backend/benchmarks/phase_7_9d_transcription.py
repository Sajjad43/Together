"""Offline public-benchmark transcription and isolated round integration.

Run `transcribe` in .venv-stt, then `integrate` in .venv. No reference is
read before every prediction is saved. No embedding is written to disk.
"""
import argparse
import asyncio
import csv
import hashlib
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
os.environ['PYANNOTE_METRICS_ENABLED'] = '0'
ROOT = Path.home() / 'Downloads' / 'Together-rounds'
BASE = Path(__file__).resolve().parents[2]
OUT = BASE / 'phase_7_9d_output'
CONFIG = BASE / 'PHASE_7_9B_FROZEN_CONFIG.json'
PRED = BASE / 'phase_7_9c_results'


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def require_public_round(path):
    # These scripts persist transcripts: reject substituted or private audio.
    from services.public_audio_testing import ROUND_HASHES
    if sha(path) not in ROUND_HASHES:
        raise ValueError('Only allowlisted public benchmark audio may be exported.')


def save(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    os.replace(temp, path)


def transcribe():
    from transcription.transcriber import transcribe_audio
    from transcription.config import load_model_configuration
    import ctypes
    OUT.mkdir(exist_ok=True)
    config = load_model_configuration()
    if (config.model_name, config.device, config.compute_type) != ('tiny.en', 'cpu', 'int8'):
        raise ValueError('Expected tiny.en CPU int8')
    for i in range(1, 12):
        name = f'round_{i:02}'
        path = ROOT / 'audio' / f'{name}.wav'
        require_public_round(path)
        dest = OUT / f'{name}_whisper.json'
        if dest.exists():
            prior = json.loads(dest.read_text(encoding='utf-8'))
            if prior['audio_sha256'] != sha(path): raise ValueError('Audio changed')
            print(f'{name}: existing transcript', flush=True); continue
        print(f'{name}: transcribing', flush=True)
        started = time.perf_counter()
        result = transcribe_audio(path, configuration=config, include_word_timestamps=True)
        if result.status != 'completed': raise RuntimeError(f'{name}: no speech')
        save(dest, {'audio_sha256': sha(path), 'model': config.model_name, 'device': config.device, 'compute_type': config.compute_type,
                    'wall_seconds_including_first_load': time.perf_counter()-started, 'whisper': result.to_dict()})
        print(f'{name}: completed {result.processing_time_seconds}s, {len(result.words)} words', flush=True)


async def transcribe_service():
    """Use an already-running loopback service to avoid loading a second model."""
    import httpx
    OUT.mkdir(exist_ok=True)
    async with httpx.AsyncClient(timeout=180.0, trust_env=False) as client:
        health = (await client.get('http://127.0.0.1:8001/health')).json()
        if (health.get('model_name'), health.get('device'), health.get('compute_type'), health.get('model_ready')) != ('tiny.en', 'cpu', 'int8', True):
            raise RuntimeError('Unexpected local transcription service configuration')
        for i in range(1, 12):
            name = f'round_{i:02}'; path = ROOT / 'audio' / f'{name}.wav'; dest = OUT / f'{name}_whisper.json'
            require_public_round(path)
            if dest.exists():
                if json.loads(dest.read_text(encoding='utf-8'))['audio_sha256'] != sha(path): raise ValueError('Audio changed')
                print(f'{name}: existing transcript', flush=True); continue
            print(f'{name}: transcribing through local service', flush=True)
            started = time.perf_counter()
            with path.open('rb') as audio:
                response = await client.post('http://127.0.0.1:8001/transcribe', files={'audio_segments': (path.name, audio, 'audio/wav')})
            response.raise_for_status(); payload = response.json()
            if payload['status'] != 'completed' or not payload.get('words'): raise RuntimeError(f'{name}: no word timestamps')
            w = {'status': payload['status'], 'language': payload['language'], 'duration_seconds': payload['audio_duration_seconds'],
                 'processing_time_seconds': payload['processing_time_seconds'], 'transcript': payload['transcript'],
                 'segments': [{k:v for k,v in s.items() if k != 'source_segment_index'} for s in payload['segments']],
                 'words': [{k:v for k,v in x.items() if k != 'source_segment_index'} for x in payload['words']],
                 'segments_without_words': [pair[1] for pair in payload.get('segments_without_words', [])]}
            save(dest, {'audio_sha256': sha(path), 'model': 'tiny.en', 'device': 'cpu', 'compute_type': 'int8',
                        'source': 'existing loopback production transcription service', 'wall_seconds_including_first_load': time.perf_counter()-started, 'whisper': w})
            print(f'{name}: completed {w["processing_time_seconds"]}s, {len(w["words"])} words', flush=True)


def convert(source):
    from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
    w = source['whisper']
    return TranscriptionResult(w['status'], w['language'], w['duration_seconds'], w['processing_time_seconds'], w['transcript'],
        tuple(TranscriptSegment(1, s['start_seconds'], s['end_seconds'], s['text']) for s in w['segments']),
        tuple(TranscriptWord(1, v['segment_index'], v['text'], v['start_seconds'], v['end_seconds'], v['probability']) for v in w['words']),
        (w['duration_seconds'],), tuple((1, x) for x in w['segments_without_words']))


async def integrate():
    from services.session_service import session_service
    from services.voice_profiles import voice_profile_service
    from services.voice_worker_client import voice_worker
    from services.diarization_config import DiarizationConfig
    from services.transcript_alignment import scope_intervals, align_transcript, human_readable, llm_ready, structured_json
    from services.audio_validation import ValidatedAudioFile
    import services.conversation_processing as processing
    config = json.loads(CONFIG.read_text(encoding='utf-8'))
    if [config[k] for k in ('min_similarity', 'min_margin', 'min_speech_seconds')] != [0.4, 0.1, 1]: raise ValueError('Frozen settings changed')
    os.environ.update({'VOICE_MATCHING_ENABLED': 'true', 'VOICE_MATCH_CALIBRATED': 'true', 'VOICE_MATCH_MIN_SIMILARITY': str(config['min_similarity']),
                       'VOICE_MATCH_MIN_MARGIN': str(config['min_margin']), 'VOICE_MATCH_MIN_SPEECH_SECONDS': str(config['min_speech_seconds'])})
    session = session_service.start_session().session_id
    id_to_name = {}
    try:
        for name in ('P01', 'P02', 'P03', 'P04'):
            p = voice_profile_service.create_participant(session, name)
            op = voice_profile_service.begin_enrollment(session, p.participant_id)
            v = await voice_worker.request({'operation': 'enroll', 'path': str(ROOT / 'enrollment' / f'{name}_enroll.wav')})
            vector = v.pop('vector')
            try: voice_profile_service.enroll_participant(session, p.participant_id, vector, model_id=v['model_id'], operation_id=op, display_name=name)
            finally:
                for j in range(len(vector)): vector[j] = 0.0
            id_to_name[p.participant_id] = name
        for i in range(1, 12):
            name = f'round_{i:02}'; path = ROOT / 'audio' / f'{name}.wav'
            require_public_round(path)
            source = json.loads((OUT / f'{name}_whisper.json').read_text(encoding='utf-8'))
            previous = json.loads((PRED / f'{name}_A.json').read_text(encoding='utf-8'))
            if source['audio_sha256'] != sha(path) or previous['audio_sha256'] != sha(path) or previous['config_sha256'] != sha(CONFIG) or previous['status'] != 'ok':
                raise ValueError(f'{name}: mismatched input or config')
            tr = convert(source); alignment_started = time.perf_counter()
            if i == 1:
                match_seconds = [None]
                original = processing.match_round
                async def timed_match(*args):
                    start = time.perf_counter()
                    try: return await original(*args)
                    finally: match_seconds[0] = time.perf_counter()-start
                processing.match_round = timed_match
                started = time.perf_counter()
                try:
                    result = await processing.process_round(session, name, 'Benchmark', tr, [ValidatedAudioFile(path, 'wav', path.stat().st_size)],
                        DiarizationConfig(True, 'auto', None, None, None, False, 180.0), started)
                finally: processing.match_round = original
                if result.diarization_status != 'completed' or result.matching_status != 'completed': raise RuntimeError('Fresh processing did not complete')
                annotated = result.annotated_transcript
                di_seconds = result.diarization_seconds; match_time = match_seconds[0]; pipeline_wall = time.perf_counter()-started
                # process_round exposes display-oriented unscoped labels; restore
                # the scoped form used by its annotated-transcript alignment.
                intervals = scope_intervals(result.speaker_intervals, tr.audio_segment_durations)
                mappings = [asdict(v) if hasattr(v, '__dataclass_fields__') else v for v in result.speaker_mapping]
                mode = 'fresh production processing'; align_seconds = result.alignment_seconds
            else:
                intervals = scope_intervals(previous['intervals'], tr.audio_segment_durations)
                mappings = [{'speaker_label': 'segment_01::' + m['speaker_label'], 'participant_id': m['participant_id'],
                             'display_name': m['participant_id'], 'match_status': m['match_status']} for m in previous['mapping']]
                annotated = align_transcript(session, name, tr, intervals, mappings)
                align_seconds = time.perf_counter()-alignment_started; di_seconds = match_time = pipeline_wall = None
                mode = 'reused 7.9C A prediction'
            # Separate rendering preserves dataset pseudonyms while production
            # llm_ready assigns fresh per-round aliases by first occurrence.
            def stamp(value):
                if value is None: return '--:--'
                seconds = max(0, int(value)); return f'{seconds//60:02}:{seconds%60:02}'
            lines = [f"[{stamp(u.start_time)}-{stamp(u.end_time)}] {id_to_name.get(u.participant_id, u.participant_id) or ('AMBIGUOUS' if u.attribution_status == 'AMBIGUOUS' else 'UNKNOWN')}: {u.text.strip()}" for u in annotated.utterances]
            data = {'round': name, 'audio_sha256': sha(path), 'mode': mode, 'whisper_seconds': tr.processing_time_seconds,
                    'whisper_wall_seconds': source['wall_seconds_including_first_load'], 'diarization_seconds': di_seconds,
                    'matching_seconds': match_time, 'alignment_seconds': align_seconds, 'pipeline_wall_seconds': pipeline_wall,
                    'duration_seconds': tr.audio_duration_seconds, 'intervals': intervals, 'mappings': mappings,
                    'aggregate': tr.transcript, 'structured': json.loads(structured_json(annotated)),
                    'human_readable': human_readable(annotated, authorized=True), 'benchmark_readable': '\n'.join(lines), 'llm_ready': llm_ready(annotated)}
            save(OUT / f'{name}_integrated.json', data)
            (OUT / f'{name}_aggregate.txt').write_text(tr.transcript + '\n', encoding='utf-8')
            (OUT / f'{name}_annotated.txt').write_text(data['benchmark_readable'] + '\n', encoding='utf-8')
            (OUT / f'{name}_llm_ready.txt').write_text(data['llm_ready'] + '\n', encoding='utf-8')
            print(f'{name}: {mode}, {len(annotated.utterances)} utterances', flush=True)
    finally:
        await voice_worker.shutdown()
        session_service.end_session(session)


def evaluate():
    # No reference is accessed by either preceding stage.
    from services.transcript_alignment import scope_intervals
    rows = []
    for i in range(1, 12):
        name = f'round_{i:02}'
        require_public_round(ROOT / 'audio' / f'{name}.wav')
        source = json.loads((OUT / f'{name}_whisper.json').read_text(encoding='utf-8'))
        result = json.loads((OUT / f'{name}_integrated.json').read_text(encoding='utf-8'))
        # Existing fresh results may contain process_round's display-oriented
        # labels; normalize those without changing the saved model output.
        if result['mode'] == 'fresh production processing':
            result['intervals'] = scope_intervals(result['intervals'], [result['duration_seconds']])
        ref = json.loads((ROOT / 'references' / f'{name}.json').read_text(encoding='utf-8'))
        mapping = {x['speaker_label']: x for x in result['mappings']}
        # Associate Whisper words with actual emitted utterances by exact text
        # offsets, including the production segment separator rules.
        utterance_spans = []
        cursor = 0
        for utterance in result['structured']['utterances']:
            utterance_spans.append((cursor, cursor + len(utterance['text']), utterance))
            cursor += len(utterance['text'])
        word_utterances = {}
        position = 0
        words = source['whisper']['words']
        for segment_index, segment in enumerate(source['whisper']['segments']):
            indexes = [j for j, word in enumerate(words) if word['segment_index'] == segment_index]
            if ''.join(words[j]['text'] for j in indexes).strip() != segment['text']:
                raise ValueError(f'{name}: cannot map word text to output')
            for offset, j in enumerate(indexes):
                token = words[j]['text']
                if offset == 0: token = token.lstrip()
                if offset == len(indexes)-1: token = token.rstrip()
                if offset == 0 and segment_index: token = ' ' + token
                left, right = position, position + len(token)
                hits = [u for a,b,u in utterance_spans if max(a,left) < min(b,right)]
                word_utterances[j] = hits[0] if len(hits) == 1 else None
                position = right
        if position != len(result['aggregate']): raise ValueError(f'{name}: aggregate mismatch')
        counts = {'agree': 0, 'disagree': 0, 'unattributed': 0, 'reference_ambiguous_or_missing': 0}
        turn_words = [[] for _ in ref['turns']]
        detail = []
        for word_index, word in enumerate(words):
            start, end = word['start_seconds'], word['end_seconds']
            if start is None or end is None or end <= start: counts['reference_ambiguous_or_missing'] += 1; continue
            hits = [(max(0, min(end, t['end']) - max(start, t['start'])), n, t) for n,t in enumerate(ref['turns'])]
            hits = [x for x in hits if x[0] > 0]
            utterance = word_utterances[word_index]
            attribution = utterance['attribution_status'] if utterance else 'AMBIGUOUS'
            overlap = utterance['overlapping_speech'] if utterance else False
            pid = (utterance['display_name'] or utterance['participant_id']) if utterance and utterance['match_status'] == 'MATCHED' and attribution == 'RELIABLE' else None
            if len(hits) != 1 or hits[0][0] < .5*(end-start): counts['reference_ambiguous_or_missing'] += 1; truth = None
            else:
                _, n, turn = hits[0]; truth = turn['expected_id']; turn_words[n].append(word['text'])
                if not pid: counts['unattributed'] += 1
                elif pid == truth: counts['agree'] += 1
                else: counts['disagree'] += 1
            detail.append({'text': word['text'], 'start': start, 'end': end, 'placement': truth, 'prediction': pid, 'attribution': attribution, 'overlap': overlap})
        exact = ''.join(u['text'] for u in result['structured']['utterances']) == result['aggregate']
        ref_empty = [j+1 for j,words in enumerate(turn_words) if not words]
        data = {'reference_type': ref['reference_type'], 'expected_sequence': [x['expected_id'] for x in ref['turns']],
                'word_counts': counts, 'words_by_placement': [''.join(x).strip() for x in turn_words], 'placements_without_whisper_words': ref_empty,
                'exact_text_preserved': exact, 'word_detail': detail}
        save(OUT / f'{name}_evaluation.json', data)
        rows.append({'round': name, 'group': 'original' if i <= 7 else 'paired', 'mode': result['mode'], 'duration_seconds': result['duration_seconds'],
                     'whisper_seconds': result['whisper_seconds'], 'whisper_wall_seconds': result['whisper_wall_seconds'],
                     'diarization_seconds': result['diarization_seconds'], 'matching_seconds': result['matching_seconds'],
                     'alignment_seconds': result['alignment_seconds'], 'pipeline_wall_seconds': result['pipeline_wall_seconds'],
                     'whisper_words': len(source['whisper']['words']), **counts, 'exact_text_preserved': exact,
                     'placements_without_words': ' '.join(map(str, ref_empty))})
    with (OUT / 'summary.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    print('Evaluated', len(rows), 'rounds')


def check_reference_text():
    """Use source text only when every full source waveform matches its placement."""
    import re
    import numpy as np
    import av
    source_root = BASE / 'tools/mini_librispeech/data/source/LibriSpeech/dev-clean-2'
    voices = Path.home() / 'Downloads' / 'Together-voices'
    def read_pcm(path):
        with av.open(str(path)) as container:
            frames = list(container.decode(audio=0))
        if not frames or any(f.format.name != 's16' or f.sample_rate != 16000 or f.to_ndarray().shape[0] != 1 for f in frames):
            raise ValueError(f'Unexpected PCM format: {path.name}')
        return np.concatenate([f.to_ndarray().reshape(-1) for f in frames]), 16000
    manifest = {Path(r['file']).name: r for r in csv.DictReader((voices / 'manifest.csv').open(encoding='utf-8-sig', newline='')) if r['file'].startswith('round_sources/')}
    def tokens(text): return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", text.lower())
    def edits(ref, hyp):
        prev = list(range(len(hyp)+1))
        for i, a in enumerate(ref, 1):
            cur = [i]
            for j, b in enumerate(hyp, 1): cur.append(min(cur[-1]+1, prev[j]+1, prev[j-1]+(a != b)))
            prev = cur
        return prev[-1]
    reports = []
    for i in range(1, 12):
        require_public_round(ROOT / 'audio' / f'round_{i:02}.wav')
        name=f'round_{i:02}'; ref=json.loads((ROOT/'references'/f'{name}.json').read_text(encoding='utf-8'))
        waveform, rate = read_pcm(ROOT/'audio'/f'{name}.wav')
        entries=[]
        for turn in ref['turns']:
            sid=turn['source_id']; speaker,chapter,_=sid.split('-')
            source = source_root/speaker/chapter/f'{sid}.flac'
            textfile=source_root/speaker/chapter/f'{speaker}-{chapter}.trans.txt'
            row = manifest.get(turn['source'])
            if not row or row['source_ids'] != sid or not source.is_file() or not textfile.is_file():
                entries.append({'source_id': sid, 'verified': False, 'reason': 'source, manifest, or transcript missing'}); continue
            original, original_rate=read_pcm(source)
            excerpt, excerpt_rate=read_pcm(voices/'round_sources'/turn['source'])
            begin=round(turn['start']*rate); end=round(turn['end']*rate)
            matches_source=rate == original_rate == excerpt_rate == 16000 and np.array_equal(original, excerpt)
            overlap = any(other is not turn and max(turn['start'], other['start']) < min(turn['end'], other['end']) for other in ref['turns'])
            placed = waveform[begin:end].astype(np.float64)
            expected = excerpt.astype(np.float64)
            gain, max_residual = None, None
            if len(placed) == len(expected) and np.dot(expected, expected) > 0:
                gain = float(np.dot(placed, expected) / np.dot(expected, expected))
                max_residual = float(np.max(np.abs(placed - gain * expected)))
            # Constant gain and int16 quantization preserve all source content.
            matches_placement = not overlap and gain is not None and 0.0 < gain <= 1.01 and max_residual <= 2.0
            reference_text=next((line.split(' ',1)[1].strip() for line in textfile.read_text(encoding='utf-8').splitlines() if line.startswith(sid+' ')), None)
            valid=bool(matches_source and matches_placement and reference_text)
            entries.append({'source_id': sid, 'verified': valid, 'full_source_matches_excerpt': bool(matches_source),
                            'placement_matches_excerpt': bool(matches_placement), 'placement_gain': gain, 'max_sample_residual': max_residual,
                            'placement_overlaps_another': overlap, 'reference_text_available': bool(reference_text),
                            'text': reference_text if valid else None})
        result={'round': name, 'sources': entries, 'exact_reference_available': all(x['verified'] for x in entries)}
        if result['exact_reference_available']:
            reference=' '.join(x['text'] for x in entries)
            hypothesis=json.loads((OUT/f'{name}_integrated.json').read_text(encoding='utf-8'))['aggregate']
            rt, ht=tokens(reference),tokens(hypothesis)
            result.update({'reference_text': reference, 'reference_words': len(rt), 'edit_distance': edits(rt,ht), 'wer': edits(rt,ht)/len(rt) if rt else None,
                           'normalization': 'lowercase; alphanumeric and apostrophes; no number expansion'})
        save(OUT/f'{name}_reference_check.json',result)
        reports.append({'round':name,'usable':result['exact_reference_available'], 'sources':len(entries), 'verified':sum(x['verified'] for x in entries),
                        'reference_words':result.get('reference_words'), 'edit_distance':result.get('edit_distance'), 'wer':result.get('wer')})
    save(OUT/'reference_summary.json',reports)
    summary = OUT/'summary.csv'
    if summary.is_file():
        with summary.open(encoding='utf-8', newline='') as f: rows = list(csv.DictReader(f))
        by_round = {r['round']: r for r in reports}
        for row in rows:
            r = by_round[row['round']]
            row.update({'reference_verified': r['usable'], 'reference_words': r['reference_words'], 'edit_distance': r['edit_distance'], 'wer': r['wer']})
        with summary.open('w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    print(json.dumps(reports))


def write_report():
    with (OUT/'summary.csv').open(encoding='utf-8', newline='') as f: rows=list(csv.DictReader(f))
    lines = ['# Step 7.9D — Participant-annotated transcription evaluation', '',
        '## Outcome and scope', '',
        'All 11 public benchmark rounds were transcribed with real local tiny.en CPU/int8 and word timestamps. Round 01 used fresh production `process_round` diarization, session-profile matching and annotated-transcript processing. Rounds 02–11 reused hash-verified automatic-mode Step 7.9C predictions and ran production alignment and formatting. P01–P04 were enrolled once in a benchmark session; P05 remained unenrolled. Reused predictions are not new diarization or matching runs. No reference was read during inference. The benchmark used process-local matching settings from the frozen policy (0.40 similarity, 0.10 margin, 1 second); no active application configuration was changed.', '',
        '**Readiness for 7.9E: READY WITH LIMITATIONS** for a controlled research step, not deployment. Round 08 loses participant attribution during overlap; round 10 emits a wrong participant for words in the brief P03 placement. This small audiobook dataset cannot establish general performance for families, children, spontaneous speech, noise or tablet microphones.', '',
        '## Reference validation and measures', '',
        'Local LibriSpeech source texts and FLACs were found in `tools/mini_librispeech/data/source`. Each full source FLAC was compared sample-for-sample to its `Together-voices/round_sources` WAV. Each round placement was checked against the source waveform for full length, no reference placement overlap, and a constant gain with at most two int16 units of residual. Nine rounds passed. Round 08 has overlapping placements, and round 10 truncates the P03 source to one second, so neither has a reliable complete reference. A complete source transcript was not assumed to describe that truncated prefix.', '',
        'WER is Levenshtein word edit distance / reference word count after lowercasing and tokenizing alphanumerics and apostrophes; numbers are not expanded, so normalization differences such as digits versus written words can inflate WER. This is aggregate WER, not speaker-attributed WER. Original rounds 01–07: **15/345 = 4.35%**. Paired rounds 09 and 11 only: **8/136 = 5.88%**; these reuse source material and are not independent. Round 08 and round 10 WER is unavailable.', '',
        'Attribution comparison is a placement-based proxy: each timestamped Whisper word is linked by exact text offset to the actual emitted utterance, then compared with a single reference clip placement overlapping at least half the word time. Words with invalid times, overlapping reference placements, or no sufficiently overlapping placement are excluded. `Agree` and `wrong` mean identity agreement or disagreement with the single placement; `unassigned` means the emitted output has no confirmed participant, including correctly anonymous P05 content. These counts do not verify the lexical correctness of a word and are not formal speaker-attributed WER. Original rounds: **266 agree, 0 wrong, 75 unassigned, 4 excluded**, 345 Whisper word entries; identity-assignment coverage **266/341 = 78.0%** of entries with a usable placement. Paired rounds: **228 agree, 3 wrong, 21 unassigned, 13 excluded**, 265 entries; coverage **231/252 = 91.7%**. Word timestamps and placement intervals are approximate and include silence; denominators are not ground-truth speech-word counts.', '',
        'For every round, concatenating structured utterance text reproduced the aggregate Whisper text exactly. That checks for duplication or loss in the formatting stage, not whether Whisper omitted or hallucinated speech. All reference placements had at least one timestamped Whisper word, but that does not rule out missing words.', '',
        '## Round summary', '',
        '| Round | Group | Expected sequence | Identified dataset IDs | Whisper words | Agree / wrong / unassigned / excluded | WER edits / reference words | Whisper seconds |',
        '| --- | --- | --- | --- | ---: | --- | --- | ---: |']
    for row in rows:
        name=row['round']; integrated=json.loads((OUT/f'{name}_integrated.json').read_text(encoding='utf-8'))
        ev=json.loads((OUT/f'{name}_evaluation.json').read_text(encoding='utf-8'))
        identified=sorted({u['display_name'] for u in integrated['structured']['utterances'] if u.get('participant_id') and u.get('display_name')})
        wer=f"{row['edit_distance']}/{row['reference_words']} ({float(row['wer'])*100:.1f}%)" if row['wer'] else 'unavailable'
        lines.append(f"| {name} | {row['group']} | {' '.join(ev['expected_sequence'])} | {', '.join(identified) or 'none'} | {row['whisper_words']} | {row['agree']} / {row['disagree']} / {row['unattributed']} / {row['reference_ambiguous_or_missing']} | {wer} | {float(row['whisper_seconds']):.3f} |")
    lines += ['', '## Round 08 — overlap', '',
        'The reference placements overlap from 4.44 to 6.44 seconds; these are clip bounds, not manually verified simultaneous speech boundaries. Whisper produced both speakers’ apparent material in a single sequence, but without verified overlap text we cannot determine exactly what it omitted or confused. The reused diarization intervals overlap. The production matching worker excludes an entire detected interval if any part overlaps another speaker, so the P02-associated cluster had zero clean seconds and was rejected as insufficient. The final output marks several words AMBIGUOUS and leaves much of the P02 placement UNKNOWN. In this round, 19/73 word entries were unassigned against a single placement and 10/73 had overlapping, invalid or missing placement evidence. A future experiment could subtract just the overlapping portions, preserving non-overlapping fragments; the baseline was not changed here.', '',
        '## Round 10 — one-second response', '',
        'The P03 clip placement is 13.205–14.205 seconds. Whisper emitted “If the bits of things...” around that boundary; the exact clipped source text is unverified. Automatic diarization found two anonymous speakers, not a separate P03. The actual annotated output assigns “If the bits” to P02 and marks “of” and “things...” AMBIGUOUS around the boundary. Of Whisper word entries with a unique placement, three disagree with the P03 placement, and one is unassigned; one boundary word lacks a unique placement. The failure begins with diarization merging the brief voice into another cluster; alignment can mark a boundary ambiguous when multiple diarization intervals intersect a word, but it does not correct words wholly inside the wrong cluster.', '',
        '## Performance', '',
        'Whisper service-reported processing totaled 12.891 seconds for rounds 01–07 and 7.455 seconds for paired rounds 08–11. The existing loopback service had the model loaded before measurement; its elapsed request times are in the CSV. For fresh round 01, Whisper request wall time was 2.166 seconds, the production diarization worker reported 29.554 seconds, matching including worker startup took 15.131 seconds, legacy word-alignment timing was 0.00077 seconds, and the full `process_round` wall time was 58.887 seconds. The sum of the separately observed Whisper request and `process_round` wall times is 61.053 seconds for 25.965 seconds of audio (RTF 2.35); enrollment and initial service startup are excluded. The wall total includes worker startup/IPC and must not be added again to its components. Annotated-formatter time was not separately instrumented in the fresh run.', '',
        'For rounds 02–11, diarization and matching were reused, so no current inference time or integrated RTF is claimed. Their earlier combined 7.9C runtime is available in the 7.9C CSV but is not cached-load time. Per-round reused alignment timing is in this CSV. Peak memory was not measured during this run; the 7.9C process reported a cumulative 762.5 MiB peak, which must not be presented as this run’s memory. A standalone Whisper model load was initially blocked by the normal 1 GiB free-memory guard (0.75 GiB available); the already-running local service avoided loading a second model.', '',
        '## Output and follow-up', '',
        'The aggregate, timestamped participant-annotated, production human-readable (in JSON), structured (in JSON), and exact production LLM-ready outputs are stored per round in `phase_7_9d_output`. The timestamped benchmark view uses dataset pseudonyms P01–P04; production `llm_ready` creates new P01/P02 aliases in order of first appearance in each round, so those labels do not necessarily correspond to dataset IDs across rounds. Text itself can still identify a speaker. No benchmark transcript is added to the live app.', '',
        'Recommended future work: test overlap subtraction with clean-piece safeguards; improve brief-turn detection and conservative boundary attribution; validate time-aligned references manually; evaluate unknown speakers and diverse real speech; and measure fresh integrated runtime and memory per stage. Do not change thresholds based on these results.', '',
        '## Actual aggregate and annotated transcripts', '',
        'These are model outputs, not reference transcripts. `UNKNOWN` is an unconfirmed identity and `AMBIGUOUS` denotes overlapping or conflicting diarization attribution; missing timestamps are shown as `--:--`.', '']
    for row in rows:
        name=row['round']; integrated=json.loads((OUT/f'{name}_integrated.json').read_text(encoding='utf-8'))
        ev=json.loads((OUT/f'{name}_evaluation.json').read_text(encoding='utf-8'))
        lines += [f'### {name}', '', f"Expected sequence: {' → '.join(ev['expected_sequence'])}. Mode: {integrated['mode']}.", '',
                  '**Aggregate Whisper**', '', integrated['aggregate'], '', '**Participant-annotated**', '', '```text', integrated['benchmark_readable'], '```', '']
    (BASE/'PHASE_7_9D_TRANSCRIPTION_REPORT.md').write_text('\n'.join(lines), encoding='utf-8')
    print('Report written')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('stage', choices=['transcribe', 'transcribe-service', 'integrate', 'evaluate', 'check-reference-text', 'report']); args = parser.parse_args()
    if args.stage in ('integrate', 'evaluate') and not CONFIG.is_file():
        raise SystemExit('Original frozen configuration is missing; provide the original artifact, not the example.')
    if args.stage == 'transcribe': transcribe()
    elif args.stage == 'transcribe-service': asyncio.run(transcribe_service())
    elif args.stage == 'integrate': asyncio.run(integrate())
    elif args.stage == 'evaluate': evaluate()
    elif args.stage == 'check-reference-text': check_reference_text()
    else: write_report()
