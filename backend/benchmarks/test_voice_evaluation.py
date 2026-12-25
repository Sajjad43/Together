"""Synthetic tests for evaluation logic; no recordings or models needed."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.benchmark_voice_identification import compare_conversations, load_manifest, observed_grid, run_experiment
from benchmarks.calibrate_voice_thresholds import calibrate
from benchmarks.voice_evaluation_metrics import UNKNOWN, conversation_durations, decide, identification_metrics, score_summary


class EvaluationTests(unittest.TestCase):
    def test_counts_and_denominators(self):
        rows = [dict(expected='P1', predicted='P1', enrolled=True),
                dict(expected='P1', predicted='P2', enrolled=True),
                dict(expected='P2', predicted=UNKNOWN, enrolled=True),
                dict(expected='P3', predicted=UNKNOWN, enrolled=False),
                dict(expected='P3', predicted='P1', enrolled=False)]
        result = identification_metrics(rows)
        self.assertEqual(result['counts'], dict(enrolled_correct=1, enrolled_incorrect=1, enrolled_rejected=1, unknown_rejected=1, unknown_accepted=1))
        self.assertEqual(result['metrics']['unknown_false_acceptance_rate']['rate'], .5)
        self.assertEqual(result['metrics']['enrolled_false_rejection_rate']['denominator'], 3)
        self.assertEqual(result['metrics']['accepted_identification_precision']['rate'], 1/3)
        self.assertEqual(result['confusion_matrix'][UNKNOWN]['P1'], 1)

    def test_empty_rates_and_missing_data(self):
        result = identification_metrics([])
        self.assertIsNone(result['metrics']['identification_coverage']['rate'])
        self.assertIsNone(result['metrics']['identification_coverage']['wilson_95_if_independent'])
        self.assertIsNone(conversation_durations([], []))
        self.assertIsNone(score_summary([]))

    def test_ambiguity_and_single_candidate(self):
        self.assertEqual(decide({'P1': .8, 'P2': .8}, 2, similarity=.5, margin=0, min_speech=1), UNKNOWN)
        self.assertEqual(decide({'P1': .8}, 2, similarity=.5, margin=.1, min_speech=1), UNKNOWN)
        self.assertEqual(decide({'P1': .8}, 2, similarity=.5, margin=.1, min_speech=1, single_candidate=True), 'P1')
        self.assertEqual(decide({'P1': .8, 'P2': .1}, .1, similarity=.5, margin=.1, min_speech=1), UNKNOWN)

    def test_calibration_and_evaluation_separation(self):
        rows = [dict(split='calibration', expected='P1', enrolled=True, scores={'P1': .9, 'P2': .2}, speech_seconds=3),
                dict(split='calibration', expected='P3', enrolled=False, scores={'P1': .4, 'P2': .3}, speech_seconds=3)]
        result = calibrate(rows, [.3, .5, .95], [0, .2], [1], max_unknown_far=0)
        self.assertIsNotNone(result)
        self.assertEqual(result['calibration']['counts']['enrolled_correct'], 1)
        self.assertEqual(result['calibration']['counts']['unknown_accepted'], 0)
        rows[0]['split'] = 'evaluation'
        with self.assertRaises(ValueError):
            calibrate(rows, [.5], [.1], [1], max_unknown_far=0)
        self.assertEqual(observed_grid([.5, .1, .5]), [.1, .5])

    def test_conversation_overlap_unknown_and_false_alarms(self):
        refs = [{'start': 0, 'end': 2, 'participant_id': 'P1'}, {'start': 1, 'end': 3, 'participant_id': 'P2'}]
        preds = [{'start': 0, 'end': .5, 'participant_id': 'P1'}, {'start': .5, 'end': 1, 'participant_id': 'P2'},
                 {'start': 2, 'end': 3, 'participant_id': UNKNOWN}, {'start': 3, 'end': 4, 'participant_id': 'P1'}]
        seconds = conversation_durations(refs, preds)['seconds']
        self.assertEqual(seconds, {'correct': .5, 'incorrect': .5, 'unassigned': 1., 'overlap_excluded': 1., 'false_alarm': 1.})

    def test_anonymous_count_is_not_identity_accuracy(self):
        ref = {'recording_id': 'R1', 'intervals': [{'start': 0, 'end': 1, 'participant_id': 'P01'}]}
        pred = {'recording_id': 'R1', 'strategy': 'anonymous_auto', 'intervals': [{'start': 0, 'end': 1, 'speaker': 'S1'}]}
        result = compare_conversations(ref, [pred])['anonymous_auto']
        self.assertTrue(result['speaker_count_matches'])
        self.assertIsNone(result['participant_identification'])

    def test_manifest_duplicate_and_cross_split_event(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            rows = []
            for split in ('enrollment', 'calibration', 'evaluation'):
                path = root / f'{split}.wav'
                path.write_bytes(split.encode())
                rows.append(dict(split=split, participant_id='P01', recording_id=split, recording_event=split,
                                 path=path.name, speech_intervals=[[0, 1]]))
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'recordings': rows}))
            self.assertEqual(len(load_manifest(manifest, root)), 3)
            rows[1]['recording_event'] = rows[0]['recording_event']
            manifest.write_text(json.dumps({'recordings': rows}))
            with self.assertRaises(ValueError):
                load_manifest(manifest, root)
            rows[1]['recording_event'] = 'other'
            (root / 'calibration.wav').write_bytes((root / 'enrollment.wav').read_bytes())
            manifest.write_text(json.dumps({'recordings': rows}))
            with self.assertRaises(ValueError):
                load_manifest(manifest, root)

    def test_end_to_end_with_mocked_inference(self):
        import numpy as np
        from diarization.voice_embedding import VoiceEmbedding
        class Extractor:
            model_loading_seconds = .01
            def extract_recording(self, samples):
                vector = {1: [1., 0.], 2: [0., 1.], 3: [-1., -1.]}[int(samples[0])]
                return VoiceEmbedding(np.array(vector), 'model', 1., 0.)
        rows = [dict(split=split, participant_id=person, n=n) for split, person, n in [
            ('enrollment', 'P01', 1), ('enrollment', 'P02', 2),
            ('calibration', 'P01', 1), ('calibration', 'P03', 3),
            ('evaluation', 'P02', 2), ('evaluation', 'P03', 3)]]
        args = SimpleNamespace(single_candidate=False, enrollment_durations=[1], enrollment_samples=1,
                               similarities=[.5], margins=[.1], min_speech=[.5], max_unknown_far=0)
        with patch('diarization.voice_embedding.get_extractor', return_value=Extractor()), \
             patch('diarization.voice_embedding.release_extractor'), \
             patch('benchmarks.benchmark_voice_identification.speech_waveform', side_effect=lambda r, duration=None: np.full(16000, r['n'], dtype=float)):
            result = run_experiment(rows, args)
        run = result['runs'][0]
        self.assertEqual(run['status'], 'complete')
        self.assertEqual(run['evaluation']['counts']['enrolled_correct'], 1)
        self.assertEqual(run['evaluation']['counts']['unknown_rejected'], 1)
        self.assertEqual(run['calibration_policy']['calibration']['total'], 2)


if __name__ == '__main__':
    unittest.main()
