# Implementation status and API contract

Classification is based on code and tests, not an assertion of deployment safety. “Partially verified” means observed code and/or simulated tests but missing the indicated real conditions. Historical reports are not new tests.

## Frontend and lifecycle

| Feature | Status | Evidence / gap |
|---|---|---|
| Welcome, prompt, scripted session, controls, loading/error UI | Implemented, partially verified | `screens/WelcomeScreen.tsx`, `ConversationScreen.tsx`, `App.tsx`, `hooks/useConversation.ts`, `test/App.test.tsx`; no actual tablet/browser run. |
| Participant create/edit/remove, voice enrollment, re-enroll, skip, progress | Implemented, partially verified | `components/SessionEnrollmentFlow.tsx`, `apiVoiceEnrollmentService.ts`, `routes/voice.py`, `test/LiveEnrollmentApp.test.tsx`, `test/SessionEnrollmentFlow.test.tsx`; component tests mock media/backend. Historical real P01 file enrollment succeeded only. |
| Practice enrollment / conversation | Mock or placeholder by design | `VoiceEnrollmentFlow.tsx`, `mockVoiceEnrollmentService.ts`, `mockConversationService.ts`; chosen by `conversationService.ts` when mock flag is not false. It is not evidence of backend inference. |
| Physical recording, indicator, pause/resume, Done, restart | Implemented, partially verified | `App.tsx`, `useAudioRecorder.ts`, `useMicrophone.ts`, `MicrophoneIndicator.tsx`; tests mock browser APIs. Pause creates independent encoded files; auto-start after response uses state effects. |
| Microphone off during processing / after end | Implemented, partially verified | `finishPrompt` awaits recorder stop then calls `stopMicrophone`; `endSession`, hook unmount and visibility handler stop tracks. Microphone may remain active during the brief recorder-finalization wait. No physical device check; background and race behavior warrant real browser testing. |
| Tablet responsive layout | Implemented, partially verified | `styles/global.css` media rules; no tablet device/layout verification in this audit. |
| Public WAV test UI | Implemented, partially verified | `screens/PublicAudioTesting.tsx`, `main.tsx`, `test/PublicAudioTesting.test.tsx`; historical real HTTP P01 enrollment succeeded, round failed 503, browser interaction not completed. |
| LLM-generated follow-up | Intentionally deferred / missing | Scripted `SCRIPTED_PROMPTS` and `_response_for` in `services/session_service.py`; no LLM client or interface in active pipeline. |

## Backend endpoints

`ConversationResponse` is `{session_id, round_id, topic, context, prompt}` with optional dev fields omitted when unset. `VoiceParticipantStatus` contains participant ID, optional display name, status and optional enrollment time. `S` denotes `X-Session-ID` plus `X-Voice-Session-Token`; ordinary session IDs are not equivalent to authenticated identities. All rows below refer to source behavior, and are implemented but partially verified unless otherwise stated.

| Method and endpoint | Request | Response | Frontend consumer | Authorization / status |
|---|---|---|---|---|
| GET `/health` | none | `{status, service}` | health tooling | none; liveness, not full model readiness. |
| POST `/api/session/start` | no body; optional `X-Public-Audio-Key` | `ConversationResponse`, voice token header | `apiConversationService.startSession`; public test page | normal: none; public test: explicit feature + local peer/Host + key; exclusive experimental mode denies unkeyed start. |
| POST `/api/conversation/reflect` | multipart `session_id`, `round_id`, optional `request_id`, repeated `audio_segments` or `audio_file` | `ConversationResponse`, optional public diagnostics | `apiConversationService.submitConversation`, test page | normal: no owner token checked; test session: local, enabled, owner token and allowlisted single WAV. |
| POST `/api/conversation/skip` | JSON `{session_id,round_id,request_id?}` | `ConversationResponse` | `apiConversationService.skipQuestion` | no token check, including public-test sessions; state mutation risk if session/round IDs leak. |
| POST `/api/session/end` | JSON `{session_id,request_id?}` | 204 | `apiConversationService.endSession`, test page | normal: no owner token checked; public-test session requires local and token. |
| POST `/api/voice/participant` | JSON `{display_name}`; S | `VoiceParticipantStatus` | `apiVoiceEnrollmentService.create` | owner token. |
| PATCH `/api/voice/participant/{id}` | JSON `{display_name}`; S | `VoiceParticipantStatus` | `apiVoiceEnrollmentService.rename` | owner token. |
| POST `/api/voice/participant/{id}/decline` | S | `VoiceParticipantStatus` | `apiVoiceEnrollmentService.decline` | owner token. |
| POST `/api/voice/enroll` | multipart `session_id`, `display_name`, optional `participant_id`, `audio_file`; voice token | `VoiceParticipantStatus` | `apiVoiceEnrollmentService.enroll` | owner token; public tests additionally local and allowlisted enrollment WAV. Re-enrollment uses same ID. |
| GET `/api/voice/status` | S | `{participants:[VoiceParticipantStatus]}` | `apiVoiceEnrollmentService.status` | owner token. |
| DELETE `/api/voice/participant/{id}` | S | 204 | `apiVoiceEnrollmentService.remove` | owner token. |
| DELETE `/api/voice/session` | S | 204 | `apiVoiceEnrollmentService` | owner token; clears voice profiles, not entire conversation session. |
| GET `/health`, POST `/transcribe` on separate STT app | `transcribe`: repeated multipart `audio_segments`, optional internal secret header | STT health / structured text, segments, words | backend `transcription_client`, no browser | Optional `TOGETHER_STT_SHARED_SECRET` on STT transcribe; bind loopback and set matching client secret when used. |

`apiConversationService` submits `audio_segment_mime_types`, which the route does not declare/use; it detects actual signature instead. The normal frontend does not send the voice token to conversation endpoints, matching their current weaker ownership model; adding authentication requires coordinated client/server work. Public page sends its token. The developer panel reads optional `development_debug`, but the current route populates only `public_test_debug`; inspect `routes/conversation.py` before assuming the normal developer panel displays real transcripts. Request IDs are passed but the server duplicate guard is round-claim based, not a durable idempotency-key response cache.

## Validation, concurrency and data lifecycle

- `audio_validation.TemporaryAudioValidator`: 25 MiB per segment, 60 MiB combined, magic bytes for WebM/WAV/MP4/OGG and PyAV first-frame decode; does not establish full audio decodability or actual speech. STT reports no-speech; enrollment has RMS and minimum-duration gates, neither proves speech/one speaker.
- `useAudioRecorder` preserves ordered independently encoded segments; `transcription_client` uploads in order; `diarization.worker` decodes each separately to mono 16 kHz and offsets intervals. No naive byte concatenation. Tests verify portions; actual multi-segment device recording remains unverified.
- `claim_round` prevents simultaneous duplicate work within one process; claims are released on failure and completion advances round. Diarization has a process-local lock and returns busy; voice worker serializes requests, stops before diarization. These controls do not coordinate multiple backend workers or hosts. Expiry is 30 minutes, reaped every 10 seconds; profiles/tokens cleared on end/expiry/shutdown. Request temp directories are deleted in `finally`, not guaranteed after crash.
- Backend STT HTTP client and subprocess timeouts, UI AbortController and STT service timeout exist; CPU inference may continue while a timed-out task cleans up. Failure codes are sanitized in route; benchmark/demo tools may print content. Historical memory failure is recorded in `PHASE_7_9E_1_PUBLIC_AUDIO_TESTING.md`.

## Transcription, diarization and identification

| Component | Status | Evidence / limitations |
|---|---|---|
| Faster-Whisper | Implemented, partially verified | `transcription/config.py`, `model_loader.py`, `transcriber.py`, `service.py`; tiny.en default, CPU/int8, English, cached local model; segment/word timestamps and empty result handling; historical real inference. Non-CPU explicitly rejected. |
| Diarization | Implemented, partially verified | `diarization/worker.py`, `services/diarization_config.py`: Community-1 offline local, auto/fixed/range, overlapping `speaker_diarization` intervals, separate process and >=1 GiB available check. Worker does not set batch sizes; historical benchmark sets both to 1. CPU hardcoded. |
| Embedding and profiles | Implemented, partially verified | `voice_embedding.py`, `voice_worker.py`, `voice_profiles.py`: local WeSpeaker, per-session in-memory profiles, replacement rollback, cleanup, no vector response; historical real enrollment. Embeddings in memory are not securely erasable. |
| Matching | Implemented, partially verified | `voice_matching.match_speakers`, `flag_mixed_clusters`, `speaker_matching.match_round`: normalized cosine, margin, minimum duration, unknown/uncertain and mixed rejection; no guarantee of correct separation in unseen conditions. |
| Annotation and alias | Implemented, partially verified | `transcript_alignment.scope_intervals`, `align_transcript`, `human_readable`, `structured_json`, `llm_ready`; word-level, overlap/ambiguity, conservative unknown, merging and registration aliases. Empty diarization intervals retain aggregate as unknown if fallback allowed; experimental launcher disallows fallback. Tests cover stable aliases and preserved text, not acoustic ground truth. |
| Test diagnostics | Implemented, partially verified | `public_audio_testing.py`, `routes/conversation.py`, tests. Testing and diagnostic flags separate; normal response omits public transcript; test key plus voice token used. Skip authorization gap still exists. |
