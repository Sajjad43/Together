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

To use a future FastAPI backend, set:

```env
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=http://localhost:8000
```

Then restart Vite. The API client uses these endpoints:

- `POST /api/session/start`
- `POST /api/conversation/reflect`
- `POST /api/conversation/skip`
- `POST /api/session/end`

Audio is sent as `FormData` with one `audio_segments` file per valid recording segment. The client does not combine separately encoded pause/resume segments. No API key belongs in this frontend.

## Known limitations

- The waveform is simulated; it is not yet driven by live audio amplitude.
- The mock backend supplies scripted prompts only.
- Recordings are not persistent and are lost on refresh, discard, or session end.
- The future FastAPI service must define authentication, authorization, retention, consent, and server-side privacy controls before any real deployment.

## Deployment

Run `npm.cmd run build`; the deployable static files are created in `dist/`. Host those files on an HTTPS-capable static host and configure the host to serve the single-page app entry point for client routes. HTTPS is required for microphone access outside `localhost`.
