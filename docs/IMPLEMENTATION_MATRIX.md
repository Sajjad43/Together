# Phase 1–7 implementation matrix

Verification refers to synthetic/mocked tests unless expressly labeled historical. “Partially verified” means the implementation exists but actual device/model or deployment behavior remains open. Prior detailed reports remain historical snapshots; see the final readiness report for current results.

| Component | Classification | Source / evidence |
| --- | --- | --- |
| React frontend | Implemented and partially verified | `frontend/src/App.tsx`, frontend component suite and production build; real tablet/browser pending. |
| Participant registration | Implemented and verified | `routes/voice.py`, `voice_profiles.create_participant`; authorization and synthetic four-person test. |
| Voice enrollment | Implemented and partially verified | `routes/voice.py:enroll_voice`; replacement/cleanup tests, synthetic integration; historical single real enrollment only. |
| Recording lifecycle | Implemented and partially verified | `useAudioRecorder.ts`; component tests and disposal checks; physical microphone pending. |
| Microphone indicator | Implemented and partially verified | `MicrophoneIndicator.tsx`, frontend tests; actual hardware pending. |
| Pause/resume | Implemented and partially verified | `useAudioRecorder.ts`, `App.tsx`; frontend tests, no real device. |
| Done/skip controls | Implemented and verified | `ConversationControls.tsx`, `routes/conversation.py`; component and request reliability tests. |
| Loading/error recovery | Implemented and partially verified | `App.tsx`, `apiConversationService.ts`, request reliability tests; real-network disruption pending. |
| FastAPI backend | Implemented and verified | `backend/main.py`, `backend/tests`; in-process tests. |
| API communication | Implemented and partially verified | `apiConversationService.ts`, API tests; actual managed full-stack flow pending. |
| Session authorization | Implemented and verified | `session_service.require_voice_owner`, session authorization tests. |
| Cross-family isolation | Implemented and verified | `session_service.py`, session authorization/reliability tests; single process only. |
| Request idempotency | Implemented and verified | `begin_request`, `complete_request`, `fail_request`; request reliability tests. |
| Audio validation | Implemented and verified | `audio_validation.validated_files`; synthetic WAV and invalid-input tests. |
| Temporary audio cleanup | Implemented and partially verified | `audio_validation`, `transcription.service`; synthetic success/failure/cancel/thread-timeout tests; crashes remain unverified. |
| Whisper transcription | Implemented and partially verified | `transcription/service.py`, loopback client; mock tests; historical real inference only. |
| Speaker diarization | Implemented and partially verified | `conversation_processing.diarize`, `diarization/worker.py`; unit/mock tests; historical real HTTP round failed memory guard. |
| Voice embedding extraction | Implemented and partially verified | `diarization/voice_embedding.py`, `voice_worker.py`; synthetic tests and historical enrollment; real population evaluation pending. |
| Voice matching | Implemented and partially verified | `speaker_matching.match_round`, `diarization/voice_matching.match_speakers`; actual matcher with synthetic vectors and historical 7.9B–D benchmarks; disabled or provisional unless explicitly configured. |
| Participant annotation | Implemented and verified | `transcript_alignment.align_transcript`, `test_annotated_transcript`, synthetic three-round integration. Accuracy on natural speech remains unverified. |
| Stable participant pseudonyms | Implemented and verified | `session_service.participant_aliases`, `transcript_alignment.llm_ready`; synthetic integration and alignment tests. |
| Independent conversation rounds | Implemented and verified | `process_round`, `reflect_on_conversation`; synthetic three-round test verifies no prior audio/text reuse. |
| Pseudonymous transcript formatting | Implemented but disconnected | `transcript_alignment.llm_ready`; generated internally and dropped by normal route; public diagnostics are opt-in. Aliases do not anonymize spoken content. |
| Development configuration profiles | Implemented and partially verified | `dev_configuration.py`, `start-*.ps1`; configuration tests/preflights; real managed stacks not rerun. |
| Public audio testing | Implemented and partially verified | `public_audio_testing.py`, `PublicAudioTesting.tsx`; authorization/allowlist tests; live 7.9E.1 hit memory safeguard. |
| Dependency management | Implemented and partially verified | `requirements-*.txt`, `docs/DEPENDENCY_MANAGEMENT.md`; installed metadata checks do not prove clean reproducibility. |
| Privacy controls | Implemented and partially verified | `privacy_headers.py`, session/profile and temporary cleanup, privacy tests; host, logs, caches and crash remnants remain. |
| Session termination | Implemented and verified | `end_session`, voice/session cancellation tests, synthetic integration; abrupt crashes are different. |
| Scripted questions | Implemented and verified | `session_service.SCRIPTED_PROMPTS`, `_response_for`; rounds advance with existing script, no generation. |
| Future LLM integration point | Intentionally deferred | `routes/conversation.py` after `process_round` and before `complete_request`; no provider or actual contract implementation. |
| Mock development service | Mock implementation | `frontend/src/services/mock*`, profile `mock`; it does not exercise real ML. |

No component in this matrix is classified broken solely because a deliberately deferred hardware or research evaluation has not been performed. Missing Phase 8 itself is intentional and is not a blocker to synthetic standalone development.
