# Step 7.9F.5 verification report

Historical snapshot: Step 7.9F.6 subsequently added deterministic delayed-STT timeout and cancellation tests. See [FINAL_PRE_PHASE_8_READINESS.md](FINAL_PRE_PHASE_8_READINESS.md) for the newer evidence and remaining limitations.

## Findings and changes

1. Validated audio filenames included the supplied filename and inherited default permissions. Request directories now use random names, segment filenames are opaque, POSIX modes request 0700/0600, and existing root/session links are rejected. Windows ACLs still inherit from the host.
2. A discarded MediaRecorder could deliver a late Blob into the buffer of a new recording. The recorder now accepts events only from the active instance; unmount clears session credential references. Explicit retry audio remains available until the user abandons it or processing succeeds.
3. Some error and voice API responses lacked an explicit cache directive. The API and local transcription endpoint now return `Cache-Control: no-store`, including controlled errors. This does not govern browser extensions, process memory or intermediaries that ignore it.
4. STT temporary-directory creation occurred after locking but before the cleanup block, potentially leaving the lock held on failure. Creation is now within that block; unexpected processing errors and model-load exceptions return controlled messages rather than exception details.
5. Transcript-exporting 7.9D and 7.9D.2 benchmark paths now check the existing public round SHA-256 allowlist before the affected stages process audio. This guards accidental substitution, not malicious modification of local source code or cached benchmark artifacts. Other developer CLI tools can print or write sensitive information and are **not** generally access controlled; use only fictional or specifically authorized public inputs and protect their output. Existing historical artifacts were neither inspected for content nor removed.

## Verification performed

All data used by new tests were synthetic, and ML inference was mocked. No physical microphone, real family recording, LLM or heavy model inference was used. No dependency was installed and no active environment file or experimental threshold was changed.

| Suite | Result | Evidence and scope |
| --- | --- | --- |
| Backend `pytest tests -q` | 140 passed, 2 skipped | Existing authorization, enrollment, session expiry, cross-family isolation, worker failure, cancellation, recovery, public gating and annotation tests plus new temporary-file, no-store, marker and export-allowlist checks. |
| STT `pytest transcription/test_service.py transcription/test_word_timestamps.py -q` | 7 passed, 1 skipped | Mocked inference, sanitized unexpected failure, lock release on temp creation failure, normal transcription; real model smoke deliberately skipped. |
| Diarization `unittest diarization.test_voice_worker_unit diarization.test_clean_speech_ranges` | 10 passed | Synthetic inputs and mocked extractors; no real voice model. `pytest` is not installed in this isolated environment, so stdlib unittest was used. |
| Frontend `npm.cmd test` | 42 passed | Includes late discarded-recorder event and existing microphone/retry/session tests. An earlier run concurrent with build had one test timeout; a standalone rerun passed. |
| Frontend `npm.cmd run build` | passed | TypeScript and production Vite build; development testing screens are conditioned on `import.meta.env.DEV`. |

The test suites exercise relevant combinations but do not prove every failure path. In particular there is no new end-to-end simulated STT thread timeout/cancellation cleanup test, OS-level crash or forced-kill test, browser storage forensic test, actual network isolation capture, Windows ACL audit or reliable secure-erasure test. Existing session and diarization tests mock service behavior, and the new validator tests explicitly exercise success, invalid audio, exceptions and cancellation. Some cleanup uses best-effort deletion with silent error handling. There is no stale-file sweeper and no existing artifact was deleted.

## Separation and boundaries

Mock mode is a frontend development mode; local mode invokes backend and optionally loopback STT/worker services. Public testing requires explicit development configuration, local access, key authorization and exact audio hash allowlists; diagnostic responses are separately gated and can include transcripts and mappings. Ordinary responses exclude transcript/diagnostic payloads. Production builds gate development screens out. Command-line benchmark and developer utilities are a separate trusted-operator surface and may emit or save transcripts, similarity data and timing data; they must not be used with participant data casually. Previously generated benchmark directories can contain sensitive outputs and are outside ordinary session retention.

Review deployment-specific access logging and exception reporting: route/client metadata may be recorded, and external infrastructure, development output or crash reports could expose sensitive data even though ordinary application code does not intentionally log recording content, tokens, embeddings or transcript text. Future generated reflective prompts could contain sensitive content and the present in-memory recovery response would then need reconsideration.

## Readiness for 7.9F.6

Ready for a further engineering review with the above limitations recorded, **not** ready for real family-health research or production deployment. Before sensitive use, independently verify host ACLs, log handling, crash remnants, browser/OS storage behavior, authenticated local services, runtime network isolation, and research-specific governance and retention. These tests do not establish legal compliance, IRB approval, secure deletion or production security.
