"""Standalone, session-scoped voice matching. Scores are not probabilities.

No model inference, storage, logging, or identity decisions occur on import.
Preprocessing provenance is supplied explicitly by the caller; matching labels
do not establish that an embedding pipeline has been empirically validated.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from diarization.voice_embedding import VoiceEmbedding, normalize_embedding
from diarization.voice_similarity import cosine_similarity

UNKNOWN = 'UNKNOWN'


@dataclass(frozen=True)
class Embedding:
    vector: Any = field(repr=False)
    model_id: str
    preprocessing_id: str
    session_id: str
    speech_seconds: float


@dataclass(frozen=True)
class MatchingPolicy:
    enabled: bool = False
    mode: str = 'cluster'
    min_similarity: float | None = None
    min_margin: float | None = None
    min_speech_seconds: float | None = None
    # A margin is impossible with one candidate, so require an explicit opt-in.
    allow_single_candidate: bool = False

    def __post_init__(self):
        if self.mode not in ('cluster', 'segment'):
            raise ValueError('Invalid matching mode.')
        for value, lo, hi in ((self.min_similarity, -1, 1), (self.min_margin, 0, 2), (self.min_speech_seconds, 0, float('inf'))):
            if value is not None and (not math.isfinite(value) or not lo <= value <= hi):
                raise ValueError('Invalid matching policy.')

    @classmethod
    def from_environment(cls):
        def number(name):
            value = os.getenv(name, '').strip()
            return float(value) if value else None
        raw = os.getenv('VOICE_MATCHING_ENABLED', 'false').strip().lower()
        if raw not in ('true', 'false'):
            raise ValueError('VOICE_MATCHING_ENABLED must be true or false.')
        return cls(enabled=raw == 'true', mode=os.getenv('VOICE_MATCHING_MODE', 'cluster').strip().lower(),
                   min_similarity=number('VOICE_MATCH_MIN_SIMILARITY'), min_margin=number('VOICE_MATCH_MIN_MARGIN'),
                   min_speech_seconds=number('VOICE_MATCH_MIN_SPEECH_SECONDS'))


@dataclass(frozen=True)
class Match:
    speaker: str
    participant_id: str
    best_participant_id: str | None
    best_score: float | None
    second_participant_id: str | None
    second_score: float | None
    margin: float | None
    reason: str
    strategy: str
    potentially_mixed: bool = False


def _validate(value: Embedding, session_id: str):
    if not session_id or value.session_id != session_id:
        raise ValueError('Embedding belongs to a different or missing session.')
    if not value.model_id or not value.preprocessing_id:
        raise ValueError('Embedding provenance is missing.')
    if not math.isfinite(value.speech_seconds) or value.speech_seconds < 0:
        raise ValueError('Invalid speech duration.')
    # Existing model utility validates finite, nonzero vectors.
    try:
        raw = np.asarray(value.vector)
        if raw.ndim != 1:
            raise ValueError('Embedding must be a one-dimensional vector.')
        vector = normalize_embedding(raw)
    except (TypeError, OverflowError) as exc:
        raise ValueError('Invalid embedding vector.') from exc
    return VoiceEmbedding(vector, value.model_id, value.speech_seconds, 0)


def match_speakers(session_id: str, speakers: dict[str, Embedding], profiles: dict[str, Embedding], policy: MatchingPolicy):
    """Rank all compatible candidates; return only policy-approved identities.

    The caller must supply current-round embeddings and currently enrolled,
    session-scoped profiles. A shared provenance ID is necessary but is not
    evidence that scores or thresholds have been calibrated.
    """
    prepared_profiles = {key: _validate(value, session_id) for key, value in profiles.items()}
    prepared_speakers = {key: _validate(value, session_id) for key, value in speakers.items()}
    matrix, decisions = {}, {}
    for speaker, voice in speakers.items():
        scores = {}
        for participant, profile in profiles.items():
            if voice.model_id != profile.model_id or voice.preprocessing_id != profile.preprocessing_id:
                raise ValueError('Embedding model or preprocessing is incompatible.')
            # Uses the existing same-model cosine implementation and dimension check.
            scores[participant] = cosine_similarity(prepared_speakers[speaker], prepared_profiles[participant])
        matrix[speaker] = scores
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        best_id, best = ranked[0] if ranked else (None, None)
        second_id, second = ranked[1] if len(ranked) > 1 else (None, None)
        margin = best - second if second is not None else None
        if voice.speech_seconds <= 0:
            reason = 'no_usable_speech'
        elif not ranked:
            reason = 'no_enrolled_profiles'
        elif not policy.enabled:
            reason = 'matching_disabled'
        elif policy.min_similarity is None or policy.min_margin is None or policy.min_speech_seconds is None:
            reason = 'thresholds_unavailable'
        elif voice.speech_seconds < policy.min_speech_seconds:
            reason = 'insufficient_speech'
        elif best < policy.min_similarity:
            reason = 'low_similarity'
        elif second is None and not policy.allow_single_candidate:
            reason = 'no_second_candidate'
        elif margin is not None and margin < policy.min_margin:
            reason = 'ambiguous_margin'
        else:
            reason = 'accepted'
        decisions[speaker] = Match(speaker, best_id if reason == 'accepted' else UNKNOWN, best_id, best,
                                   second_id, second, margin, reason, policy.mode)
    return {'matrix': matrix, 'matches': decisions}


def match_session_speakers(profile_service, session_id: str, speakers: dict[str, Embedding], policy: MatchingPolicy, *, preprocessing_by_participant: dict[str, str]):
    """Read current enrolled profiles under their session lock; retain no views.

    Profile storage does not record preprocessing provenance. The caller must
    independently verify and provide it; missing provenance fails closed.
    """
    sessions = profile_service._sessions
    with sessions._lock:
        session = sessions._get_active_session(session_id)
        profiles = {}
        for participant, profile in session.voice_profiles.items():
            if getattr(profile.status, 'value', profile.status) != 'ENROLLED':
                continue
            if profile.session_id != session_id:
                raise ValueError('Profile belongs to a different session.')
            provenance = preprocessing_by_participant.get(participant, '')
            profiles[participant] = Embedding(profile.embedding_view(), profile.model_id or '', provenance, session_id, 0)
        return match_speakers(session_id, speakers, profiles, policy)


def extract_segments(audio, intervals, extractor, *, session_id: str, preprocessing_id: str, min_seconds: float):
    """Extract clean, non-overlapping individual intervals on the same timeline.

    Call only on one current round. All overlapping intervals are conservatively
    excluded, including partially overlapping ones. The source remains unchanged.
    """
    from diarization.voice_embedding import EmbeddingError, prepare_waveform
    if not math.isfinite(min_seconds) or min_seconds <= 0:
        raise ValueError('A positive experimental segment minimum is required.')
    waveform = prepare_waveform(audio)
    result = []
    for item in intervals:
        start, end, speaker = item['start'], item['end'], item['speaker']
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise ValueError('Invalid speaker interval.')
        overlap = any(other['speaker'] != speaker and max(start, other['start']) < min(end, other['end']) for other in intervals)
        reason = 'overlap' if overlap else 'short' if end - start < min_seconds else None
        embedding = None
        if reason is None:
            try:
                voice = extractor.extract_interval(waveform, start, end)
                embedding = Embedding(voice.vector, voice.model_id, preprocessing_id, session_id, end - start)
            except EmbeddingError:
                reason = 'unusable_audio'
        result.append({'speaker': speaker, 'start': start, 'end': end, 'embedding': embedding, 'reason': reason})
    return result


def match_segments(session_id: str, segments: list[dict], profiles: dict[str, Embedding], policy: MatchingPolicy):
    """Evaluate extracted segments independently, preserving skipped intervals."""
    segment_policy = replace(policy, mode='segment')
    results = []
    for segment in segments:
        value = segment.get('embedding')
        if value is None:
            results.append({'speaker': segment['speaker'], 'start': segment['start'], 'end': segment['end'],
                            'reason': segment.get('reason') or 'unusable_audio', 'match': None})
            continue
        result = match_speakers(session_id, {segment['speaker']: value}, profiles, segment_policy)
        match = result['matches'][segment['speaker']]
        results.append({'speaker': segment['speaker'], 'start': segment['start'], 'end': segment['end'],
                        'reason': match.reason, 'match': match, 'scores': result['matrix'][segment['speaker']]})
    return results


def flag_mixed_clusters(cluster_matches: dict[str, Match], segment_matches: list[Match]):
    """Conflicting accepted segment matches invalidate the whole-cluster match."""
    accepted = {}
    for match in segment_matches:
        if match.participant_id != UNKNOWN and match.reason == 'accepted':
            accepted.setdefault(match.speaker, set()).add(match.participant_id)
    return {speaker: replace(match, participant_id=UNKNOWN, reason='potentially_mixed', potentially_mixed=True)
            if len(accepted.get(speaker, ())) > 1 else match for speaker, match in cluster_matches.items()}


def annotate_transcript(aggregate_transcript: str, turns: list[dict], matches: dict[str, Match]):
    annotated = []
    for turn in turns:
        speaker = turn['speaker']
        match = matches.get(speaker)
        participant = match.participant_id if match else UNKNOWN
        annotated.append({**turn, 'anonymous_speaker_id': speaker, 'participant_id': participant,
                          'matching_status': match.reason if match else 'no_match',
                          'matching_strategy': match.strategy if match else None,
                          'matching_uncertain': participant == UNKNOWN,
                          'alignment_uncertain': bool(turn.get('uncertain', False))})
    return {'aggregate_transcript': aggregate_transcript, 'turns': annotated}
