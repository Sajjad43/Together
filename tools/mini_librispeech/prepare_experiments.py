"""Prepare reproducible, local-only speech experiments from verified SLR31 audio."""
from __future__ import annotations
import argparse
import hashlib
import json
import random
import re
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / 'backend'
sys.path.insert(0, str(BACKEND))
DATA = Path(__file__).resolve().parent / 'data'
SOURCE = DATA / 'source/LibriSpeech/dev-clean-2'
OUTPUT = DATA / 'prepared'
SAMPLE_RATE = 16000


def clip_duration(path):
    import av
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        if stream.duration is not None and stream.time_base is not None:
            return float(stream.duration * stream.time_base)
        if container.duration is not None:
            return container.duration / 1_000_000
    raise ValueError('Could not determine a source duration.')


def select_speakers(source, seed):
    rng = random.Random(seed)
    candidates = []
    for speaker in sorted(source.iterdir()):
        if not speaker.is_dir():
            continue
        chapters = []
        for chapter in sorted(speaker.iterdir()):
            files = sorted(chapter.glob('*.flac'))
            if files:
                chapters.append(files)
        if len(chapters) >= 2 and sum(map(len, chapters)) >= 48:
            candidates.append((speaker, chapters))
    # Prefer speakers with more chapters and source recordings; tie-break with seed.
    rng.shuffle(candidates)
    candidates.sort(key=lambda item: (-len(item[1]), -sum(map(len, item[1]))))
    if len(candidates) < 5:
        raise ValueError('Fewer than five speakers have enough independent utterances and chapters.')
    selected = {}
    for index, (speaker, chapters) in enumerate(candidates[:5], 1):
        chapters.sort(key=len, reverse=True)
        for chapter in chapters:
            rng.shuffle(chapter)
        # Keep conversation in a separate chapter; calibration/evaluation share
        # a chapter when there are too few chapters, but never share clips.
        conversation = chapters[-1]
        remaining = [path for chapter in chapters[:-1] for path in chapter]
        if len(chapters) >= 3:
            enroll_pool = chapters[0]
            calibration_pool = [p for chapter in chapters[1:-1] for p in chapter]
        else:
            enroll_pool = remaining
            calibration_pool = remaining
        enroll = []
        while enroll_pool and sum(item['duration'] for item in enroll) < 21:
            path = enroll_pool.pop()
            enroll.append({'path': path.relative_to(source).as_posix(), 'source_id': path.stem, 'chapter': path.parent.name, 'duration': clip_duration(path)})
        if sum(item['duration'] for item in enroll) < 20 or len(calibration_pool) < 4 or len(conversation) < 13:
            raise ValueError('A selected speaker has insufficient material for independent splits.')
        def entries(paths):
            return [{'path': p.relative_to(source).as_posix(), 'source_id': p.stem, 'chapter': p.parent.name, 'duration': clip_duration(p)} for p in paths]
        midpoint = len(calibration_pool) // 2
        selected[f'P{index:02d}'] = {'source_speaker_id': speaker.name, 'enrollment': enroll,
            'calibration': entries(calibration_pool[:midpoint]), 'evaluation': entries(calibration_pool[midpoint:]),
            'conversation': entries(conversation)}
    validate_splits(selected, source)
    return selected


def validate_splits(selected, source=None):
    seen, hashes = {}, {}
    for participant, groups in selected.items():
        for split in ('enrollment', 'calibration', 'evaluation', 'conversation'):
            for item in groups[split]:
                source_id = item['source_id']
                if source_id in seen:
                    raise ValueError('Source utterance appears in multiple split assignments.')
                seen[source_id] = (participant, split)
                if source is not None:
                    with (source / item['path']).open('rb') as stream:
                        digest = hashlib.file_digest(stream, 'sha256').digest()
                    if digest in hashes:
                        raise ValueError('Byte-identical source audio appears more than once.')
                    hashes[digest] = (participant, split)


def decode(path):
    from diarization.test_diarization import decode_audio
    return decode_audio(path).numpy().reshape(-1)


def write_wave(path, samples):
    import numpy as np
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.clip(samples, -1, 1)
    pcm = (data * 32767).astype('<i2').tobytes()
    with wave.open(str(path), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(SAMPLE_RATE); output.writeframes(pcm)


def enrollment_samples(selected, source, output):
    import numpy as np
    for person, groups in selected.items():
        samples = np.concatenate([decode(source / item['path']) for item in groups['enrollment']])
        if len(samples) < 20 * SAMPLE_RATE:
            raise ValueError('Decoded enrollment source is shorter than expected.')
        for seconds in (5, 10, 15, 20):
            write_wave(output / 'enrollment' / f'{person}_{seconds}s.wav', samples[:seconds*SAMPLE_RATE])


def independent_samples(selected, source, output):
    """Copy two independently recorded clips per person/split into mono WAVs."""
    references = []
    for person, groups in selected.items():
        for split in ('calibration', 'evaluation'):
            for number, item in enumerate(groups[split][:2], 1):
                path = Path(split) / f'{person}_{split}_{number:02}.wav'
                samples = decode(source / item['path'])
                write_wave(output / path, samples)
                references.append({'participant_id': person, 'split': split, 'path': path.as_posix(),
                                   'source_recording_id': item['source_id'], 'duration_seconds': len(samples)/SAMPLE_RATE,
                                   'speech_intervals': None, 'speech_boundary_status': 'not_annotated'})
    (output / 'sample_index.json').write_text(json.dumps(references, indent=2), encoding='utf-8')


SCENARIOS = {
    '01_two_speakers': ['P01', 'P02'],
    '02_three_speakers': ['P01', 'P02', 'P03'],
    '03_four_speakers': ['P01', 'P02', 'P03', 'P04'],
    '04_five_speakers': ['P01', 'P02', 'P03', 'P04', 'P05'],
    '05_silent_enrolled': ['P01', 'P02', 'P03'],
    '06_dominant': ['P01', 'P02', 'P01', 'P03', 'P01'],
    '07_short_turns': ['P01', 'P02', 'P03'],
    '08_overlap': ['P01', 'P02', 'P03'],
    '09_unenrolled': ['P01', 'P02', 'P05'],
    '10_volumes': ['P01', 'P02', 'P03'],
    '11_round_1': ['P01', 'P02', 'P03'],
    '11_round_2': ['P01', 'P02', 'P03'],
}


def make_conversations(selected, source, output, silence):
    import numpy as np
    if silence < 0 or silence > 10:
        raise ValueError('Silence must be between 0 and 10 seconds.')
    pools = {person: list(groups['conversation']) for person, groups in selected.items()}
    for name, turns in SCENARIOS.items():
        segments = []
        cursor = 0
        dominant_cap = None
        mix = np.zeros(0, dtype=np.float32)
        for index, person in enumerate(turns):
            if not pools[person]:
                raise ValueError('Not enough independent conversation clips for all scenarios.')
            clip = pools[person].pop()
            samples = decode(source / clip['path'])
            if name == '06_dominant':
                if person == 'P01' and dominant_cap is None:
                    dominant_cap = len(samples)
                elif person != 'P01' and dominant_cap is not None:
                    samples = samples[:dominant_cap]
            if name == '07_short_turns':
                samples = samples[:SAMPLE_RATE]
            if name == '10_volumes':
                samples = samples * (0.35, 0.65, 1.0)[index]
            if name == '08_overlap' and index == 1:
                cursor = max(0, cursor - int(.8 * SAMPLE_RATE))
            end = cursor + len(samples)
            if end > len(mix):
                mix = np.pad(mix, (0, end-len(mix)))
            mix[cursor:end] += samples
            segments.append({'speaker_id': person, 'clip_start_seconds': cursor / SAMPLE_RATE,
                             'clip_end_seconds': end / SAMPLE_RATE, 'source_recording_id': clip['source_id'],
                             'source_clip_start_seconds': 0, 'source_clip_end_seconds': len(samples) / SAMPLE_RATE,
                             'speech_intervals': None, 'speech_boundary_status': 'not_annotated'})
            cursor = end + round(silence * SAMPLE_RATE)
        peak = float(np.max(np.abs(mix))) if len(mix) else 0
        gain = 0.99 / peak if peak > .99 else 1.0
        mix *= gain
        boundaries = sorted({t for seg in segments for t in (seg['clip_start_seconds'], seg['clip_end_seconds'])})
        active = []
        for start, end in zip(boundaries, boundaries[1:]):
            speakers = sorted({seg['speaker_id'] for seg in segments if seg['clip_start_seconds'] < end and seg['clip_end_seconds'] > start})
            if speakers:
                active.append({'start': start, 'end': end, 'speaker_ids': speakers, 'active_speakers': len(speakers), 'overlap': len(speakers) > 1})
        reference = {'recording_id': name, 'actual_speaker_ids': sorted(set(turns)),
                     'number_of_distinct_speakers': len(set(turns)), 'source_clips': segments,
                     'clip_activity': active, 'overlap_intervals': [item for item in active if item['overlap']],
                     'boundary_note': 'Clip activity is known; actual speech/silence within clips is not annotated.',
                     'enrolled_speakers': ['P01', 'P02', 'P03', 'P04'], 'normalization_gain': gain}
        write_wave(output / 'conversations' / f'{name}.wav', mix)
        (output / 'conversations' / f'{name}.json').write_text(json.dumps(reference, indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--silence', type=float, default=.5)
    parser.add_argument('--output-name', default='prepared', help='New output directory name under data/')
    args = parser.parse_args()
    if not SOURCE.is_dir():
        parser.error('Download and verify the dataset first.')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.output_name) or args.output_name in ('source', 'dev-clean-2'):
        parser.error('Output name must be a new simple directory name under data/.')
    output = DATA / args.output_name
    if output.exists() and any(output.iterdir()):
        parser.error('Prepared output already exists; choose a fresh workspace rather than overwrite it.')
    output.mkdir(parents=True, exist_ok=True)
    selected = select_speakers(SOURCE, args.seed)
    manifest = {'seed': args.seed, 'silence_seconds': args.silence, 'speakers': selected,
                'note': 'Split chapter separation is partial; audio is read speech and utterance boundaries are not speech boundaries.'}
    (output / 'selection.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    enrollment_samples(selected, SOURCE, output)
    independent_samples(selected, SOURCE, output)
    make_conversations(selected, SOURCE, output, args.silence)
    for person, groups in selected.items():
        print(person, ', '.join(f'{split}={len(groups[split])}' for split in ('enrollment', 'calibration', 'evaluation', 'conversation')))
    print('Created 20 enrollment samples and 12 independently sourced conversation scenarios.')
    print('Clip boundaries are not verified speech boundaries; use manually reviewed speech references for DER.')


if __name__ == '__main__':
    main()
