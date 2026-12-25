import unittest
from diarization.speaker_alignment import align_words


def word(text, start, end, source=1):
    return {'text': text, 'start_seconds': start, 'end_seconds': end, 'source_segment_index': source}


class AlignmentTests(unittest.TestCase):
    def test_two_speakers_and_short_utterance(self):
        words = [word('Hi,', 0.1, 0.2), word(' yes!', 1.1, 1.3)]
        intervals = [{'speaker': 'A', 'start': 0, 'end': 0.3}, {'speaker': 'B', 'start': 1, 'end': 1.4}]
        result = align_words(words, intervals, [2], 'Hi, yes!')
        self.assertEqual([w['speaker'] for w in result['words']], ['A', 'B'])
        self.assertEqual([t['text'] for t in result['turns']], ['Hi,', ' yes!'])
        self.assertEqual(result['aggregate_transcript'], 'Hi, yes!')

    def test_three_speakers_overlap_and_missing_times(self):
        intervals = [{'speaker': 'A', 'start': 0, 'end': 1}, {'speaker': 'B', 'start': 0.5, 'end': 1.5}, {'speaker': 'C', 'start': 2, 'end': 3}]
        result = align_words([word('tie', .5, 1), word(' lost', None, None), word(' third', 2, 2.5)], intervals, [3])
        self.assertEqual([w['speaker'] for w in result['words']], ['UNKNOWN', 'UNKNOWN', 'C'])
        self.assertTrue(result['words'][0]['ambiguous'])
        self.assertTrue(result['words'][0]['overlapping_speech'])
        self.assertEqual(result['unassigned_word_count'], 2)
        self.assertEqual(result['detected_speakers'], 3)

    def test_silence_and_pause_boundaries_split_turns(self):
        words = [word('a', 0, .2), word(' b', 1.5, 1.7), word(' c', 2.0, 2.2, 2)]
        result = align_words(words, [{'speaker': 'A', 'start': 0, 'end': 3}], [2, 3], silence_threshold=1)
        self.assertEqual(len(result['turns']), 3)
        self.assertEqual([t['source_segment_index'] for t in result['turns']], [1, 1, 2])

    def test_silence_zero_length_and_unreliable_overlap(self):
        result = align_words([word('a', 0, 0), word(' b', 1, 2), word(' c', 2.5, 3)], [{'speaker': 'A', 'start': 1, 'end': 1.2}], [3])
        self.assertEqual([w['speaker'] for w in result['words']], ['UNKNOWN'] * 3)
        self.assertEqual(len(result['words']), 3)


if __name__ == '__main__':
    unittest.main()
