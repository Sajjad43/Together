"""Lightweight fictional-text checks; no model or research audio is used."""
import json
import pytest

from services.transcription_client import TranscriptionResult, TranscriptSegment, TranscriptWord
from services.transcription_client import TranscriptionUnavailableError, _service_url
from services.transcript_alignment import align_transcript, human_readable, llm_ready, scope_intervals, structured_json


def transcript(segments, words=(), durations=(4.0,), text=None, missing=()):
    return TranscriptionResult('completed', 'en', sum(durations), .1,
        text if text is not None else ' '.join(segment.text for segment in segments), tuple(segments), tuple(words), tuple(durations), tuple(missing))


def match(label, participant='internal-id', name='Father', status='MATCHED'):
    return {'speaker_label': label, 'participant_id': participant, 'display_name': name, 'match_status': status}


def test_word_changes_and_confirmed_identity_preserve_exact_text():
    data = transcript([TranscriptSegment(1, 0., 3., 'Hello there!')], [
        TranscriptWord(1, 0, ' Hello', .1, .7, .9), TranscriptWord(1, 0, ' there!', 1.2, 1.8, .9)])
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': .8}, {'speaker': 'B', 'start': 1., 'end': 2.}], (4.,))
    result = align_transcript('secret-session', 'R1', data, intervals, [match('segment_01::A'), match('segment_01::B', 'other-id', 'Daughter')])
    assert ''.join(x.text for x in result.utterances) == data.transcript
    assert [x.speaker_label for x in result.utterances] == ['A', 'B']
    assert [x.participant_id for x in result.utterances] == ['internal-id', 'other-id']
    assert human_readable(result, authorized=True) == 'Father: Hello\nDaughter: there!'
    with pytest.raises(PermissionError): human_readable(result)
    llm = llm_ready(result, {'internal-id': 'P01', 'other-id': 'P02'})
    assert llm == 'P01: Hello\nP02: there!'
    assert all(value not in llm for value in ('Father', 'Daughter', 'secret-session', 'internal-id'))
    payload = json.loads(structured_json(result))
    assert payload['utterances'][0]['segment_id'] == 'segment_01'
    assert 'Hello' not in repr(result)


def test_overlap_is_ambiguous_and_text_never_duplicated():
    data = transcript([TranscriptSegment(1, 0., 2., 'Together.')], [TranscriptWord(1, 0, ' Together.', .5, 1.5, .9)])
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': 2.}, {'speaker': 'B', 'start': .75, 'end': 1.25}], (4.,))
    result = align_transcript('s', 'r', data, intervals, [match('segment_01::A')])
    word = result.utterances[0]
    assert word.text == 'Together.' and word.overlapping_speech and word.attribution_status == 'AMBIGUOUS'
    assert word.speaker_label is None and word.participant_id is None and word.candidate_speakers == ('A', 'B')


def test_missing_words_uses_whole_segment_and_never_invents_split():
    data = transcript([TranscriptSegment(1, 0., 3., 'Hello again.')], missing=((1, 0),))
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': 1.5}, {'speaker': 'B', 'start': 1.5, 'end': 3.}], (4.,))
    result = align_transcript('s', 'r', data, intervals, [])
    assert len(result.utterances) == 1 and result.utterances[0].text == 'Hello again.'
    assert result.utterances[0].attribution_status == 'AMBIGUOUS'
    assert not result.utterances[0].overlapping_speech


def test_paused_recordings_scope_speaker_labels_and_keep_round_isolation():
    data = transcript([TranscriptSegment(1, 0., 1., 'One.'), TranscriptSegment(2, 2., 3., 'Two.')], durations=(2., 2.))
    intervals = scope_intervals([{'speaker': 'SPEAKER_00', 'start': 0., 'end': 1.}, {'speaker': 'SPEAKER_00', 'start': 2., 'end': 3.}], (2., 2.))
    result = align_transcript('s', 'r2', data, intervals, [match('segment_01::SPEAKER_00')])
    assert [u.segment_id for u in result.utterances] == ['segment_01', 'segment_02']
    assert [u.participant_id for u in result.utterances] == ['internal-id', None]
    assert ''.join(u.text for u in result.utterances) == 'One. Two.'
    assert 'Unknown_01: Two.' in llm_ready(result, {'internal-id': 'P01'})
    prior = align_transcript('s', 'r1', transcript([TranscriptSegment(1, 0., 1., 'Previous.')]), [], [])
    assert 'Previous.' not in llm_ready(result) and 'Two.' not in llm_ready(prior)


def test_merging_gap_and_source_references():
    data = transcript([TranscriptSegment(1, 0., .5, 'First.'), TranscriptSegment(1, .8, 1.2, 'Second.')])
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': 2.}], (4.,))
    merged = align_transcript('s', 'r', data, intervals, [], merge_gap_seconds=.5)
    assert len(merged.utterances) == 1 and merged.utterances[0].text == 'First. Second.'
    assert len(merged.utterances[0].source_references) == 2
    separated = align_transcript('s', 'r', data, intervals, [], merge_gap_seconds=.1)
    assert len(separated.utterances) == 2


def test_incomplete_words_and_invalid_timestamps_never_lose_text():
    data = transcript([TranscriptSegment(1, 0., 1., 'Hello world.')], [TranscriptWord(1, 0, ' Hello', .1, .5, .9)])
    assert align_transcript('s', 'r', data, [], []).utterances[0].text == 'Hello world.'
    mismatch = transcript([TranscriptSegment(1, 0., 1., 'Partial')], text='Original whole text')
    assert align_transcript('s', 'r', mismatch, [], []).utterances[0].text == 'Original whole text'
    bad = transcript([TranscriptSegment(1, 0., 1., 'Hi.')], [TranscriptWord(1, 0, ' Hi.', 10., 11., .9)])
    result = align_transcript('s', 'r', bad, [], [])
    assert result.utterances[0].attribution_status == 'UNKNOWN' and result.utterances[0].text == 'Hi.'


def test_uncertain_match_never_exposes_participant_or_name():
    data = transcript([TranscriptSegment(1, 0., 1., 'Hi.')])
    intervals = scope_intervals([{'speaker': 'A', 'start': 0., 'end': 1.}], (4.,))
    result = align_transcript('s', 'r', data, intervals, [match('segment_01::A', 'P01', 'Private Name', 'UNCERTAIN')])
    assert result.utterances[0].participant_id is None and result.utterances[0].display_name is None
    assert 'Private Name' not in llm_ready(result)


def test_external_transcription_service_is_rejected(monkeypatch):
    monkeypatch.setenv('TRANSCRIPTION_SERVICE_URL', 'http://example.org:8001')
    with pytest.raises(TranscriptionUnavailableError): _service_url()
    monkeypatch.setenv('TRANSCRIPTION_SERVICE_URL', 'http://127.0.0.1:8001')
    assert _service_url() == 'http://127.0.0.1:8001'
