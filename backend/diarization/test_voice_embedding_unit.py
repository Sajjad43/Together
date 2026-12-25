"""Local numerical and mocked-inference tests; no recorded voices required."""
import tempfile
import os
import unittest
from pathlib import Path
from threading import Lock
from unittest.mock import patch

import numpy as np

from diarization.test_voice_embeddings import discover_pairs
from diarization.voice_embedding import EmbeddingError, VoiceEmbedding, VoiceEmbeddingExtractor, normalize_embedding, prepare_waveform
from diarization.voice_similarity import cosine_similarity


class FakeInference:
    def __init__(self): self.output = np.array([[3.0, 4.0]])
    def __call__(self, _audio): return self.output


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.extractor = VoiceEmbeddingExtractor.__new__(VoiceEmbeddingExtractor)
        self.extractor.inference = FakeInference()
        self.extractor.dimensions = None
        self.extractor.model_id = 'test-model'
        self.extractor._lock = Lock()

    def test_valid_normalized_recording_and_interval(self):
        audio = np.full(32000, .1, dtype=np.float32)
        result = self.extractor.extract_recording(audio)
        self.assertEqual(result.dimensions, 2)
        self.assertAlmostEqual(float(np.linalg.norm(result.vector)), 1.0, places=6)
        self.assertEqual(self.extractor.extract_interval(audio, 0, 1).duration_seconds, 1.0)

    def test_invalid_silent_short_and_invalid_interval(self):
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording(np.zeros(16000))
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording(np.ones(100))
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording(np.full(16000, np.nan))
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording([['not audio']])
        with self.assertRaises(EmbeddingError): self.extractor.extract_interval(np.ones(16000), 0, 2)
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording('nonexistent.wav')
        with tempfile.TemporaryDirectory() as tmp:
            invalid = Path(tmp) / 'invalid.wav'
            invalid.write_bytes(b'not audio')
            with self.assertRaises(EmbeddingError): self.extractor.extract_recording(invalid)

    def test_resample_channels_and_integer_rejection(self):
        self.assertEqual(len(prepare_waveform(np.full((2, 8000), .1), 8000)), 16000)
        with self.assertRaises(EmbeddingError): prepare_waveform(np.ones((2, 16000), dtype=np.int16))

    def test_vectors_and_incompatible_dimensions(self):
        with self.assertRaises(EmbeddingError): normalize_embedding([0, 0])
        with self.assertRaises(EmbeddingError): normalize_embedding([np.nan, 1])
        self.extractor.extract_recording(np.ones(16000))
        self.extractor.inference.output = np.array([[1, 2, 3]])
        with self.assertRaises(EmbeddingError): self.extractor.extract_recording(np.ones(16000))

    def test_model_is_reused_within_process(self):
        from diarization import voice_embedding
        voice_embedding.release_extractor()
        with patch.object(voice_embedding, 'VoiceEmbeddingExtractor', return_value=self.extractor) as constructor:
            self.assertIs(voice_embedding.get_extractor(), voice_embedding.get_extractor())
            constructor.assert_called_once()
        voice_embedding.release_extractor()

    def test_cosine_and_model_compatibility(self):
        a = VoiceEmbedding(np.array([3., 4.]), 'same', 1, 0)
        b = VoiceEmbedding(np.array([6., 8.]), 'same', 1, 0)
        orthogonal = VoiceEmbedding(np.array([-4., 3.]), 'same', 1, 0)
        self.assertAlmostEqual(cosine_similarity(a, b), 1, places=6)
        self.assertAlmostEqual(cosine_similarity(a, orthogonal), 0, places=6)
        with self.assertRaises(EmbeddingError): cosine_similarity(a, VoiceEmbedding(np.ones(2), 'different', 1, 0))
        with self.assertRaises(EmbeddingError): cosine_similarity(a, VoiceEmbedding(np.ones(3), 'same', 1, 0))
        with self.assertRaises(EmbeddingError): cosine_similarity(a, VoiceEmbedding(np.zeros(2), 'same', 1, 0))

    def test_missing_and_duplicate_recordings(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaises(EmbeddingError): discover_pairs(directory)
            (directory / 'P01_enroll.wav').write_bytes(b'test fixture one')
            with self.assertRaises(EmbeddingError): discover_pairs(directory)
            (directory / 'P01_test.wav').write_bytes(b'test fixture one')
            with self.assertRaises(EmbeddingError): discover_pairs(directory)
            (directory / 'P01_test.wav').write_bytes(b'test fixture two')
            self.assertEqual(list(discover_pairs(directory)), ['P01'])
            with self.assertRaises(EmbeddingError): discover_pairs(directory, ['P02'])


@unittest.skipUnless(os.getenv('TOGETHER_EMBEDDING_TEST_AUDIO'), 'Set TOGETHER_EMBEDDING_TEST_AUDIO to a fictional or consenting-adult recording.')
class RealModelTests(unittest.TestCase):
    def test_offline_encoder_and_interval_on_local_recording(self):
        import torch
        from diarization.voice_embedding import get_extractor, release_extractor
        torch.set_num_threads(4)
        extractor = get_extractor()
        try:
            full = extractor.extract_recording(os.environ['TOGETHER_EMBEDDING_TEST_AUDIO'])
            excerpt = extractor.extract_interval(os.environ['TOGETHER_EMBEDDING_TEST_AUDIO'], 0, 2)
            self.assertGreater(full.dimensions, 0)
            self.assertEqual(full.dimensions, excerpt.dimensions)
            self.assertAlmostEqual(float(np.linalg.norm(full.vector)), 1, places=5)
            self.assertTrue(np.isfinite(cosine_similarity(full, excerpt)))
        finally:
            release_extractor()


if __name__ == '__main__':
    unittest.main()
