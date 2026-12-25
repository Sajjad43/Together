"""Unit tests for word metadata and decoded recording duration."""
import wave
from types import SimpleNamespace

from transcription import transcriber
from transcription.config import load_model_configuration


def test_word_extraction_preserves_missing_data_and_order(monkeypatch, tmp_path):
    path = tmp_path / 'audio.wav'
    path.write_bytes(b'placeholder')
    monkeypatch.setattr(transcriber, '_duration_and_signal', lambda _: (3.0, True))
    class FakeModel:
        def transcribe(self, *_args, **kwargs):
            assert kwargs['word_timestamps'] is True
            assert kwargs['vad_filter'] is True
            return iter([
                SimpleNamespace(start=0.5, end=1.0, text=' Hello!', words=[SimpleNamespace(word=' Hello!', start=0.5, end=1.0, probability=0.9)]),
                SimpleNamespace(start=1.5, end=2.0, text=' More.', words=None),
                SimpleNamespace(start=2.1, end=2.5, text=' End.', words=[SimpleNamespace(word=' End.', start=None, end=None, probability=None)]),
            ]), SimpleNamespace(language='en')
    monkeypatch.setattr(transcriber, 'load_model', lambda *_args, **_kwargs: FakeModel())
    result = transcriber.transcribe_audio(path, configuration=load_model_configuration(), include_word_timestamps=True)
    assert result.transcript == 'Hello! More. End.'
    assert [word.text for word in result.words] == [' Hello!', ' End.']
    assert result.words[1].start_seconds is None
    assert result.segments_without_words == (1,)


def test_duration_counts_silence_after_signal(tmp_path):
    path = tmp_path / 'audio.wav'
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes((b'\x00\x40' * 1600) + (b'\x00\x00' * 30400))
    duration, signal = transcriber._duration_and_signal(path)
    assert signal
    assert abs(duration - 2.0) < 0.001
