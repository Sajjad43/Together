# Known limitations

Priorities are contextual: P0 blocks integrated Phase 8 development, P1 blocks integrated testing, P2 blocks participant deployment, P3 optional. A research integration may have multiple priorities.

| Priority | Finding | Evidence / limitation | Recommended action |
|---|---|---|---|
| P0 (integration) | LLM-ready result has no normal consumer | `routes/conversation.reflect_on_conversation`, `conversation_processing.process_round`; scripted prompt advances without using it. | Design an explicit interface and fallback before integration; standalone work can use synthetic inputs. |
| P1 | Inconsistent conversation authorization | normal reflect/end and all skip lack owner token; `routes/conversation.py`; voice routes require it. | Require ownership for all state-changing routes with client coordination and negative tests. |
| P1 | Real end-to-end test incomplete | `PHASE_7_9E_1_PUBLIC_AUDIO_TESTING.md`: real P01 enrollment succeeded, conversation 503 insufficient memory; no browser interaction. | Rerun on appropriate resources, capture actual failures, retain safeguards. |
| P1 | Session state is process-local | `session_service.py` and in-process worker locks. | Use one worker for controlled tests; design shared state and concurrency model before scaling. |
| P1 | Local flags differ from recommended experiment | local backend `.env` fixed 3; frontend `.env` mock true; process overrides possible. | Inspect effective configuration for each process; public launcher deliberately isolates auto/D. |
| P1 | Linux/GPU execution unverified | `transcription/config.py`, `diarization/worker.py`, `voice_embedding.py`; GPU disabled/hardcoded CPU, Windows memory metrics and hardcoded benchmark paths. | Port and validate in an allocated environment; no migration performed. |
| P1 | Dependency and model reproducibility | No dedicated diarization lock, Python requirements differ per env, models ignored, historical fingerprints incomplete; `DEPENDENCY_INVENTORY.md`. | Lock target-specific dependencies, record model hashes/licenses and datasets. |
| P2 | Recognition error and biased coverage | `PHASE_7_9D2_COMPARATIVE_REPORT.md`: short P03 speech can be mislabeled P02; unknown sample only one speaker; controlled audiobook data. | Test representative voluntary natural family discussions, ages, noise, overlap and independent unknown speakers; do not treat confidence as probability. |
| P2 | Voice consent, authorization and data security not proven | temp audio, memory profiles, user content can identify; ordinary session access gaps; debug/benchmark text output. | Complete institutional consent/IRB and information-security/storage/retention reviews, establish transport/auth/incident controls. |
| P2 | Real device and natural recording not validated | Physical microphone testing 7.9E.2 deferred; tests mock MediaRecorder/media; processing waits for recorder stop before stopping tracks. | Perform authorized real tablet and microphone cleanup tests after security review. |
| P2 | Crash cleanup / secure erasure | `audio_validation.py`, `transcription/service.py`, in-memory profiles; `finally` cannot handle power loss, OS swap, backup or Python copies. | Define approved encrypted storage, retention, cleanup and operational monitoring; do not promise secure deletion. |
| P3 | Debug UI/contract drift | `DeveloperPanel` reads `development_debug`, normal route does not populate it; public page uses `public_test_debug`. | Review deprecation or reconnect separately, keeping diagnostics protected. |
| P3 | Benchmark/test helper doubles as runtime decoder | `diarization/worker.py` imports `decode_audio` from `test_diarization.py`. | Move to production module in a separately authorized refactor with regression checks. |

Physical microphone testing, LLM, deployment and migration were not performed in this audit. The application is a research prototype, not a verified clinical or participant-ready system.
