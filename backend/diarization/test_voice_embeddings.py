"""Explicit offline development experiment; scores are not probabilities."""
from __future__ import annotations
import argparse
import gc
import hashlib
import re
import time
from pathlib import Path

import numpy as np
import psutil
import torch

from diarization.voice_embedding import EmbeddingError, MODEL_PATH, VoiceEmbedding, get_extractor, normalize_embedding, release_extractor
from diarization.voice_similarity import cosine_similarity

DEFAULT_DIRECTORY = Path(__file__).resolve().parent / 'test_audio/enrollment'
PATTERN = re.compile(r'^(P\d+)_(enroll|test)\.(wav|webm|m4a|mp3|mp4|ogg)$', re.IGNORECASE)


def discover_pairs(directory: Path, participants: list[str] | None = None) -> dict[str, dict[str, Path]]:
    if not directory.is_dir():
        raise EmbeddingError('Enrollment test directory does not exist.')
    files: dict[str, dict[str, Path]] = {}
    for path in sorted(directory.iterdir()):
        match = PATTERN.fullmatch(path.name)
        if not path.is_file() or not match:
            continue
        person, kind = match.group(1).upper(), match.group(2).lower()
        if kind in files.setdefault(person, {}):
            raise EmbeddingError(f'Multiple {kind} recordings found for {person}.')
        files[person][kind] = path
    ids = sorted(set(p.upper() for p in participants)) if participants else sorted(files)
    if not ids:
        raise EmbeddingError('No paired recordings found. Supply P01_enroll and P01_test files.')
    selected = {}
    seen = set()
    for person in ids:
        pair = files.get(person, {})
        if 'enroll' not in pair or 'test' not in pair:
            raise EmbeddingError(f'Missing enrollment or test recording for {person}.')
        selected[person] = pair
        for path in pair.values():
            with path.open('rb') as source:
                digest = hashlib.file_digest(source, 'sha256').digest()
            if digest in seen:
                raise EmbeddingError('Each enrollment and test recording must contain distinct file data.')
            seen.add(digest)
    return selected


def inspect_conversation(path: Path, enrollment: dict[str, VoiceEmbedding], *, speakers: int | None = None) -> None:
    """Run only after standalone model is released; never persist cluster vectors."""
    import yaml
    from pyannote.audio import Pipeline
    from diarization.test_diarization import decode_audio
    root = MODEL_PATH.parents[1]
    config = yaml.safe_load((root / 'config.yaml').read_text(encoding='utf-8'))
    if config['pipeline']['params']['embedding'] != '$model/embedding':
        raise EmbeddingError('Pipeline embedding configuration does not match the cached encoder.')
    torch.set_num_threads(4)
    waveform = decode_audio(path)
    started = time.perf_counter()
    pipeline = Pipeline.from_pretrained(str(root))
    pipeline.to(torch.device('cpu'))
    # Lower batch sizes reduce peak memory for this standalone investigation;
    # they do not alter the production worker's configuration.
    pipeline.segmentation_batch_size = 1
    pipeline.embedding_batch_size = 1
    output = pipeline({'waveform': waveform, 'sample_rate': 16000}, **({'num_speakers': speakers} if speakers else {}))
    labels = list(output.speaker_diarization.labels())
    vectors = output.speaker_embeddings
    if vectors is None or len(vectors) != len(labels):
        raise EmbeddingError('Pipeline returned no embeddings or a label/row count mismatch.')
    print(f'Conversation clusters: {len(labels)}; diarization and model load: {time.perf_counter()-started:.3f} s (batch size 1)')
    print('Rows follow speaker_diarization.labels() order, as documented by installed pyannote.')
    expected_id = 'community1-wespeaker-sha256:' + hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    for label, vector in zip(labels, vectors):
        try:
            normalized = normalize_embedding(vector)
            if enrollment and any(e.model_id != expected_id or e.dimensions != normalized.size for e in enrollment.values()):
                raise EmbeddingError('Checkpoint identity or dimensions differ.')
            print(f'{label}: dimension {normalized.size}, finite and nonzero')
            if enrollment:
                candidate = VoiceEmbedding(normalized, expected_id, 0, 0)
                for person, profile in enrollment.items():
                    print(f'  {person}: cosine {cosine_similarity(profile, candidate):.4f}')
        except EmbeddingError as exc:
            print(f'{label}: invalid or incompatible embedding ({exc})')
    print('Same cached encoder/configuration and dimensions are a structural check only; cluster centroids and isolated embeddings are not validated as interchangeable identity scores.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--participants', nargs='+', help='Pseudonymous IDs, e.g. P01 P02 P03')
    parser.add_argument('--conversation', type=Path, help='Optional fictional/consented adult conversation recording')
    parser.add_argument('--probe-audio', type=Path, help='Verify extraction on a local test recording without treating it as an enrollment sample')
    parser.add_argument('--speakers', type=int, help='Optional exact speaker count for the conversation')
    args = parser.parse_args()
    if args.speakers is not None and args.speakers < 1:
        parser.error('--speakers must be positive')
    torch.set_num_threads(4)
    process = psutil.Process()
    available_before = psutil.virtual_memory().available / 1024**3
    memory_before = process.memory_info().rss / 1024**2
    enrollment: dict[str, VoiceEmbedding] = {}
    testing: dict[str, VoiceEmbedding] = {}
    extractor = None
    try:
        try:
            pairs = discover_pairs(args.directory, args.participants)
        except EmbeddingError as exc:
            if args.participants or not (args.conversation or args.probe_audio) or any(PATTERN.fullmatch(p.name) for p in args.directory.glob('*')):
                raise
            pairs = {}
            print(f'Similarity matrix unavailable: {exc}')
        if pairs:
            extractor = get_extractor()
            print(f'Model loading: {extractor.model_loading_seconds:.3f} s')
            print(f'Process RSS change after model load: {process.memory_info().rss / 1024**2 - memory_before:+.1f} MiB')
            extraction_times = []
            for person, pair in pairs.items():
                for kind, destination in (('enroll', enrollment), ('test', testing)):
                    embedding = extractor.extract_recording(pair[kind])
                    destination[person] = embedding
                    extraction_times.append(embedding.extraction_seconds)
                    print(f'{person} {kind}: {embedding.duration_seconds:.2f} s audio, {embedding.extraction_seconds:.3f} s extraction, {embedding.dimensions} dimensions')
            print(f'Average extraction: {np.mean(extraction_times):.3f} s')
            start = time.perf_counter()
            matrix = {person: {candidate: cosine_similarity(test, profile) for candidate, profile in enrollment.items()} for person, test in testing.items()}
            print(f'Similarity computation: {time.perf_counter()-start:.6f} s')
            print('Cosine similarity (not probability):')
            print('Expected  ' + ' '.join(f'{person:>9}' for person in enrollment))
            for person, scores in matrix.items():
                ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
                runner_up = f'{ranked[1][1]:.4f}' if len(ranked) > 1 else 'N/A'
                gap = f'{ranked[0][1] - ranked[1][1]:.4f}' if len(ranked) > 1 else 'N/A'
                print(f"{person:<9} " + ' '.join(f'{scores[candidate]:9.4f}' for candidate in enrollment) + f'  best={ranked[0][0]} score={ranked[0][1]:.4f} second={runner_up} gap={gap} correct={ranked[0][0] == person}')
        if args.probe_audio:
            if extractor is None:
                extractor = get_extractor()
                print(f'Model loading: {extractor.model_loading_seconds:.3f} s')
                print(f'Process RSS change after model load: {process.memory_info().rss / 1024**2 - memory_before:+.1f} MiB')
            first = extractor.extract_recording(args.probe_audio)
            second = extractor.extract_interval(args.probe_audio, 0, min(2.0, first.duration_seconds))
            start = time.perf_counter()
            score = cosine_similarity(first, second)
            print(f'Full-recording probe: {first.dimensions} dimensions, {first.extraction_seconds:.3f} s extraction')
            print(f'Interval probe: {second.dimensions} dimensions, {second.extraction_seconds:.3f} s extraction')
            print(f'Average extraction: {(first.extraction_seconds + second.extraction_seconds) / 2:.3f} s')
            print(f'Probe cosine: {score:.4f}; computation {time.perf_counter()-start:.6f} s (same source; not an identity accuracy test)')
        if args.conversation:
            if not args.conversation.is_file():
                raise EmbeddingError('Conversation recording is missing.')
            extractor = None
            release_extractor()
            gc.collect()
            inspect_conversation(args.conversation, enrollment, speakers=args.speakers)
        peak = getattr(process.memory_info(), 'peak_wset', None)
        print(f'Available RAM before/after: {available_before:.2f}/{psutil.virtual_memory().available / 1024**3:.2f} GiB')
        print(f'Peak process working set: {peak / 1024**2:.1f} MiB' if peak else 'Peak process working set: unavailable')
        return 0
    except EmbeddingError as exc:
        print(f'Experiment could not complete: {exc}')
        return 1
    except (OSError, RuntimeError, ValueError):
        print('Experiment could not complete: local model or audio processing failed.')
        return 1
    finally:
        enrollment.clear()
        testing.clear()
        extractor = None
        release_extractor()
        gc.collect()


if __name__ == '__main__':
    raise SystemExit(main())
