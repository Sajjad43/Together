"""Choose experimental policy on calibration trials only, never evaluation."""
from itertools import product
from benchmarks.voice_evaluation_metrics import decide, identification_metrics


def calibrate(trials, similarities, margins, durations, *, max_unknown_far, single_candidate=False):
    if not trials or any(t.get('split') != 'calibration' for t in trials):
        raise ValueError('Calibration requires calibration trials only.')
    if not any(t['enrolled'] for t in trials) or not any(not t['enrolled'] for t in trials):
        raise ValueError('Calibration requires both enrolled and unenrolled speakers.')
    if not 0 <= max_unknown_far <= 1 or not similarities or not margins or not durations:
        raise ValueError('Provide candidate grids and a valid maximum unknown false acceptance rate.')
    eligible = []
    for similarity, margin, duration in product(similarities, margins, durations):
        if not (-1 <= similarity <= 1 and 0 <= margin <= 2 and duration >= 0):
            raise ValueError('Invalid candidate threshold.')
        rows = [{**trial, 'predicted': decide(trial['scores'], trial['speech_seconds'], similarity=similarity,
                 margin=margin, min_speech=duration, single_candidate=single_candidate)} for trial in trials]
        metrics = identification_metrics(rows)
        far = metrics['metrics']['unknown_false_acceptance_rate']['rate']
        if far is not None and far <= max_unknown_far:
            eligible.append((metrics['counts']['enrolled_correct'], -metrics['counts']['enrolled_incorrect'],
                             -metrics['counts']['unknown_accepted'], similarity, margin, duration, metrics))
    if not eligible:
        return None
    best = max(eligible, key=lambda v: v[:6])
    return {'similarity': best[3], 'margin': best[4], 'min_speech': best[5],
            'single_candidate': single_candidate, 'calibration': best[6], 'eligible_candidates': len(eligible)}
