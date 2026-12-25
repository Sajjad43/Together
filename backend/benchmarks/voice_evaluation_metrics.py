"""Local evaluation primitives. Cosine scores are not identity probabilities."""
from __future__ import annotations

from collections import Counter, defaultdict
from math import sqrt
from statistics import mean, median

UNKNOWN = 'UNKNOWN'


def ratio(numerator, denominator):
    return {'numerator': numerator, 'denominator': denominator,
            'rate': numerator / denominator if denominator else None}


def wilson_interval(numerator, denominator):
    """Descriptive 95% interval; assumes independent observations."""
    if not denominator:
        return None
    z = 1.959963984540054
    p = numerator / denominator
    d = 1 + z*z/denominator
    center = (p + z*z/(2*denominator))/d
    half = z * sqrt(p*(1-p)/denominator + z*z/(4*denominator**2))/d
    return [max(0., center-half), min(1., center+half)]


def decide(scores, speech_seconds, *, similarity, margin, min_speech, single_candidate=False):
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if not ranked or speech_seconds < min_speech or speech_seconds <= 0:
        return UNKNOWN
    if ranked[0][1] < similarity:
        return UNKNOWN
    if len(ranked) == 1:
        return ranked[0][0] if single_candidate else UNKNOWN
    if ranked[0][1] == ranked[1][1] or ranked[0][1] - ranked[1][1] < margin:
        return UNKNOWN
    return ranked[0][0]


def identification_metrics(rows):
    """Each row contains expected, predicted and enrolled (a bool)."""
    counts = Counter()
    confusion = defaultdict(Counter)
    for row in rows:
        expected, predicted, enrolled = row['expected'], row['predicted'], row['enrolled']
        truth = expected if enrolled else UNKNOWN
        confusion[truth][predicted] += 1
        if enrolled:
            outcome = 'enrolled_rejected' if predicted == UNKNOWN else 'enrolled_correct' if predicted == expected else 'enrolled_incorrect'
        else:
            outcome = 'unknown_rejected' if predicted == UNKNOWN else 'unknown_accepted'
        counts[outcome] += 1
    n = len(rows)
    enrolled_n = counts['enrolled_correct'] + counts['enrolled_incorrect'] + counts['enrolled_rejected']
    unknown_n = counts['unknown_rejected'] + counts['unknown_accepted']
    accepted = counts['enrolled_correct'] + counts['enrolled_incorrect'] + counts['unknown_accepted']
    metrics = {
        'correct_identification_rate': ratio(counts['enrolled_correct'], n),
        'incorrect_identification_rate': ratio(counts['enrolled_incorrect'] + counts['unknown_accepted'], n),
        'unknown_rejection_rate': ratio(counts['enrolled_rejected'] + counts['unknown_rejected'], n),
        'unknown_false_acceptance_rate': ratio(counts['unknown_accepted'], unknown_n),
        'enrolled_false_rejection_rate': ratio(counts['enrolled_rejected'], enrolled_n),
        'accepted_identification_precision': ratio(counts['enrolled_correct'], accepted),
        'identification_coverage': ratio(accepted, n),
    }
    for metric in metrics.values():
        metric['wilson_95_if_independent'] = wilson_interval(metric['numerator'], metric['denominator'])
    return {'total': n, 'counts': {key: counts[key] for key in ('enrolled_correct', 'enrolled_incorrect',
             'enrolled_rejected', 'unknown_rejected', 'unknown_accepted')},
            'metrics': metrics, 'confusion_matrix': {k: dict(v) for k, v in confusion.items()}}


def score_summary(values, *, minimum=-1., maximum=1.):
    if not values:
        return None
    ordered = sorted(values)
    # Fixed-width bins make different data sets comparable. 1.0 enters the last bin.
    bins = [0] * 10
    for value in ordered:
        bins[min(9, max(0, int((value - minimum) / (maximum - minimum) * 10)))] += 1
    return {'count': len(values), 'min': ordered[0], 'max': ordered[-1], 'mean': mean(values),
            'median': median(values), 'histogram_edges': [minimum + (maximum-minimum)*i/10 for i in range(11)], 'histogram_counts': bins}


def conversation_durations(reference, predicted):
    """Compare participant intervals; overlap excluded, boundary tolerance 0 s.

    Union timeline is partitioned at every boundary. A multi-speaker reference
    span is reported separately and excluded from identification denominators.
    Predicted overlap is ambiguous and counted as unassigned. False-alarm speech
    outside reference is reported separately. Durations are wall-clock seconds.
    """
    if not reference:
        return None
    for row in reference + predicted:
        if row['start'] < 0 or row['end'] <= row['start']:
            raise ValueError('Invalid interval.')
    boundaries = sorted({x for row in reference + predicted for x in (row['start'], row['end'])})
    totals = Counter()
    confusion = defaultdict(Counter)
    for a, b in zip(boundaries, boundaries[1:]):
        midpoint, duration = (a+b)/2, b-a
        refs = {r['participant_id'] for r in reference if r['start'] <= midpoint < r['end']}
        preds = {r['participant_id'] for r in predicted if r['start'] <= midpoint < r['end'] and r['participant_id'] != UNKNOWN}
        flagged = any(r.get('overlap', False) for r in reference if r['start'] <= midpoint < r['end'])
        if len(refs) > 1 or flagged:
            totals['overlap_excluded'] += duration
        elif not refs:
            if preds:
                totals['false_alarm'] += duration
        else:
            expected = next(iter(refs))
            actual = next(iter(preds)) if len(preds) == 1 else UNKNOWN
            outcome = 'unassigned' if actual == UNKNOWN else 'correct' if actual == expected else 'incorrect'
            totals[outcome] += duration
            confusion[expected][actual] += duration
    return {'seconds': {key: totals[key] for key in ('correct', 'incorrect', 'unassigned', 'overlap_excluded', 'false_alarm')},
            'confusion_seconds': {k: dict(v) for k, v in confusion.items()},
            'policy': 'reference overlap excluded; predicted overlap UNKNOWN; zero boundary tolerance'}
