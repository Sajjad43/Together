# Step 7.9F.4 — Configuration verification report

## Outcome

Three process-scoped development profiles, launcher entry points, sanitized configuration/asset inspection, explicit dependency manifests and reviewed Windows CPU version snapshots are implemented. The existing uncommitted 7.9F.2 and 7.9F.3 work was preserved. **Ready with limitations for controlled Step 7.9F.5 development**; clean-environment reproduction, real local/public managed startup, interactive Ctrl+C cleanup and real-device/real-audio testing remain unverified.

## Inconsistencies and resolution

- The active backend `.env` duplicates `TRANSCRIPTION_ENABLED` and sets fixed-three diarization. Frontend `.env` selects mock while `.env.local` selects real API and a 270000 ms timeout. These files remain unchanged. Profiles explicitly select mock/local/public behavior, auto diarization, matching policy and a 600000 ms frontend timeout in their own processes. Process values take precedence over dotenv/Vite files. Manual launches retain their existing settings.
- Backend boolean handling differed across diarization, transcription, matching, public gates and word timestamps. `services/config_values.py` now accepts the same true/false, 1/0, yes/no and on/off forms in those paths; invalid booleans produce controlled errors rather than echoing their value. Transcription timeouts now reject NaN and infinity. Existing model, URL, speaker-mode and threshold validators are reused; `dev_configuration.py` additionally checks launch-profile timing and overlap settings without printing credentials. Vite's historical exact-string switches are documented, rather than silently redefining them.
- Main backend directly imported `python-dotenv` without listing it: the verified installed `1.2.4` is now explicit. Separate direct and observed-version snapshot manifests document the three Python environments; no installation, upgrade or clean rebuild was performed.
- The normal developer-panel flags are historical/partly disconnected from the current route, and `VOICE_MATCHING_MODE` is a standalone/demo setting while the live service uses cluster mode. These are documented rather than treated as operational diagnostics. CPU remains enforced and models/memory safeguards are unchanged.
- Profile C checks the exact original frozen SHA-256 and thresholds. Benchmark entry points now explain a missing original; they do not substitute the sanitized example. The original artifact hash and the active `.env`, frontend `.env` and `.env.local` hashes were checked before and after and did not change.

## Tests and observations

- Backend API/configuration/reliability suite: **134 passed, 2 skipped**. After the selected-model asset-reporting adjustment, the focused configuration suite was rerun: **35 passed**.
- Transcription suite in `.venv-stt`: **5 passed, 1 skipped**. Diarization alignment in `.venv-diarization`: **4 passed**. All three existing Python environments returned no broken requirements from `pip check`.
- Frontend `npm run test`: **41 passed**, and `npm run build` passed TypeScript and production build.
- PowerShell AST parsing reported zero syntax errors for all three entry points, the common launcher and the existing public frontend script.
- Actual mock launcher startup on an alternate port served HTTP and then stopped its own child; a follow-up request confirmed the port was no longer responding. A no-service preflight verified calling-shell environment restoration. Local and public `-CheckOnly` preflights passed on alternate ports without model loading. Default local/public preflights observed occupied ports and failed safely; a test listener and explicitly duplicated configured ports were rejected without termination. The normal real-local and public managed stacks and interactive key/Ctrl+C paths were not run end-to-end in this step.
- Lightweight file checks found tiny.en, Community-1 and WeSpeaker assets. File presence does not verify integrity, compatible execution, memory availability or licensing. The historical 7.9E.1 real-audio run had an insufficient-memory failure; no new real inference was performed here.

## Files

Created: `backend/dev_configuration.py`, `backend/services/config_values.py`, `backend/tests/test_development_configuration.py`, direct `backend/requirements-stt-direct.txt`, `backend/requirements-diarization-cpu.txt`, `backend/requirements-development.txt`, three `backend/requirements-snapshot-*-windows-cpu.txt` files, `start-mock.ps1`, `start-local.ps1`, `start-public-testing.ps1`, `scripts/start-profile.ps1`, and the five Step 7.9F.4 documents in `docs/`.

Modified: `backend/requirements.txt`, `backend/start_public_audio_testing.py`, `backend/services/diarization_config.py`, `speaker_matching.py`, `transcription_client.py`, `public_audio_testing.py`, `backend/transcription/config.py`, `service.py`, `backend/diarization/voice_matching.py`, `backend/routes/conversation.py`, the 7.9B/C/D/D.2 and public-audio benchmark entry points, and `frontend/vite.config.ts`. Existing uncommitted 7.9F.2/F.3 files were not reverted. See [CONFIGURATION_GUIDE.md](CONFIGURATION_GUIDE.md), [DEVELOPMENT_STARTUP_GUIDE.md](DEVELOPMENT_STARTUP_GUIDE.md), [DEPENDENCY_MANAGEMENT.md](DEPENDENCY_MANAGEMENT.md) and [MODEL_ASSET_INVENTORY.md](MODEL_ASSET_INVENTORY.md).

Launchers refuse to reuse unknown occupied services. A `-CheckOnly` result validates the current process and file presence, not the effective environment of another process. For alternatives, choose explicit unused ports; doing so can create an additional model process and increase memory use. Session state remains single-process and model outputs remain provisional. No Phase 8, migration, GPU work, dependency installation, commit or push was performed.
