# Pre-Phase-8 implementation audit

Audited 2026-12-25. Scope: inspection and lightweight checks on the current Windows workspace; no Phase 8, migration, physical microphone test, heavy inference, dependency installation, or application/configuration changes. Companion documents: [architecture](SYSTEM_ARCHITECTURE.md), [status and API](IMPLEMENTATION_STATUS.md), [Argon checklist](ARGON_MIGRATION_CHECKLIST.md), [dependencies](DEPENDENCY_INVENTORY.md), [limitations](KNOWN_LIMITATIONS.md), and [Phase 8 readiness](PHASE_8_READINESS.md).

## Verdicts

| Objective | Verdict | Basis |
|---|---|---|
| Standalone Phase 8 LLM development | READY WITH LIMITATIONS | Can develop against fictional or synthetic transcript contracts; actual LLM interface and integration are intentionally absent. |
| Phase 8 integrated backend | NOT READY | Latest live HTTP conversation failed memory guard; owner authentication gaps and failure/privacy contract need resolution. |
| Argon migration / execution | NOT READY | No Linux/Argon execution demonstrated, separate environment lock is absent, model paths and CPU/GPU and cluster resource handling need work. |
| Real participant deployment | NOT READY | Experimental matching, limited benchmark population, no real microphone validation, security/privacy and operational safeguards remain. |

## Evidence from this audit

| Check | Result | Scope |
|---|---|---|
| API: `.venv` `pytest tests -q -p no:cacheprovider` | 84 passed, 2 skipped | Mostly isolated and mocked inference; tests do not establish real voice accuracy. |
| STT: `.venv-stt` `pytest` on `test_service`, `test_transcription`, `test_word_timestamps` | 5 passed, 1 skipped | No heavy model inference in this audit. |
| Diarization: `.venv-diarization` `python -m unittest diarization.test_speaker_alignment -q` | 4 passed | Lightweight synthetic alignment only. |
| Frontend `npm run test` | 30 passed, 8 files | Simulated browser/media/services. |
| Frontend `npm run build` | Passed TypeScript and Vite production build | Build is not a tablet/browser or microphone test. |

These are new checks. Historical evidence is identified below; it was not rerun here. Test/build tooling may create ignored caches/build outputs. Tests do not prove security, biological-data erasure, natural-conversation accuracy or Linux compatibility.

## Priority findings

| Component | Implementation status | Verification evidence | Remaining issue | Priority | Recommended action |
|---|---|---|---|---|---|
| Transcript / future prompt | Implemented but disconnected | `conversation_processing.process_round`, `transcript_alignment.llm_ready`, `routes/conversation.reflect_on_conversation` | Normal route discards result and returns scripted prompt; no LLM contract | P0 for integrated Phase 8; P3 for standalone | Specify and implement a scoped integration after authorization. |
| Ownership | Partially implemented | `routes/voice.owner` vs `routes/conversation.skip_question`, `end_session`, `reflect_on_conversation` | Normal reflect/end and every skip rely on session/round IDs, not owner token; test-session skip also lacks token | P1 | Apply consistent authorization and test negative/cross-session access before integrated use. |
| Actual conversation | Implemented, partially verified | Historical `PHASE_7_9E_1_PUBLIC_AUDIO_TESTING.md` | P01 real HTTP enrollment succeeded; real conversation failed 503 `insufficient_memory` | P1 | Re-run full public-audio HTTP/browser flow on suitable resources; no bypass. |
| Active config | Implemented but different from experiment | local `backend/.env`, `diarization_config.load_diarization_config`, `start_public_audio_testing.py` | Local file has `fixed`, 3; public launcher sets auto; process environment can override file | P1 | Explicitly verify effective settings per launched process. Do not infer running-process config from file. |
| Frontend | Implemented, partially verified | `App.tsx`, `useAudioRecorder.ts`, component tests | Real microphone/tablet flow and actual end-to-end behavior not verified | P1/P2 | Complete public file flow, then separately authorized physical-mic testing. |
| Portability / GPU | Partially implemented | `transcription/config.py`, `diarization/worker.py`, `voice_embedding.py` | CPU enforced; no Argon/Linux validation; STT memory guard unavailable on non-Windows | P1 for integrated Argon | Design Linux resource and configurable device support, verify on allocated nodes. |
| Voice identification | Implemented, partially verified | frozen 7.9B, historical 7.9C–D.2 reports | Small read-speech dataset; known wrong brief-turn assignments and overlap limits | P2 | Independently evaluate representative consenting participants before deployment. |
| Data protection | Partially implemented | `audio_validation.validated_files`, `session_service`, `.gitignore` | Crash remnants, process memory, benchmark transcript files, logs/backups and identity-bearing transcript content | P2 | Approve storage, retention, access, consent and incident policies. |
| Reproducibility | Partially implemented | requirements, environment inventory, model paths | No complete pinned diarization Linux environment; model artifacts ignored and not fingerprinted consistently | P1 | Create reviewed platform-specific locks and model manifests. |

## Configuration and source findings

The local `backend/.env` contains transcription enabled, diarization enabled, fixed count 3 and aggregate fallback enabled. Matching settings were absent from the selected lines inspected; code defaults matching disabled. The local `frontend/.env` sets `VITE_USE_MOCK_API=true`; actual Vite mode files and shell variables can override it. The normal frontend uses a mock unless `VITE_USE_MOCK_API=false`; enrollment requires `VITE_VOICE_ENROLLMENT_ENABLED=true`. These file observations do not establish a running process's effective settings. The isolated launcher sets auto, subtraction, guard 0.2, and frozen 0.40/0.10/1 only in its process and rejects normal sessions.

`main.py` calls `load_dotenv()` without override by default, so existing process environment wins. `DIARIZATION_MODE=auto` is the code default, not the active file value. Fixed three also occurs in explicitly historical benchmark/development scripts (`diarization/alignment_dev.py`, `phase_7_9c_rounds.py`, test fixtures); not evidence that every inference uses three.

## Historical benchmarks, not new tests

| Step | Evidence and interpretation |
|---|---|
| 7.9A / A.1 | `PHASE_7_9A_VERIFICATION_REPORT.md`, `PHASE_7_9A_1_LIVE_INTEGRATION_REPORT.md`: real model loading and mocked handoff; physical mic not exercised. A.1 described a then-current fixed-three local config. |
| 7.9B | `PHASE_7_9B_VOICE_EVALUATION_REPORT.md`: real controlled read speech, 12/12 known clips accepted correctly and 3/3 P05 unknown clips rejected; one unknown speaker and shared conditions, not deployment validation. Manifest SHA and frozen config saved. |
| 7.9C | `PHASE_7_9C_ROUNDS_REPORT.md`, `PHASE_7_9C_PER_ROUND.csv`: 33 historical runs; auto 7/7 counts on fresh rounds; brief P03 was assigned to P02 in round 10. Placement intervals include silence; not DER. |
| 7.9D | `PHASE_7_9D_TRANSCRIPTION_REPORT.md`: 11 real Whisper runs, only round 01 fresh integrated diarization; 02–11 reused previous predictions. 15/345 = 4.35% aggregate WER on original 7 rounds, not speaker-attributed WER. |
| 7.9D.1 | `PHASE_7_9D_1_TARGETED_IMPROVEMENTS.md`: overlap subtraction, guard and stable aliases implemented and synthetically checked. |
| 7.9D.2 | `PHASE_7_9D2_COMPARATIVE_REPORT.md`: 44 cached-input comparisons, 8 fresh A/D performance trials. Config D has two incorrect accepted word entries in paired group; model fingerprint incomplete, 72 unknown words come from one unknown speaker. D trial totals 52.20–67.00 s; diarization child peaks 2113.4–2309.2 MiB, not whole-system peak. |
| 7.9E.1 | `PHASE_7_9E_1_PUBLIC_AUDIO_TESTING.md`: live HTTP enrollment of P01 succeeded; real conversation failed 503 insufficient memory; Vite URL returned 200, no interactive browser success. |

Dataset roots and verification scripts: `Together-voices` and `Together-rounds` under the user's Downloads; `tools/mini_librispeech`, `backend/benchmarks/together_voices_calibration.py`, `phase_7_9b_experiment.py`, `phase_7_9c_rounds.py`, `phase_7_9d_transcription.py`, `phase_7_9d2_compare.py`; results `phase_7_9c_results/`, `phase_7_9d_output/`, `phase_7_9d2_output/`. Reference placements are proxies including silence. Full independent model/library hashes are missing in historical predictions. Some outputs contain transcript text and must be handled as data, even where sourced from public test material.

## Privacy and security

Real audio uses request-scoped system temporary folders with best-effort deletion (`audio_validation.py`, `transcription/service.py`); voice embeddings and aliases live in process-local session state (`session_service.py`, `voice_profiles.py`). Process crashes, OS swapping, backups and Python copies prevent a secure-erasure guarantee. Offline inference uses local paths; transcription client rejects non-loopback service URLs. Explicit download utilities and dependency installs may contact Hugging Face/package sources; inspect the exact command and network policy. Source controls do not prove zero traffic by dependencies. No LLM/external AI call was identified in the active application pipeline. User-facing content can reveal identity even if names are replaced.

Outbound inventory from inspected application source: normal frontend API traffic goes to its configured API base or Vite proxy; Vite's local proxy targets the configured backend. Backend-to-STT HTTP is limited by `transcription_client._service_url` to loopback, normally `127.0.0.1:8001`; worker IPC is local. The developer dataset downloader `tools/mini_librispeech/download_dataset.py` explicitly uses `https://www.openslr.org/resources/31/`; model-download tools use the configured Hugging Face repositories, whereas the reusable inference loader is offline. Package installation can reach configured package registries, outside normal inference. This source inventory cannot rule out traffic initiated by transitive libraries or separately configured proxies; verify with a network policy/observation on the target.

`dev_transcription_check.py` and `diarization/alignment_dev.py` can print transcript text. Experimental scripts write benchmark transcripts; review artifacts before sharing. Public diagnostics are independently gated and require a local keyed test session plus session token on reflect; ordinary responses do not receive them (`tests/test_public_audio_testing.py`). However `/api/conversation/skip` is not owner-authenticated even for test sessions; do not treat diagnostic isolation as complete application authorization. A targeted source search did not find browser localStorage/sessionStorage/IndexedDB or hardcoded external AI endpoint usage; this is not a complete secret scan or a guarantee about dependencies. Never print secret values.

Git inspection: 40 tracked paths; no tracked audio/key file found by extension/name check, largest tracked file `frontend/package-lock.json` is approximately 95 KB. This was not content-based secret detection. Most current backend and reports are **untracked**, not safely captured by a clone. Root and backend `.gitignore` ignore `.env`, audio, model caches and all three named venvs; ignored does not imply absent or safe to transfer. Review generic JSON/TXT outputs and nonstandard credential formats manually before any future commit.

## Chronological next steps

1. Review these findings and decide an approved research-data/consent and LLM scope; keep real participant use disabled.
2. Address and test conversation ownership, error/timeout/idempotency and deployment security in a separately authorized change.
3. Reproduce a complete public-audio enrollment plus multi-round HTTP/browser experiment on sufficient memory; preserve guardrails and collect actual outcomes.
4. Design portable Linux environment locks, resource limits, cache locations and CPU/GPU options; consult current Argon policies and request appropriate resources.
5. Validate a CPU baseline on Argon and then GPU support separately with public/synthetic data; verify model licensing, storage and network rules.
6. Develop Phase 8 standalone on synthetic transcripts, then specify the in-process integration, privacy boundaries and tested fallback before connecting it.
7. Only after independent evaluation, security review, consent/IRB and explicitly authorized physical microphone testing, reassess participant deployment.
