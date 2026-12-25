# Together backend

This folder is the FastAPI foundation for Together. It keeps short-lived session and round state in memory, but does not persist, transcribe, analyze, or forward audio.

## Frontend contract reviewed

The React frontend is prepared to call these future endpoints when `VITE_USE_MOCK_API=false`:

- `POST /api/session/start`
- `POST /api/conversation/reflect`
- `POST /api/conversation/skip`
- `POST /api/session/end`

The reflection endpoint receives multipart `FormData` containing `session_id`, `round_id`, `request_id`, and one or more `audio_segments` files. Every segment is validated by file signature and decoded with PyAV. Temporary files are isolated by session and request, then deleted before the response is returned.

## Available endpoints

- `GET /health` — backend readiness check.
- `POST /api/session/start` — creates an in-memory session and returns question one.
- `POST /api/conversation/reflect` — accepts one or more audio segments and returns the next scripted question.
- `POST /api/conversation/skip` — advances to the next scripted question without audio.
- `POST /api/session/end` — removes the in-memory session.

Sessions expire after 30 minutes. A submitted round cannot be submitted again, and expired or ended sessions return an error rather than being recreated.

## Audio upload lifecycle

1. The React `MediaRecorder` creates a WebM/Opus segment where supported, with WebM, OGG, or MP4 fallbacks.
2. After Done, the frontend sends each pause/resume segment separately as a multipart `audio_segments` field.
3. FastAPI receives `session_id`, `round_id`, `request_id`, and the segments.
4. The backend confirms the session and round are still valid, writes each upload to a unique temporary directory, verifies the file signature, and decodes at least one audio frame with PyAV.
5. The temporary files, upload handles, and empty request directories are removed before the scripted response is returned.

Supported decoded formats are WebM, WAV, MP4, and OGG. Empty, oversized, malformed, unsupported, expired-session, and duplicate-round uploads return an HTTP error. No audio is permanently saved or logged.

## Local transcription integration

The main backend can optionally forward already-validated temporary audio files
to the separate loopback transcription service at `127.0.0.1:8001`. It keeps
the React response unchanged and never returns or logs a raw transcript.

### Optional local speaker diarization

The experimental on-demand worker uses `backend/.venv-diarization` and local
Community-1 model files. It is **disabled by default**. It runs after the
transcription response and before temporary audio cleanup, and creates a
round-scoped in-memory result; it does not expose speaker annotations to the
frontend or persist results. Separate recordings in a round are decoded before
their waveforms are joined; speaker labels are not retained between rounds.

In ignored `backend/.env`, enable it for a local development test with:

```env
TRANSCRIPTION_ENABLED=true
DIARIZATION_ENABLED=true
DIARIZATION_MODE=fixed
DIARIZATION_NUM_SPEAKERS=3
DIARIZATION_MIN_SPEAKERS=1
DIARIZATION_MAX_SPEAKERS=5
DIARIZATION_FALLBACK_TO_AGGREGATE=true
DIARIZATION_TIMEOUT_SECONDS=120
```

`auto` estimates the speaker count without bounds; `fixed` requires a positive
`DIARIZATION_NUM_SPEAKERS`; `range` uses positive min/max settings. Restart the
backend after changing settings. With fallback enabled, a worker failure keeps
the aggregate transcript internally and advances the round; it does not claim
diarization succeeded. With fallback disabled, the round remains retryable.
Set `DIARIZATION_ENABLED=false` to return to the transcription-only flow.

The transcription service must use the updated code with word timestamps
enabled (`WORD_TIMESTAMPS_ENABLED=true`, the default). Restart an older running
instance after updating. The worker is local and on demand; there is no port
8002 service. End Session cancels in-flight work and terminates its worker.
For the default 120-second transcription and 120-second diarization limits,
set `VITE_CONVERSATION_PROCESSING_TIMEOUT_MS=270000` in the frontend's ignored
`.env.local` and restart Vite. Increase it if backend limits are increased.
Use one main backend worker for the in-memory session/worker coordination.

Start the services in separate PowerShell terminals:

```powershell
cd backend
.\.venv-stt\Scripts\python.exe -m uvicorn transcription.service:app --host 127.0.0.1 --port 8001 --workers 1
```

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8010
```

```powershell
cd frontend
npm run dev
```

Stop each service with Ctrl+C in its terminal. `frontend/.env.local` must point
the Vite proxy to the selected main backend port. The existing explicit
development transcript inspector remains separate and must be disabled for
participant sessions.

Copy `.env.example` to a local `.env` file or set these variables in the main
backend terminal before starting it:

```text
TRANSCRIPTION_ENABLED=true
TRANSCRIPTION_SERVICE_URL=http://127.0.0.1:8001
TRANSCRIPTION_TIMEOUT_SECONDS=120
```

When disabled (the default), the prior validation-and-scripted-prompt flow is
preserved. When enabled, the round is reserved, audio is validated, the files
are streamed in their original order to the local service, then the round is
advanced only after a successful transcription. The temporary files are deleted
in either case.

For fictional development audio only, inspect local transcription metrics and
text without changing the family-facing API:

```powershell
python -m services.dev_transcription_check .\transcription\test_audio\fictional.wav
```

For the explicitly opt-in local developer panel, set both values in ignored
`backend/.env` (and enable the matching frontend Vite flag):

```text
TOGETHER_ENV=development
ENABLE_TRANSCRIPTION_DEBUG=true
```

Only successful reflection requests received directly from a loopback peer with
a loopback Host can include the completed-round `development_debug` object;
the response is `Cache-Control: no-store`. Production mode omits it even if
the debug flag is true. The legacy `TRANSCRIPTION_DEBUG_TRANSCRIPTS` setting
is used only if `ENABLE_TRANSCRIPTION_DEBUG` is absent. The panel retains one
round in browser memory, is excluded from production builds, and must not be
used for participant sessions. Do not expose the Vite development proxy to
untrusted users: requests proxied through it originate locally at the backend.

## Setup

This project requires Python 3.12.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Run

```powershell
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Open these local URLs:

- Health check: `http://127.0.0.1:8000/health`
- Interactive API documentation: `http://127.0.0.1:8000/docs`

Stop the server with `Ctrl+C`. Leave the virtual environment with `deactivate`.

## Verify

```powershell
Invoke-WebRequest http://127.0.0.1:8000/health | Select-Object -ExpandProperty Content
```

Expected response:

```json
{"status":"healthy","service":"Together Backend"}
```

## Test endpoints in Swagger

1. Start the server and open `http://127.0.0.1:8000/docs`.
2. Open **POST `/api/session/start`**, click **Try it out**, then **Execute**. Copy the returned `session_id` and `round_id`.
3. Open **POST `/api/conversation/reflect`**, enter the IDs, attach a fictional audio file under `audio_segments`, then execute. It returns the next scripted prompt.
4. Open **POST `/api/conversation/skip`**, enter the session and current round IDs in the JSON body, then execute.
5. Open **POST `/api/session/end`** and submit the session ID to remove it.

Run automated backend tests with:

```powershell
pytest
```

## Safety

`.gitignore` excludes virtual environments, local environment files, credentials, temporary uploads, and common research-recording formats. Do not place API keys, participant data, or recordings in version control.
