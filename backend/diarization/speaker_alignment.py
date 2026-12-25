"""Pure in-memory alignment on a shared active-recording timeline.

Word dictionaries use text, start_seconds, end_seconds and source_segment_index
(one-based). Intervals use speaker, start and end. Boundaries are cumulative
segment ends. Thresholds are heuristics, not calibrated confidence scores.
"""
from collections import Counter, defaultdict


def _union_length(intervals):
    end = None
    total = 0.0
    for start, stop in sorted(intervals):
        if end is None or start > end:
            total += stop - start
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total


def align_words(words, intervals, boundaries, aggregate_transcript='', *, silence_threshold=1.0, min_overlap_ratio=0.5, ambiguity_margin=0.2):
    if silence_threshold < 0 or not 0 <= min_overlap_ratio <= 1 or not 0 <= ambiguity_margin <= 1:
        raise ValueError('Invalid alignment thresholds')
    if any(end <= 0 or (i and end <= boundaries[i - 1]) for i, end in enumerate(boundaries)):
        raise ValueError('Recording boundaries must be positive and strictly increasing')
    by_speaker = defaultdict(list)
    for item in intervals:
        if item['end'] > item['start']:
            by_speaker[item['speaker']].append((item['start'], item['end']))
    overlaps = []
    labels = sorted(by_speaker)
    for index, speaker in enumerate(labels):
        for other in labels[index + 1:]:
            for start, end in by_speaker[speaker]:
                for other_start, other_end in by_speaker[other]:
                    a, b = max(start, other_start), min(end, other_end)
                    if a < b:
                        overlaps.append({'start': a, 'end': b, 'speakers': [speaker, other]})
    aligned = []
    for word in words:
        start, end = word.get('start_seconds'), word.get('end_seconds')
        source = word.get('source_segment_index')
        valid = start is not None and end is not None and end > start
        if valid and source is not None:
            valid = 1 <= source <= len(boundaries) and start >= (boundaries[source - 2] if source > 1 else 0) - 1e-6 and end <= boundaries[source - 1] + 1e-6
        scores = {}
        if valid:
            for speaker, ranges in by_speaker.items():
                clips = [(max(start, a), min(end, b)) for a, b in ranges if max(start, a) < min(end, b)]
                scores[speaker] = _union_length(clips)
        ranked = sorted(((score, speaker) for speaker, score in scores.items() if score > 0), reverse=True)
        best = ranked[0][0] if ranked else 0.0
        second = ranked[1][0] if len(ranked) > 1 else 0.0
        ambiguous = len(ranked) > 1 and (best - second) / (end - start) < ambiguity_margin
        reliable = bool(valid and ranked and best / (end - start) >= min_overlap_ratio and not ambiguous)
        overlapping = bool(valid and any(max(start, o['start']) < min(end, o['end']) for o in overlaps))
        aligned.append({**word, 'speaker': ranked[0][1] if reliable else 'UNKNOWN', 'ambiguous': ambiguous, 'overlapping_speech': overlapping, 'uncertain': not reliable or overlapping})
    turns = []
    for word in aligned:
        start, end = word.get('start_seconds'), word.get('end_seconds')
        prev = turns[-1] if turns else None
        split = not prev or prev['speaker'] != word['speaker'] or prev['source_segment_index'] != word.get('source_segment_index') or start is None or end is None or prev['end'] is None or start - prev['end'] > silence_threshold
        if split:
            turns.append({'speaker': word['speaker'], 'start': start, 'end': end, 'source_segment_index': word.get('source_segment_index'), 'text': word['text'], 'word_count': 1, 'uncertain': word['uncertain']})
        else:
            prev['text'] += word['text']
            prev['end'] = max(prev['end'], end)
            prev['word_count'] += 1
            prev['uncertain'] |= word['uncertain']
    for turn in turns:
        turn['duration'] = turn['end'] - turn['start'] if turn['start'] is not None and turn['end'] is not None else None
    counts = Counter(w['speaker'] for w in aligned)
    return {'aggregate_transcript': aggregate_transcript, 'words': aligned, 'turns': turns,
            'speaker_annotated_transcript': [{'speaker': t['speaker'], 'text': t['text'], 'uncertain': t['uncertain']} for t in turns],
            'detected_speakers': len(labels), 'speaking_duration_per_speaker': {s: _union_length(v) for s, v in by_speaker.items()},
            'word_count_per_speaker': dict(counts), 'unassigned_word_count': counts['UNKNOWN'],
            'ambiguous_word_count': sum(w['ambiguous'] for w in aligned), 'overlapping_speech_intervals': overlaps}
