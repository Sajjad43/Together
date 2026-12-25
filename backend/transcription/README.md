# Together local transcription environment

Word timing is enabled by default (`WORD_TIMESTAMPS_ENABLED=true`); set it to
`false` in the transcription service's environment to disable it. The internal
service returns ordered words with uploaded-file and transcription-segment
indices. Missing times remain null; they are not estimated. Uploaded recordings
are placed consecutively on an active-audio timeline, excluding pause time.
The development-only command below prints sensitive transcript text to the
terminal; use a suitable test recording and do not save its output:

```powershell
cd backend
.\.venv-stt\Scripts\python.exe -m transcription.test_word_timestamps_dev "C:\path\test.mp3"
```

This folder is an isolated local Faster-Whisper workspace. It is not connected
to FastAPI, does not store recordings or transcripts, and never sends family
audio anywhere.

## Why it is separate

The working API environment is `backend/.venv`. Faster-Whisper and its native
dependencies are installed only in `backend/.venv-stt`, so transcription
experiments cannot change the known-working FastAPI, PyAV validation, or test
environment.

## Activate it in Windows PowerShell

From the project root:

```powershell
cd backend
.\.venv-stt\Scripts\Activate.ps1
```

Confirm that the correct Python is active:

```powershell
python transcription\check_environment.py
python -m pip check
```

The Python executable in the report must end in
`backend\.venv-stt\Scripts\python.exe`.

Leave the transcription environment with:

```powershell
deactivate
```

## Reinstall the tested packages

Use the transcription environment's interpreter explicitly when installing:

```powershell
.\.venv-stt\Scripts\python.exe -m pip install -r transcription\requirements-stt.txt
```

## Current limits

- The local `tiny.en` model was downloaded to `models` by the smoke test. It is
  ignored by Git and can be deleted safely to reclaim disk space; it will be
  downloaded again on the next smoke-test run.
- No participant audio should be placed in `test_audio`; its contents are
  ignored by Git. Use only fictional test material in a later step.
- CPU INT8 is the intended mode on this non-NVIDIA machine.
- `models`, `.cache`, `tmp`, and `output` are ignored so future model files,
  temporary files, and generated transcripts are not version controlled.
- This environment is not connected to FastAPI yet.

## Tested compatibility note

Faster-Whisper `1.2.1` currently needs PyAV below version 19 when decoding a
file path. This environment pins `av==18.1.1`; do not upgrade that package on
its own until Faster-Whisper publishes a compatible release.

## Local smoke test

Run this from `backend` after activating `.venv-stt`:

```powershell
python transcription\smoke_test.py
```

On its first run, Faster-Whisper downloads the `tiny.en` model to
`transcription/models`, which is ignored by Git. The script generates a
temporary WAV using Windows' local speech engine, transcribes it with CPU INT8,
prints the result, and deletes that WAV before it exits. It does not use
participant audio, save a transcript, call FastAPI, or upload audio.

You can supply a fictional local file later if needed:

```powershell
python transcription\smoke_test.py --audio .\transcription\test_audio\fictional.wav
```

## Model initialization configuration

The downloader and reusable loader use safe CPU-only defaults for this laptop:

```text
TOGETHER_STT_MODEL_NAME=tiny.en
TOGETHER_STT_DEVICE=cpu
TOGETHER_STT_COMPUTE_TYPE=int8
TOGETHER_STT_CPU_THREADS=4
TOGETHER_STT_NUM_WORKERS=1
TOGETHER_STT_BEAM_SIZE=1
TOGETHER_STT_LANGUAGE=en
TOGETHER_STT_MODEL_CACHE=backend/transcription/models
```

Run the initialization test from `backend`:

```powershell
python -m transcription.download_model
```

It downloads `Systran/faster-whisper-tiny.en` only if necessary, loads it in
offline-only mode from the ignored local cache, and prints its location, size,
load time, available memory before and after loading, and singleton reuse
result. It does not send or process audio and does not call FastAPI.

## Standalone local transcription test

The reusable `transcribe_audio(audio_path)` function returns structured data and
does not print or save a transcript. The separate development command below is
the only component that prints the transcript:

```powershell
python -m transcription.test_transcription --generate-fictional-audio
```

The command creates fictional speech with the offline Windows speech engine in
the system temporary directory, transcribes it with the cached `tiny.en` model,
prints a JSON result, and deletes the temporary WAV. It does not use participant
audio, upload audio, save a transcript, or call FastAPI.

## Local transcription service

The service runs separately from the main FastAPI backend. It uses only the
isolated `.venv-stt` environment and listens only on `127.0.0.1:8001`.
It is not for direct browser or React access.

```powershell
cd <project-root>\backend
.\.venv-stt\Scripts\Activate.ps1
python -m uvicorn transcription.service:app --host 127.0.0.1 --port 8001 --workers 1
```

Stop it with `Ctrl+C` in that terminal. Do not use `--reload` for normal
service operation because it can load an additional model process.

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:8001/health
```

The service loads the cached model once at startup and runs offline-only after
startup. It accepts ordered multipart fields named `audio_segments`, transcribes
them one at a time, and adjusts later timestamps by prior active-segment
durations. Files are stored only in a request-specific temporary directory and
are deleted on success, failure, cancellation, or after a timed-out worker
finishes.

To require an internal caller secret, set it only in the service terminal:

```powershell
$env:TOGETHER_STT_SHARED_SECRET = "replace-with-a-local-secret"
```

Then callers must send it as `X-Together-Internal-Secret`. Never place it in a
frontend file or Git-tracked configuration.

Run mocked service tests:

```powershell
python -m pytest transcription\test_service.py -q
```

Run the real fictional-audio service smoke test:

```powershell
$env:TOGETHER_RUN_STT_SMOKE = "1"
python -m pytest transcription\test_service.py -q
Remove-Item Env:TOGETHER_RUN_STT_SMOKE
```

To test a fictional local recording that you provide yourself, place it in the
ignored `transcription/test_audio` folder and run:

```powershell
python -m transcription.test_transcription .\transcription\test_audio\fictional.wav
```

## Local performance benchmark

Benchmark one or more fictional local recordings without saving their audio or
transcripts:

```powershell
python -m transcription.benchmark .\transcription\test_audio\fictional-15s.wav .\transcription\test_audio\fictional-30s.wav
```

The benchmark measures actual decoded duration, cold model-load time, a warm-up
request, warm transcription time, real-time factor, decoder timing, memory,
segments, words, and whether each request fits the frontend's 20-second
timeout. It stores only non-sensitive metrics in the ignored
`transcription/output/benchmark_metrics.csv` file.

For a quick fictional smoke benchmark without retaining audio:

```powershell
python -m transcription.benchmark --generate-fictional-audio
```

Add an optional local reference transcript for one sample to calculate WER. The
reference text is used in memory only and is not saved in the CSV:

```powershell
python -m transcription.benchmark .\transcription\test_audio\fictional-15s.wav --reference 1=.\transcription\test_audio\fictional-15s-reference.txt
```
