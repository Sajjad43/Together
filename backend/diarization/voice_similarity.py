"""Cosine similarity for embeddings from the same pinned encoder."""
import numpy as np
from diarization.voice_embedding import EmbeddingError, VoiceEmbedding, normalize_embedding


def cosine_similarity(left: VoiceEmbedding, right: VoiceEmbedding) -> float:
    if not left.model_id or left.model_id != right.model_id:
        raise EmbeddingError('Embedding model identifiers are incompatible.')
    a = normalize_embedding(left.vector)
    b = normalize_embedding(right.vector, a.size)
    return float(np.clip(np.dot(a.astype(np.float64), b.astype(np.float64)), -1.0, 1.0))
