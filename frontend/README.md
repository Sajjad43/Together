# Together frontend

Together is a landscape-tablet React prototype for guided family health conversations. It records each discussion round in the browser, keeps audio in memory only, and currently uses a simulated backend by default.

## Architecture

- `src/screens/` contains page-level views: welcome, conversation, and end screens.
- `src/components/` contains reusable presentation and control components. `ConversationControls` owns the visible controls; `MicrophoneIndicator` reflects actual recorder state.
- `src/hooks/` contains stateful browser integrations. `useConversation` manages the screen state machine, `useMicrophone` owns the `MediaStream`, and `useAudioRecorder` manages valid in-memory `MediaRecorder` segments.
- `src/services/` defines the shared conversation-service contract, the local mock service, and the future FastAPI client.
- `src/types/` contains shared request, response, audio-segment, and service types.
- `src/test/` contains Vitest/React Testing Library tests with mocked microphone and recorder APIs.

## Install and run

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open the local URL shown by Vite, normally `http://127.0.0.1:5173/`. Stop the server with `Ctrl+C` in its terminal.

## Tests and production build

```powershell
npm.cmd test
npm.cmd run build
```

The automated tests mock `getUserMedia`, media tracks, and `MediaRecorder`. They cover the core start → record → done → processing → next prompt cycle, pause/resume, discard, skip, end session, and an ignored late response after ending a session.

## Testing recording manually

Automated tests cannot verify a physical microphone, browser permission UI, actual encoded audio quality, or touch ergonomics. On a tablet or desktop browser:

1. Start the development server on `localhost` or HTTPS.
2. Open the app and tap **Start Conversation**.
3. Allow microphone access.
4. Use a fictional test conversation. Tap **Pause**, then **Resume**, and verify that the microphone indicator becomes active only while capture is active.
5. Tap **Done** and use the development-only audio check panel to play the latest finished audio segment.
6. Test **Discard Recording**, **Skip Question**, **End Session**, and backgrounding the browser. Confirm no browser microphone indicator remains after each privacy action.

## Backend configuration

Copy `.env.example` to a local `.env` file. Mock mode is the default:

```env
VITE_USE_MOCK_API=true
```

To use the local FastAPI backend, set:

```env
VITE_USE_MOCK_API=false
VITE_BACKEND_PROXY_TARGET=http://127.0.0.1:8000
VITE_CONVERSATION_PROCESSING_TIMEOUT_MS=135000
```

Vite forwards browser requests beginning with `/api` to that target. This avoids
cross-origin browser requests during development. Then restart Vite. The API
client uses these endpoints:

- `POST /api/session/start`
- `POST /api/conversation/reflect`
- `POST /api/conversation/skip`
- `POST /api/session/end`

Audio is sent as `FormData` with one `audio_segments` file per valid recording segment. The client does not combine separately encoded pause/resume segments. No API key belongs in this frontend.

`VITE_CONVERSATION_PROCESSING_TIMEOUT_MS` applies only to the Done/upload path.
Its default is 135 seconds, which is longer than the main backend's 120-second
development transcription timeout and leaves a small local-network margin.
Start, Skip, and End Session retain shorter request timeouts.

## Transcription recovery

After **Done**, Together stops the microphone immediately, shows the gray
microphone, and displays **Preparing your next question…** while the backend
transcribes the recording. The family never sees the transcript.

If preparation fails, Together keeps only the unsent recording blobs in memory
for the current page session. It offers **Try Again**, **Record Again**, **Skip
Question**, and **End Session**. A successful response clears those blobs from
memory. No recordings or transcripts are placed in browser storage or logged to
the console.

## Local development transcript inspector

The family-facing app does not show or retain transcription text. For a local
development check only, enable both ignored local configuration files:

```env
# backend/.env
TOGETHER_ENV=development
ENABLE_TRANSCRIPTION_DEBUG=true

# frontend/.env.local
VITE_SHOW_TRANSCRIPTION_DEBUG=true
```

After restarting both servers, open the collapsed **Developer Panel** below the
conversation screen. After Done completes, it shows the completed round, with
separate transcript, speaker, participation and performance tabs. It keeps one
round in page memory only; use **Clear Results**, end the session, or refresh
the page to remove it. Vite excludes the panel from production builds. The old
`VITE_DEV_TRANSCRIPT_DEBUG` is recognized only when the preferred setting is
absent. To disable it, set `VITE_SHOW_TRANSCRIPTION_DEBUG=false` and
`ENABLE_TRANSCRIPTION_DEBUG=false`, then restart both servers. Never enable
these settings for participant sessions or a deployed application.

## Run the frontend and backend together

Open two VS Code terminals.

In the first terminal, start FastAPI:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

In the second terminal, start Vite:

```powershell
cd frontend
npm.cmd run dev
```

Open the Vite address, normally `http://127.0.0.1:5173`. Keep
`VITE_USE_MOCK_API=false` in `frontend/.env.local`. Stop either server with
`Ctrl+C` in its own terminal.

## Known limitations

- The waveform is simulated; it is not yet driven by live audio amplitude.
- The mock backend supplies scripted prompts only.
- Recordings are not persistent and are lost on refresh, discard, or session end.
- The future FastAPI service must define authentication, authorization, retention, consent, and server-side privacy controls before any real deployment.

## Deployment

Run `npm.cmd run build`; the deployable static files are created in `dist/`. Host those files on an HTTPS-capable static host and configure the host to serve the single-page app entry point for client routes. HTTPS is required for microphone access outside `localhost`.
