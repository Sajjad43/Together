"""Test-only bridge to the actual matcher in the isolated diarization environment."""
import json
import sys

from diarization.voice_matching import Embedding, MatchingPolicy, match_speakers


for line in sys.stdin:
    request = json.loads(line)
    profiles = {p['participant_id']: Embedding(p['vector'], p['model_id'], 'synthetic', 'test', 0)
                for p in request['profiles']}
    speakers = {label: Embedding(vector, request['profiles'][0]['model_id'], 'synthetic', 'test', 2)
                for label, vector in request['speakers'].items()}
    results = match_speakers('test', speakers, profiles, MatchingPolicy(**request['policy']))['matches']
    mapping = [{'speaker_label': label, 'participant_id': m.participant_id if m.reason == 'accepted' else None,
                'match_status': 'MATCHED' if m.reason == 'accepted' else 'UNCERTAIN' if m.reason == 'ambiguous_margin' else 'UNKNOWN',
                'similarity_score': m.best_score, 'confidence_margin': m.margin}
               for label, m in results.items()]
    print(json.dumps({'mapping': mapping}), flush=True)
