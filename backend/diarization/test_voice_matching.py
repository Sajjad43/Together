"""Deterministic numerical tests; these are not voice-identification accuracy tests."""
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from diarization.voice_matching import (Embedding, MatchingPolicy, UNKNOWN, annotate_transcript,
    extract_segments, flag_mixed_clusters, match_segments, match_session_speakers, match_speakers)

SESSION = 'session-a'
MODEL = 'test-model'
PREPROCESS = 'test-preprocessing'
POLICY = MatchingPolicy(True, 'cluster', .8, .15, 1.0)


def voice(vector, *, session=SESSION, model=MODEL, preprocessing=PREPROCESS, seconds=3):
    return Embedding(np.array(vector, dtype=float), model, preprocessing, session, seconds)


def profiles():
    return {'P1': voice([1, 0, 0]), 'P2': voice([0, 1, 0]), 'P3': voice([0, 0, 1])}


class VoiceMatchingTests(unittest.TestCase):
    def test_three_two_and_one_speakers_and_silent_enrollees(self):
        for count in (1, 2, 3):
            speakers = {f'S{i}': value for i, value in enumerate(profiles().values()) if i < count}
            result = match_speakers(SESSION, speakers, profiles(), POLICY)
            self.assertEqual([x.participant_id for x in result['matches'].values()], list(profiles())[:count])
            self.assertEqual(len(result['matrix']), count)

    def test_unenrolled_speaker_and_similar_voices(self):
        result = match_speakers(SESSION, {'unknown': voice([-1, -1, -1]), 'similar': voice([1, 1, 0])}, profiles(), MatchingPolicy(True, 'cluster', .6, .15, 1.0))
        self.assertEqual(result['matches']['unknown'].participant_id, UNKNOWN)
        self.assertEqual(result['matches']['similar'].reason, 'ambiguous_margin')
        self.assertEqual(result['matches']['similar'].margin, 0)

    def test_disabled_uncalibrated_short_silence_and_empty_profiles(self):
        for policy, embedding, candidates, reason in [
            (MatchingPolicy(), voice([1, 0, 0]), profiles(), 'matching_disabled'),
            (MatchingPolicy(enabled=True), voice([1, 0, 0]), profiles(), 'thresholds_unavailable'),
            (POLICY, voice([1, 0, 0], seconds=.5), profiles(), 'insufficient_speech'),
            (POLICY, voice([1, 0, 0], seconds=0), profiles(), 'no_usable_speech'),
            (POLICY, voice([1, 0, 0]), {}, 'no_enrolled_profiles')]:
            match = match_speakers(SESSION, {'S': embedding}, candidates, policy)['matches']['S']
            self.assertEqual((match.participant_id, match.reason), (UNKNOWN, reason))

    def test_single_candidate_has_no_fabricated_margin(self):
        result = match_speakers(SESSION, {'S': voice([1, 0, 0])}, {'P1': profiles()['P1']}, POLICY)['matches']['S']
        self.assertEqual(result.reason, 'no_second_candidate')
        self.assertIsNone(result.second_score)
        self.assertIsNone(result.margin)

    def test_invalid_vectors_model_preprocessing_and_session(self):
        for invalid in [voice([0, 0, 0]), voice([math.nan, 0, 0]), voice([math.inf, 0, 0]),
                        voice([1, 0]), voice([1, 0, 0], model='other'),
                        voice([1, 0, 0], preprocessing='other'), voice([1, 0, 0], preprocessing=''),
                        voice([1, 0, 0], session='other')]:
            with self.subTest(invalid=repr(invalid)), self.assertRaises(ValueError):
                match_speakers(SESSION, {'S': invalid}, profiles(), POLICY)
        self.assertNotIn('1.', repr(voice([1, 0, 0])))

    def test_split_cluster_round_label_change_and_mixed_cluster(self):
        first = match_speakers(SESSION, {'A': voice([1, 0, 0]), 'B': voice([1, 0, 0])}, profiles(), POLICY)['matches']
        self.assertEqual([m.participant_id for m in first.values()], ['P1', 'P1'])
        later = match_speakers(SESSION, {'C': voice([1, 0, 0])}, profiles(), POLICY)['matches']
        self.assertEqual(later['C'].participant_id, 'P1')
        other = match_speakers(SESSION, {'A': voice([0, 1, 0])}, profiles(), POLICY)['matches']['A']
        mixed = flag_mixed_clusters(first, [first['A'], other])
        self.assertEqual(mixed['A'].participant_id, UNKNOWN)
        self.assertTrue(mixed['A'].potentially_mixed)
        self.assertEqual(mixed['B'].participant_id, 'P1')

    def test_turns_preserve_text_and_separate_uncertainty(self):
        match = match_speakers(SESSION, {'S': voice([1, 0, 0])}, profiles(), POLICY)['matches']
        turns = [{'speaker': 'S', 'start': 0, 'end': 1, 'text': 'Hello!', 'uncertain': True},
                 {'speaker': 'UNKNOWN', 'start': 1, 'end': 2, 'text': ' Yes.', 'uncertain': False}]
        result = annotate_transcript('Hello! Yes.', turns, match)
        self.assertEqual(result['aggregate_transcript'], 'Hello! Yes.')
        self.assertEqual(''.join(t['text'] for t in result['turns']), 'Hello! Yes.')
        self.assertTrue(result['turns'][0]['alignment_uncertain'])
        self.assertFalse(result['turns'][0]['matching_uncertain'])
        self.assertEqual(result['turns'][1]['participant_id'], UNKNOWN)

    def test_segment_extraction_skips_overlap_short_and_silence(self):
        extractor = SimpleNamespace(extract_interval=lambda *args: SimpleNamespace(vector=np.array([1, 0, 0]), model_id=MODEL))
        intervals = [{'speaker': 'A', 'start': 0., 'end': 2.}, {'speaker': 'B', 'start': 1., 'end': 3.},
                     {'speaker': 'A', 'start': 4., 'end': 4.2}, {'speaker': 'A', 'start': 5., 'end': 7.}]
        with patch('diarization.voice_embedding.prepare_waveform', return_value=np.ones(16000)):
            segments = extract_segments('unused', intervals, extractor, session_id=SESSION, preprocessing_id=PREPROCESS, min_seconds=1)
        self.assertEqual([s['reason'] for s in segments], ['overlap', 'overlap', 'short', None])
        self.assertIsNotNone(segments[-1]['embedding'])
        results = match_segments(SESSION, segments, profiles(), POLICY)
        self.assertIsNone(results[0]['match'])
        self.assertEqual(results[-1]['match'].participant_id, 'P1')
        self.assertEqual(results[-1]['match'].strategy, 'segment')

    def test_revoked_and_cross_session_profiles_are_not_used(self):
        import threading
        profile = SimpleNamespace(session_id=SESSION, status='REVOKED', model_id=MODEL,
                                  embedding_view=lambda: [1., 0., 0.])
        session = SimpleNamespace(voice_profiles={'P1': profile})
        service = SimpleNamespace(_sessions=SimpleNamespace(_lock=threading.Lock(), _get_active_session=lambda sid: session))
        result = match_session_speakers(service, SESSION, {'S': voice([1, 0, 0])}, POLICY, preprocessing_by_participant={'P1': PREPROCESS})
        self.assertEqual(result['matches']['S'].reason, 'no_enrolled_profiles')
        profile.status, profile.session_id = 'ENROLLED', 'another-session'
        with self.assertRaises(ValueError):
            match_session_speakers(service, SESSION, {'S': voice([1, 0, 0])}, POLICY, preprocessing_by_participant={'P1': PREPROCESS})


if __name__ == '__main__':
    unittest.main()
