# Step 7.9F.3 — Request reliability and conversation recovery

## Outcome

Conversation reflection and skipping now have session-scoped, bounded in-memory idempotency. A retry with the same request ID and same input can recover the successful next prompt without repeating inference; a conflicting reuse or stale round is rejected. Existing 7.9F.2 authorization is retained. **Ready with limitations for controlled Step 7.9F.4 development**, subject to that step's prerequisites; this is not evidence of participant-deployment readiness.

Previously, the server claimed rounds but discarded the completed result, while the frontend generated a new request ID for each retry. A response lost after the server advanced could leave the frontend unable to recover. The previous frontend already stopped microphone tracks, retained recording segments for retries and used attempt-generation checks to ignore late responses; those mechanisms are retained and extended.

## Request lifecycle and idempotency

1. The UI creates one ID per logical Done or Skip action (`frontend/src/services/requestId.ts`); explicit retries reuse it. A fresh recording or a new skip gets a new ID. Ordered, independently encoded segments remain in memory for a recoverable submission retry.
2. The backend checks the existing session token first. For reflection, it reads the ordered audio in bounded chunks and computes an in-memory SHA-256 fingerprint from each segment's length and contents; filenames and MIME declarations are not used in processing identity. It does not store the audio in the recovery record. The normal validation and temporary-file cleanup still run for new processing.
3. Under the existing short session-service lock, `begin_request` checks the ID, operation, round and fingerprint, and claims the round. A concurrent duplicate or competing action gets 409 without additional ML inference. An ID reused with different input, operation or round gets 409. A controlled failure/cancellation releases the claim and keeps a bounded failed record, so only the same input can retry under that ID. The lock is not held during inference.
4. `complete_request` atomically advances the still-active claimed round and stores a copy of the standard next-prompt response. A matching retry returns that response after authorization only while it is still the current next round. Once a later round has advanced, the old response is rejected instead of rolling back the UI. The frontend independently validates session ID and the next round number.
5. Up to 64 processing/failed/completed records are held per active session; non-processing oldest records are evicted when the limit is reached. End, expiry and shutdown clear them. The records hold request metadata, a content-derived fingerprint and standard prompt response only: **no raw audio, voice embeddings, transcript or diagnostic payload**. The fingerprint itself can link identical recordings within memory and is not logged. For public test sessions, the first successful response can include authorized diagnostics, but a recovered response intentionally omits them.

For compatibility, older callers that omit `request_id` receive a fresh server-generated ID for that attempt; they cannot recover a lost response idempotently without supplying and reusing an ID. Requests rejected before their complete payload can be fingerprinted and claimed do not create an ID binding. Entries that are evicted can no longer provide exact-ID conflict detection, though old round submissions remain rejected. Process restart loses both sessions and recovery records. This is not distributed or durable idempotency; use one backend process.

## Recovery and recording

Rapid Done clicks are guarded synchronously. Recording finalization precedes submission; tracks are stopped, processing state is shown, conflicting controls are disabled and End Session remains available. A controlled error lets a family retry, record again or skip; no-speech and invalid input are handled without exposing model details. When a network error, timeout, conflict or unconfirmed gateway failure leaves the server outcome uncertain, only **Try Again** with the original ID and **End Session** are offered until the outcome is resolved. This avoids discarding the only recovery ID and silently starting a conflicting action. A backend-confirmed 503 uses the non-sensitive `X-Together-Retry-State: failed` header; an unmarked gateway 503 remains uncertain. The header is exposed for the already allowed CORS origins, without adding origins.

Audio stays only in browser memory for an explicit retry, and is discarded after success, discard, record again, skip, end or authorization expiry. No automatic repeated resend or browser persistent storage was added. Authorization failures show “Your session is no longer available. Please start a new session.” and clear the pending recording. `useMicrophone` serializes acquisition requests and stops stale streams. The indicator uses an inactive presentation until audio recording actually starts. Mock mode remains supported.

End Session aborts the client request, stops/discards media and calls the authenticated backend end endpoint. The backend invalidates session state, attempts to cancel active tasks, and prevents late work from advancing a removed session. Diarization subprocess cancellation kills and waits for that child; voice worker cancellation stops its process. The separate Whisper service may continue its shielded inference after a timeout or disconnect and clean up later. A network disconnect by itself does not guarantee server cancellation; retrying the same ID is the recovery mechanism. A crash or interrupted end request can leave cleanup to the existing expiry/OS behavior.

## Timeout budgets

- Frontend conversation timeout defaults to **600 seconds**, configurable via `VITE_CONVERSATION_PROCESSING_TIMEOUT_MS`; an invalid or nonpositive value falls back to 600 seconds. The example env was updated; the active `.env` was not changed. Public-audio testing uses 600 seconds.
- Backend transcription client defaults to 120 seconds (`TRANSCRIPTION_TIMEOUT_SECONDS`); the Whisper service has its own default 120-second processing timeout (`TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS`). Diarization defaults to 120 seconds (`DIARIZATION_TIMEOUT_SECONDS`). The voice worker has 120-second write/read waits; startup and waiting for locks are additional.
- These are independent stage/operation limits, not a guaranteed total budget. Queuing, process startup, upload or user-configured values can exceed the frontend timeout; the same-ID retry path handles an uncertain outcome where the session and cache still exist. Existing memory safeguards were not disabled.

## Verification

- Backend: `.venv` `pytest tests -q -p no:cacheprovider` — **99 passed, 2 skipped**. New mocked tests exercise duplicate active/completed submissions, lost response, conflicting IDs and payloads, competing skip/reflection, controlled 503/timeout retry and temp cleanup, independent families, unauthorized recovery, stale rounds, end/expiry/cancellation, and bounded cache cleanup. Public test recovery verifies diagnostics are not cached.
- Frontend: `npm run test` — **41 passed** across 10 test files. Tests cover rapid duplicate clicks, slow/late responses, recording retention and the same retry ID, new IDs after record again or skip, uncertain skip retry, stale response prevention, authorization expiry, microphone serialization and mock/enrollment regressions.
- `npm run build` passed TypeScript and the production Vite build. No real-model inference, real HTTP end-to-end experiment, physical microphone or tablet test was performed for this step. Tests use mocked media/model services and cannot establish device or model performance.

## Files

Created: `backend/tests/test_request_reliability.py`, `frontend/src/services/requestId.ts`, `frontend/src/test/MicrophoneConcurrency.test.tsx`, and this report.

Modified for this step: `backend/main.py`, `backend/routes/conversation.py`, `backend/services/session_service.py`, `backend/tests/test_public_audio_testing.py`; `frontend/.env.example`, `frontend/src/App.tsx`, `components/ConversationControls.tsx`, `components/MicrophoneIndicator.tsx`, `hooks/useMicrophone.ts`, `screens/ConversationScreen.tsx`, `screens/PublicAudioTesting.tsx`, `services/apiConversationService.ts`, `test/App.test.tsx`, and `test/ApiConversationAuthorization.test.ts`. Pre-existing uncommitted 7.9F.2 authorization work and historical reports remain in the working tree.

No database, new service, recognition threshold, ML model, active environment file or production voice-matching setting was changed. Nothing was committed or pushed.
