"""Reference comparison tests using synthetic timestamps, never voice data."""
import unittest
from diarization.phase_7_5b_inference import compare_reference


class ComparisonTests(unittest.TestCase):
    def test_ranked_candidate_is_separate_from_accepted_identity(self):
        inferred = {'round': 'round_01', 'intervals': [{'speaker': 'S0', 'start': 1, 'end': 3}],
                    'rankings': {'S0': {'top': 'P01', 'accepted_identity': 'UNKNOWN'}}}
        reference = {'recording': 'round_01.wav', 'turns': [{'start': 0, 'end': 4, 'expected_id': 'P01'}]}
        result = compare_reference(inferred, reference)
        self.assertEqual(result['reference_sequence'], ['P01'])
        self.assertTrue(result['interval_comparison'][0]['ranked_candidate_matches_reference'])
        self.assertEqual(result['interval_comparison'][0]['accepted_identity'], 'UNKNOWN')

    def test_unknown_person_is_not_assessed_as_correct_top_candidate(self):
        inferred = {'round': 'round_06', 'intervals': [{'speaker': 'S0', 'start': 1, 'end': 3}],
                    'rankings': {'S0': {'top': 'P01', 'accepted_identity': 'UNKNOWN'}}}
        reference = {'recording': 'round_06.wav', 'turns': [{'start': 0, 'end': 4, 'expected_id': 'UNKNOWN'}]}
        result = compare_reference(inferred, reference)
        self.assertEqual(result['reference_sequence'], ['UNKNOWN'])
        self.assertIsNone(result['interval_comparison'][0]['ranked_candidate_matches_reference'])

    def test_wrong_reference_rejected(self):
        with self.assertRaises(ValueError):
            compare_reference({'round': 'round_01'}, {'recording': 'round_06.wav'})


if __name__ == '__main__':
    unittest.main()
