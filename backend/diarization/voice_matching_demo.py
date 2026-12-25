"""Synthetic, development-only diagnostic; no recordings or vectors are saved."""
import time

import numpy as np
import psutil

from diarization.voice_matching import Embedding, MatchingPolicy, UNKNOWN, annotate_transcript, match_speakers


def main():
    def embedding(vector):
        return Embedding(np.asarray(vector), 'synthetic-model', 'synthetic-preprocessing', 'demo', 3)

    profiles = {'P1': embedding([1., 0., 0.]), 'P2': embedding([0., 1., 0.]), 'P3': embedding([0., 0., 1.])}
    speakers = {'S1': embedding([1., .1, 0.]), 'S2': embedding([0., 1., .1]), 'S3': embedding([-1., -1., -1.])}
    # These are deliberately artificial test values, not calibrated thresholds.
    policy = MatchingPolicy(True, 'cluster', .8, .15, 1.)
    start = time.perf_counter()
    result = match_speakers('demo', speakers, profiles, policy)
    elapsed = time.perf_counter() - start
    turns = [{'speaker': 'S1', 'start': 0, 'end': 2, 'text': 'We went outside.', 'uncertain': False},
             {'speaker': 'S2', 'start': 2, 'end': 4, 'text': ' It was fun.', 'uncertain': False},
             {'speaker': 'S3', 'start': 4, 'end': 5, 'text': ' I agree.', 'uncertain': True}]
    annotated = annotate_transcript('We went outside. It was fun. I agree.', turns, result['matches'])
    print('SYNTHETIC diagnostic: no real voices or measured identification accuracy')
    print('Scores are cosine similarities, not probabilities. Thresholds are test values only.')
    print('Speaker  ' + '  '.join(f'{p:>8}' for p in profiles) + '   best (score) second (score) margin decision')
    for speaker, scores in result['matrix'].items():
        match = result['matches'][speaker]
        print(f"{speaker:<8} " + '  '.join(f'{scores[p]:8.3f}' for p in profiles) +
              f'   {match.best_participant_id} ({match.best_score:.3f}) {match.second_participant_id} ({match.second_score:.3f}) {match.margin:.3f} {match.participant_id} ({match.reason})')
    print('Speaker-annotated / participant-annotated fictional transcript:')
    for turn in annotated['turns']:
        print(f"{turn['anonymous_speaker_id']} / {turn['participant_id']} [{turn['start']}-{turn['end']}]: {turn['text']}")
    print('Unknown:', sum(m.participant_id == UNKNOWN for m in result['matches'].values()))
    print('Ambiguous:', sum(m.reason == 'ambiguous_margin' for m in result['matches'].values()))
    print('Potentially mixed:', sum(m.potentially_mixed for m in result['matches'].values()))
    print(f'Matching and similarity time: {elapsed * 1000:.3f} ms')
    info = psutil.Process().memory_info()
    print(f"Peak process working set: {getattr(info, 'peak_wset', info.rss) / 1024**2:.1f} MiB")
    print('Embedding extraction and real segment-versus-cluster latency: not measured by this synthetic demo.')


if __name__ == '__main__':
    main()
