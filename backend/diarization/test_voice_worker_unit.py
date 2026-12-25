"""Mock model checks of worker aggregation and private protocol behavior."""
import io
import json
import unittest
from unittest.mock import patch

import numpy as np

from diarization.voice_embedding import VoiceEmbedding
from diarization.voice_worker import dispatch, main


class MockExtractor:
    def extract_recording(self, samples):
        return VoiceEmbedding(np.array([1., 0.]), 'model', len(samples) / 16000, 0.)


class VoiceWorkerUnitTests(unittest.TestCase):
    def test_clean_intervals_rank_without_accepting_identity(self):
        profiles = [{'participant_id': 'P1', 'model_id': 'model', 'vector': [1., 0.]},
                    {'participant_id': 'P2', 'model_id': 'model', 'vector': [0., 1.]}]
        request = {'operation': 'match', 'paths': ['one', 'two'],
                   'intervals': [{'speaker': 'S0', 'start': 0., 'end': 1.5}, {'speaker': 'S1', 'start': 2., 'end': 2.4}],
                   'profiles': profiles, 'policy': {'enabled': False, 'mode': 'cluster'}}
        with patch('diarization.voice_embedding.get_extractor', return_value=MockExtractor()), \
             patch('diarization.voice_embedding.prepare_waveform', side_effect=lambda _path: np.ones(32000)):
            result = dispatch(request)
        mapping = {item['speaker_label']: item for item in result['mapping']}
        self.assertEqual(mapping['S0']['match_status'], 'UNKNOWN')
        self.assertIsNone(mapping['S0']['participant_id'])
        self.assertEqual(mapping['S1']['match_status'], 'INSUFFICIENT_AUDIO')

    def test_overlapping_speech_is_excluded(self):
        request = {'operation': 'match', 'paths': ['one'],
                   'intervals': [{'speaker': 'S0', 'start': 0., 'end': 2.}, {'speaker': 'S1', 'start': 1., 'end': 3.}],
                   'profiles': [{'participant_id': 'P1', 'model_id': 'model', 'vector': [1., 0.]}],
                   'policy': {'enabled': False, 'mode': 'cluster'}}
        with patch('diarization.voice_embedding.get_extractor', return_value=MockExtractor()), \
             patch('diarization.voice_embedding.prepare_waveform', return_value=np.ones(64000)):
            result = dispatch(request)
        self.assertEqual([item['match_status'] for item in result['mapping']], ['INSUFFICIENT_AUDIO', 'INSUFFICIENT_AUDIO'])

    def test_exact_tie_does_not_accept_even_with_zero_margin_threshold(self):
        request = {'operation': 'match', 'paths': ['one'],
                   'intervals': [{'speaker': 'S0', 'start': 0., 'end': 2.}],
                   'profiles': [{'participant_id': 'P1', 'model_id': 'model', 'vector': [1., 0.]},
                                {'participant_id': 'P2', 'model_id': 'model', 'vector': [1., 0.]}],
                   'policy': {'enabled': True, 'mode': 'cluster', 'min_similarity': .5, 'min_margin': 0., 'min_speech_seconds': 1.}}
        with patch('diarization.voice_embedding.get_extractor', return_value=MockExtractor()), \
             patch('diarization.voice_embedding.prepare_waveform', return_value=np.ones(32000)):
            result = dispatch(request)['mapping'][0]
        self.assertEqual(result['match_status'], 'UNCERTAIN')
        self.assertIsNone(result['participant_id'])

    def test_conflicting_clean_pieces_flag_mixed_cluster(self):
        class AlternatingExtractor:
            def extract_recording(self, samples):
                vector = [0., 1.] if float(np.mean(samples)) > 1.75 else [1., 0.]
                return VoiceEmbedding(np.array(vector), 'model', len(samples)/16000, 0.)
        request = {'operation': 'match', 'paths': ['one'],
                   'intervals': [{'speaker': 'S0', 'start': 0., 'end': 2.}, {'speaker': 'S0', 'start': 2., 'end': 4.}],
                   'profiles': [{'participant_id': 'P1', 'model_id': 'model', 'vector': [1., 0.]},
                                {'participant_id': 'P2', 'model_id': 'model', 'vector': [0., 1.]}],
                   'policy': {'enabled': True, 'mode': 'cluster', 'min_similarity': .5, 'min_margin': .1, 'min_speech_seconds': 1.}}
        samples = np.concatenate((np.ones(32000), np.full(32000, 2.)))
        with patch('diarization.voice_embedding.get_extractor', return_value=AlternatingExtractor()), \
             patch('diarization.voice_embedding.prepare_waveform', return_value=samples):
            result = dispatch(request)['mapping'][0]
        self.assertEqual(result['match_status'], 'UNCERTAIN')
        self.assertIsNone(result['participant_id'])

    def test_protocol_reuses_worker_and_hides_exceptions(self):
        request = json.dumps({'operation': 'test'}) + '\n'
        stdout = io.StringIO()
        with patch('sys.stdin', io.StringIO(request * 2)), patch('sys.stdout', stdout), \
             patch('diarization.voice_worker.dispatch', side_effect=[{'value': 1}, ValueError('private details')]):
            main()
        messages = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(messages[0], {'ok': True, 'result': {'value': 1}})
        self.assertEqual(messages[1], {'ok': False, 'error': 'voice_processing_failed'})
        self.assertNotIn('private details', stdout.getvalue())


if __name__ == '__main__':
    unittest.main()
