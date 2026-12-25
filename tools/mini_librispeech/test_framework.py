"""Tests of dataset controls and annotations; no new audio is synthesized."""
import json
import hashlib
import io
import tarfile
import tempfile
import unittest
import wave
from pathlib import Path

from evaluate import proxy_durations
from prepare_experiments import DATA, SCENARIOS, validate_splits
from download_dataset import verify_and_extract


class FrameworkTests(unittest.TestCase):
    def test_unsafe_archive_entry_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'archive.tar.gz'
            with tarfile.open(archive, 'w:gz') as tar:
                info = tarfile.TarInfo('../outside.txt')
                info.size = 1
                tar.addfile(info, io.BytesIO(b'x'))
            with archive.open('rb') as source:
                digest = hashlib.file_digest(source, 'md5').hexdigest()
            with self.assertRaises(ValueError):
                verify_and_extract(archive, root / 'out', digest)
            self.assertFalse((root / 'outside.txt').exists())

    def test_duplicate_source_across_splits_is_rejected(self):
        groups = {'P01': {'enrollment': [{'source_id': 'same'}], 'calibration': [{'source_id': 'same'}], 'evaluation': [], 'conversation': []}}
        with self.assertRaises(ValueError):
            validate_splits(groups)

    def test_clip_proxy_excludes_overlap_and_counts_unknown(self):
        reference = {'enrolled_speakers': ['P01'], 'clip_activity': [
            {'start': 0., 'end': 1., 'speaker_ids': ['P01'], 'overlap': False},
            {'start': 1., 'end': 2., 'speaker_ids': ['P01', 'P05'], 'overlap': True},
            {'start': 2., 'end': 3., 'speaker_ids': ['P05'], 'overlap': False}]}
        predictions = [{'start': 0., 'end': 1., 'participant_id': 'P01'}]
        counts = proxy_durations(reference, predictions)
        self.assertEqual(counts['known_correct'], 1.)
        self.assertEqual(counts['reference_overlap_excluded'], 1.)
        self.assertEqual(counts['unknown_rejected'], 1.)

    @unittest.skipUnless((DATA / 'prepared_v2/selection.json').is_file(), 'Prepared dataset unavailable')
    def test_prepared_outputs_and_independent_rounds(self):
        base = DATA / 'prepared_v2'
        selection = json.loads((base / 'selection.json').read_text(encoding='utf-8'))
        validate_splits(selection['speakers'])
        self.assertEqual(len(selection['speakers']), 5)
        sources = set()
        for name in SCENARIOS:
            reference = json.loads((base / 'conversations' / f'{name}.json').read_text(encoding='utf-8'))
            with wave.open(str(base / 'conversations' / f'{name}.wav'), 'rb') as audio:
                self.assertEqual((audio.getnchannels(), audio.getframerate()), (1, 16000))
                duration = audio.getnframes() / audio.getframerate()
            for clip in reference['source_clips']:
                self.assertNotIn(clip['source_recording_id'], sources)
                sources.add(clip['source_recording_id'])
                self.assertLessEqual(clip['clip_end_seconds'], duration)
                self.assertIsNone(clip['speech_intervals'])
        overlap = json.loads((base / 'conversations/08_overlap.json').read_text(encoding='utf-8'))
        self.assertTrue(overlap['overlap_intervals'])
        short = json.loads((base / 'conversations/07_short_turns.json').read_text(encoding='utf-8'))
        self.assertTrue(all(c['source_clip_end_seconds'] <= 1 for c in short['source_clips']))
        self.assertEqual(len(list((base / 'enrollment').glob('*.wav'))), 20)
        self.assertEqual(len(list((base / 'calibration').glob('*.wav'))), 10)
        self.assertEqual(len(list((base / 'evaluation').glob('*.wav'))), 10)


if __name__ == '__main__':
    unittest.main()
