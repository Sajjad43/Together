# System architecture

Current implementation is a single-process prototype with separate worker processes; see [status](IMPLEMENTATION_STATUS.md) for verification limits.

```mermaid
flowchart LR
  UI[React / Vite App] -->|MediaRecorder ordered segments| API[FastAPI main.py]
  UI -->|mock flag| MOCK[Mock conversation and enrollment]
  DEV[Public audio dev screen] -->|key, token, allowlisted WAV| API
  API --> SESS[In-memory sessions / aliases / voice profiles]
  API --> TEMP[Request temporary audio]
  API -->|loopback HTTP| STT[Faster-Whisper service CPU]
  STT --> SM[Local tiny.en cache]
  API --> PIPE[process_round]
  PIPE -->|subprocess stdin/stdout| DIA[Community-1 diarization worker CPU]
  PIPE -->|serialized subprocess IPC| VOICE[WeSpeaker embedding / matching worker CPU]
  DIA --> DM[Local Community-1 model]
  VOICE --> DM
  PIPE --> ALIGN[Timestamp alignment / pseudonymous formatter]
  ALIGN -->|test session diagnostics only| DEV
  ALIGN -.->|normal result currently discarded| API
  API -->|scripted next prompt| UI
```

## Inventory

- `frontend/src/main.tsx`, `App.tsx`, `screens/`, `components/`, `hooks/`, `services/`, `types/`, `styles/`; React 19, TypeScript, Vite, Vitest. `frontend/src/data/mockPrompts.ts` and mock services are intentional alternatives, not real inference. `PublicAudioTesting` is feature-gated and dev-only. `AudioTestingPanel`, `DeveloperPanel` and earlier `VoiceEnrollmentFlow` are development/practice tools, distinct from server-backed `SessionEnrollmentFlow`; they overlap UI purpose but removal would require separate review.
- `backend/main.py` FastAPI entry; `routes/health.py`, `conversation.py`, `voice.py`; Pydantic `models/`; `services/` for session, profiles, audio, STT, diarization policy, matching and alignment; `transcription/service.py` separate FastAPI STT; `diarization/worker.py` one-round and `voice_worker.py` serialized embedding/matching subprocesses. Models are project-local under ignored `backend/transcription/models/` and `backend/diarization/models/community-1/`; actual artifacts must be provisioned separately.
- `backend/.venv`, `.venv-stt`, `.venv-diarization` are three local Windows environments; package inventory is separate. `backend/benchmarks/`, `backend/diarization/` test/demo scripts, `backend/transcription/` tests, `backend/tests/`, `frontend/src/test/`, `tools/mini_librispeech/`, root `PHASE_*.md` and `phase_7_9*_output/` contain historical experiments and outputs. Some files named `test_*` are also imported by production worker, particularly `diarization/test_diarization.py:decode_audio`; moving/deleting it breaks runtime. `alignment_dev.py`, historical inference and demo scripts are development-only or historical and include hardcoded assumptions; not proven safe to delete.
- `frontend/.env.example`, `backend/.env.example`, local ignored `.env` files, `frontend/vite.config.ts`, `backend/start_public_audio_testing.py`, `frontend/start_public_audio_testing.ps1`, and `PHASE_7_9B_FROZEN_CONFIG.json` govern configuration. `.env` values can be overridden by process environment. STT is loopback-only by client policy; frontend Vite proxy defaults to local backend.

## Actual lifecycle / integration trace

1. `App.startConversation` calls `conversationService.startSession`; `session_service.start_session` creates IDs, token and round. With flags, `SessionEnrollmentFlow` calls real voice API; otherwise enrollment can be skipped or use `VoiceEnrollmentFlow` mock. `voice_profiles.py` maintains session profiles/registration aliases.
2. `App`/`useConversation` show prompt; `useMicrophone.startMicrophone` and `useAudioRecorder.startRecording` begin capture. `pauseConversation` stops recorder segment and tracks; resume appends a new independently encoded file. `finishPrompt` awaits recorder stop, stops tracks and sends ordered multipart segments. `skipPrompt` discards recording. Automated tests mock the browser; physical behavior unverified.
3. `routes/conversation.reflect_on_conversation` claims round and uses `audio_validator.validated_files`; `transcription_client.transcribe` sends ordered files to local STT service; `transcription/transcriber.py` returns segment/word timings. `process_round` calls `diarize`, then `speaker_matching.match_round`, `transcript_alignment.align_transcript` and `llm_ready`. Audio segments are independently decoded, with scoped labels/timeline offsets; matches are not reused as anonymous IDs across rounds.
4. `session_service.complete_claimed_round` advances to a scripted prompt; `App.requestFollowingPrompt` clears prior segments and triggers recording for the next prompt. Current regular response does not consume `round_result`: actual LLM integration point is after successful `process_round` and before `complete_claimed_round` in `reflect_on_conversation`, with explicitly designed timeout/cancellation/fallback. Test-session diagnostics are a controlled exception.
5. `App.endSession` aborts requests and stops/discards media, then `routes/conversation.end_session` clears session and cancels jobs. Profiles persist within a single process/session across rounds. Transcript variables are round-scoped and not deliberately accumulated; this is source/test evidence, not a successful real multi-round observation.

There is no LLM interface or generated prompt. A future consumer must explicitly use only the current `round_result.llm_ready_transcript`; the existing application does not currently pass any transcript to a prompt generator.
