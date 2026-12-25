"""Ephemeral session-scoped matching, disabled unless explicitly configured."""
import math
import os
from services.voice_profiles import voice_profile_service
from services.voice_worker_client import voice_worker


def load_matching_policy():
    def flag(name, default='false'):
        value = os.getenv(name, default).strip().lower()
        if value not in ('true', 'false'):
            raise ValueError('Invalid voice matching setting.')
        return value == 'true'
    enabled = flag('VOICE_MATCHING_ENABLED')
    calibrated = flag('VOICE_MATCH_CALIBRATED')
    def number(name):
        value = os.getenv(name, '').strip()
        return float(value) if value else None
    similarity = number('VOICE_MATCH_MIN_SIMILARITY')
    margin = number('VOICE_MATCH_MIN_MARGIN')
    speech = number('VOICE_MATCH_MIN_SPEECH_SECONDS')
    for value, lo, hi in ((similarity, -1, 1), (margin, 0, 2), (speech, 0, float('inf'))):
        if value is not None and (not math.isfinite(value) or not lo <= value <= hi):
            raise ValueError('Invalid voice matching threshold.')
    if calibrated and any(value is None for value in (similarity, margin, speech)):
        raise ValueError('A calibrated policy needs all three thresholds.')
    return enabled, {'enabled': enabled and calibrated, 'mode': 'cluster', 'min_similarity': similarity,
                     'min_margin': margin, 'min_speech_seconds': speech, 'allow_single_candidate': False}


async def match_round(session_id, files, intervals):
    enabled, policy = load_matching_policy()
    if not enabled:
        return 'disabled', []
    clean_mode = os.getenv('VOICE_CLEAN_SPEECH_MODE', 'discard').strip().lower()
    if clean_mode not in ('discard', 'subtract'):
        raise ValueError('Invalid clean speech mode.')
    speakers = sorted({item['speaker'] for item in intervals})
    snapshot = voice_profile_service.matching_snapshot(session_id)
    if not snapshot:
        return 'completed', [{'speaker_label': label, 'participant_id': None, 'display_name': None,
                              'match_status': 'NO_ENROLLMENT', 'similarity_score': None, 'confidence_margin': None}
                             for label in speakers]
    try:
        payload = {'operation': 'match', 'paths': [str(file.path) for file in files], 'intervals': intervals,
                   'profiles': [{key: item[key] for key in ('participant_id', 'model_id', 'vector')} for item in snapshot],
                   'policy': policy, 'clean_speech_mode': clean_mode}
        result = await voice_worker.request(payload)
        if not voice_profile_service.snapshot_is_current(session_id, snapshot):
            raise ValueError('Voice profiles changed during processing.')
        by_id = {p['participant_id']: p for p in snapshot}
        items = result['mapping']
        if not isinstance(items, list) or {m['speaker_label'] for m in items} != set(speakers) or len(items) != len(speakers):
            raise ValueError('Invalid voice mapping.')
        allowed = {'MATCHED', 'UNKNOWN', 'UNCERTAIN', 'INSUFFICIENT_AUDIO', 'NO_ENROLLMENT'}
        output = []
        for item in items:
            status, participant = item['match_status'], item['participant_id']
            if status not in allowed or (status == 'MATCHED' and (not policy['enabled'] or participant not in by_id)) or (status != 'MATCHED' and participant is not None):
                raise ValueError('Invalid voice mapping status.')
            for score in (item.get('similarity_score'), item.get('confidence_margin')):
                if score is not None and (not isinstance(score, (int, float)) or not math.isfinite(score)):
                    raise ValueError('Invalid voice score.')
            clean_seconds = item.get('clean_speech_seconds')
            if clean_seconds is not None and (not isinstance(clean_seconds, (int, float)) or not math.isfinite(clean_seconds) or clean_seconds < 0):
                raise ValueError('Invalid clean speech duration.')
            output.append({'speaker_label': item['speaker_label'], 'participant_id': participant,
                           'display_name': by_id[participant]['display_name'] if participant else None,
                           'match_status': status, 'similarity_score': item.get('similarity_score'),
                           'confidence_margin': item.get('confidence_margin'), 'clean_speech_seconds': clean_seconds})
        return 'completed', output
    finally:
        for item in snapshot:
            for index in range(len(item['vector'])):
                item['vector'][index] = 0.0
