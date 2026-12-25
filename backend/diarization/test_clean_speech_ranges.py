"""Synthetic interval checks; no model inference or recorded speech."""
import unittest
from unittest.mock import patch
import numpy as np

from diarization.voice_worker import dispatch, subtract_overlap_ranges


class CleanSpeechRangeTests(unittest.TestCase):
    def test_partial_multiple_overlaps_and_same_speaker_deduplication(self):
        intervals = [{'speaker': 'A', 'start': 0., 'end': 5.}, {'speaker': 'A', 'start': 1., 'end': 4.},
                     {'speaker': 'B', 'start': 1., 'end': 2.}, {'speaker': 'C', 'start': 1.5, 'end': 3.}]
        ranges = subtract_overlap_ranges(intervals, 80000)
        self.assertEqual(ranges['A'], [(0, 16000), (48000, 80000)])
        self.assertEqual(ranges['B'], [])
        self.assertEqual(ranges['C'], [])

    def test_complete_overlap_and_tiny_fragments(self):
        intervals = [{'speaker': 'A', 'start': 0., 'end': 1.}, {'speaker': 'B', 'start': 0., 'end': 1.},
                     {'speaker': 'C', 'start': 2., 'end': 2.05}]
        self.assertEqual(subtract_overlap_ranges(intervals, 48000), {'A': [], 'B': [], 'C': []})

    def test_merged_exclusions_and_adjacent_edges(self):
        intervals = [{'speaker': 'A', 'start': 0., 'end': 4.}, {'speaker': 'B', 'start': 1., 'end': 2.},
                     {'speaker': 'C', 'start': 2., 'end': 3.}]
        self.assertEqual(subtract_overlap_ranges(intervals, 64000)['A'], [(0, 16000), (48000, 64000)])

    def test_insufficient_clean_speech_fails_closed(self):
        request = {'operation': 'match', 'paths': ['audio'], 'clean_speech_mode': 'subtract',
                   'intervals': [{'speaker': 'A', 'start': 0., 'end': 2.}, {'speaker': 'B', 'start': .3, 'end': 1.8}],
                   'profiles': [], 'policy': {'enabled': False, 'mode': 'cluster'}}
        with patch('diarization.voice_embedding.get_extractor', return_value=object()), \
             patch('diarization.voice_embedding.prepare_waveform', return_value=np.ones(32000)):
            mapping = {m['speaker_label']: m for m in dispatch(request)['mapping']}
        self.assertEqual(mapping['A']['match_status'], 'INSUFFICIENT_AUDIO')
        self.assertIsNone(mapping['A']['participant_id'])
        self.assertEqual(mapping['B']['match_status'], 'INSUFFICIENT_AUDIO')

    def test_opt_in_retains_nonoverlap_while_baseline_discards(self):
        from diarization.voice_embedding import VoiceEmbedding
        lengths = []
        class Extractor:
            def extract_recording(self, samples):
                lengths.append(len(samples))
                return VoiceEmbedding(np.array([1., 0.]), 'model', len(samples)/16000, 0.)
        request = {'operation': 'match', 'paths': ['audio'],
                   'intervals': [{'speaker': 'A', 'start': 0., 'end': 3.}, {'speaker': 'B', 'start': 1., 'end': 2.}],
                   'profiles': [], 'policy': {'enabled': False, 'mode': 'cluster'}}
        with patch('diarization.voice_embedding.get_extractor', return_value=Extractor()), \
             patch('diarization.voice_embedding.prepare_waveform', return_value=np.ones(48000)):
            baseline = {m['speaker_label']: m for m in dispatch(request)['mapping']}
            improved = {m['speaker_label']: m for m in dispatch({**request, 'clean_speech_mode': 'subtract'})['mapping']}
        self.assertEqual(baseline['A']['match_status'], 'INSUFFICIENT_AUDIO')
        self.assertEqual(lengths, [32000])
        self.assertEqual(improved['A']['match_status'], 'UNKNOWN')
        self.assertIsNone(improved['A']['participant_id'])


if __name__ == '__main__': unittest.main()
