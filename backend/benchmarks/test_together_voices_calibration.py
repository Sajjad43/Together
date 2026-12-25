"""Tests of split isolation; no recordings or model are required."""
import csv
import tempfile
import unittest
from pathlib import Path

from benchmarks.together_voices_calibration import read_manifest


class DatasetIsolationTests(unittest.TestCase):
    def test_held_out_files_are_not_required_for_calibration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            records = []
            for split, participants, count in [
                ('enrollment', ('P01', 'P02', 'P03', 'P04'), 1),
                ('calibration', ('P01', 'P02', 'P03', 'P04', 'P06'), 3),
                ('evaluation', ('P01', 'P02', 'P03', 'P04', 'P05'), 3),
                ('round_sources', ('P01', 'P02', 'P03', 'P04', 'P05'), 4),
            ]:
                for person in participants:
                    for index in range(count):
                        relative = Path(split) / f'{person}_{index}.wav'
                        records.append({'file': relative.as_posix(), 'participant': person, 'seconds': '10'})
                        if split in ('enrollment', 'calibration'):
                            (root / split).mkdir(exist_ok=True)
                            (root / relative).touch()
            with (root / 'manifest.csv').open('w', newline='', encoding='utf-8') as stream:
                writer = csv.DictWriter(stream, fieldnames=['file', 'participant', 'seconds'])
                writer.writeheader(); writer.writerows(records)
            selected, categories, _ = read_manifest(root, 'manifest.csv', ['P01', 'P02', 'P03', 'P04'], 'P06')
            self.assertEqual(len(selected['enrollment']), 4)
            self.assertEqual(len(selected['calibration']), 15)
            self.assertEqual(categories[('evaluation', 'P05')], 3)
            self.assertFalse((root / 'evaluation').exists())
            self.assertFalse((root / 'round_sources').exists())
            with self.assertRaises(ValueError):
                read_manifest(root, '../outside.csv', ['P01', 'P02', 'P03', 'P04'], 'P06')


if __name__ == '__main__':
    unittest.main()
