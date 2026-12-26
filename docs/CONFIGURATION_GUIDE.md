# Configuration guide

## Profiles and precedence

`backend/dev_configuration.py` defines the three launcher profiles; they set environment values only in the launcher and its children and restore the calling shell afterward. Existing `.env` files are not edited. The backend uses `python-dotenv` with `override=False`: an existing process variable wins over `backend/.env`. The separate transcription service reads its process environment; it does not independently load the backend `.env`. Vite reads `.env`, `.env.local`, mode-specific files and existing process variables, with process variables taking precedence. The launcher explicitly sets its Vite values and same-origin URL. Other variables not set by a profile may still come from their normal sources.

| Profile | Frontend | Backend and voice | Diagnostics |
|---|---|---|---|
| A `mock` | Mock API; simulated enrollment enabled | No backend or model service started | Off |
| B `local` | Real API, real enrollment and microphone-capable UI | Loopback backend, local tiny.en CPU/int8 STT, auto diarization; matching and calibrated acceptance disabled; scripted prompts | Public and transcript debug off |
| C `public` | File-only public testing screen | Loopback backend and STT; auto, subtraction, boundary guard 0.2; original frozen 0.40 / 0.10 / 1 policy | Local, keyed, session-authorized public diagnostics; allowlist retained |

On the audited machine, the active backend `.env` contains duplicated `TRANSCRIPTION_ENABLED` and explicitly sets fixed-three diarization; frontend `.env` selects mock, but `.env.local` selects real API, port 8010 and a 270000 ms timeout. These files remain untouched. Launch profiles explicitly override those profile values, so they do not silently inherit the fixed count or earlier Vite setting. Running services retain the configuration they started with; changing a shell or file does not alter an already-running process.

The original ignored `PHASE_7_9B_FROZEN_CONFIG.json` is a historical artifact, not the ordinary app config. Profile C verifies its SHA-256 and thresholds; missing or different content is rejected. The tracked `.example.json` is a sanitized illustration and is never substituted. Benchmark entry points report a missing original when they require it. Neither artifact nor thresholds were modified.

## Inventory

Unless marked sensitive, values below are non-sensitive. “Default” means source default without a profile; profile overrides are listed as A/B/C. Backend booleans accept true/false, 1/0, yes/no and on/off, case-insensitive; invalid values fail validation. Vite switches still use exact string comparisons as noted. Secret values must never be placed in `VITE_*` variables, which are exposed to browser code.

| Variable | Purpose; type / validation | Default and profiles | Consumer | Sensitive |
|---|---|---|---|---|
| `TOGETHER_DEV_PROFILE` | Profile label; mock/local/public/custom | custom; A mock, B local, C public | `dev_configuration.py`, Vite cache | No |
| `TOGETHER_ENV` | Environment name | production or empty in individual consumers; all launchers development | public gate, debug helper | No |
| `TRANSCRIPTION_ENABLED` | Enable local STT; boolean | false; A false, B/C true | `services/transcription_client.py` | No |
| `TRANSCRIPTION_SERVICE_URL` | Local STT URL; HTTP loopback only, no path/credentials/query | `http://127.0.0.1:8001`; B/C launcher-selected loopback port | `services/transcription_client.py` | No; never embed credentials |
| `TRANSCRIPTION_SERVICE_SECRET` | Backend-to-STT shared bearer secret | unset; B/C fresh per-launch value | `services/transcription_client.py` | **Yes** |
| `TOGETHER_STT_SHARED_SECRET` | STT expected shared secret; same as client | unset; B/C fresh per-launch value | `transcription/service.py` | **Yes** |
| `TRANSCRIPTION_TIMEOUT_SECONDS` | Client wait in seconds; finite positive number | 120; A/B/C 120 | `services/transcription_client.py` | No |
| `TOGETHER_STT_PROCESSING_TIMEOUT_SECONDS` | STT processing timeout in seconds; finite positive | 120; A/B/C 120 | `transcription/service.py` | No |
| `DIARIZATION_ENABLED` | Enable diarization; boolean | false; A false, B/C true | `services/diarization_config.py` | No |
| `DIARIZATION_MODE` | Speaker count mode: auto/fixed/range | auto; A/B/C auto | `services/diarization_config.py` | No |
| `DIARIZATION_NUM_SPEAKERS` | Exact count; integer >=1, required in fixed mode | unset; A/B/C unset | `services/diarization_config.py` | No |
| `DIARIZATION_MIN_SPEAKERS`, `DIARIZATION_MAX_SPEAKERS` | Range bounds; integers, 1 <= min <= max | 1/5; A/B/C 1/5 | `services/diarization_config.py` | No |
| `DIARIZATION_FALLBACK_TO_AGGREGATE` | Allow unknown aggregate fallback; boolean | true; A/B true, C false | `services/diarization_config.py`, `conversation_processing.py` | No |
| `DIARIZATION_TIMEOUT_SECONDS` | Worker timeout, finite positive seconds | 120; A/B/C 120 | `services/diarization_config.py` | No |
| `VOICE_MATCHING_ENABLED` | Generate matching decisions; boolean | false; A/B false, C true | `services/speaker_matching.py` | No |
| `VOICE_MATCH_CALIBRATED` | Permit calibrated acceptance; boolean; thresholds required when true | false; A/B false, C true | `services/speaker_matching.py` | No |
| `VOICE_MATCH_MIN_SIMILARITY` | Finite float in [-1,1] | unset A/B; C 0.40 frozen | `services/speaker_matching.py` | No |
| `VOICE_MATCH_MIN_MARGIN` | Finite float in [0,2] | unset A/B; C 0.10 frozen | `services/speaker_matching.py` | No |
| `VOICE_MATCH_MIN_SPEECH_SECONDS` | Finite nonnegative seconds | unset A/B; C 1 frozen | `services/speaker_matching.py` | No |
| `VOICE_CLEAN_SPEECH_MODE` | discard/subtract overlapping portions | discard; A/B discard, C subtract | `services/speaker_matching.py`, voice worker | No |
| `TRANSCRIPT_BOUNDARY_GUARD_SECONDS` | Finite float [0,1] | 0; A/B 0, C 0.2 | `services/conversation_processing.py` | No |
| `TRANSCRIPT_MERGE_GAP_SECONDS` | Finite nonnegative float | 1; A/B/C 1 | `services/conversation_processing.py` | No |
| `TOGETHER_PUBLIC_AUDIO_TESTING` | Enable protected test sessions; boolean and development environment required | false; C true only | `services/public_audio_testing.py` | No |
| `TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS` | Permit authorized test diagnostics; boolean | false; C true only | `services/public_audio_testing.py` | No |
| `TOGETHER_PUBLIC_AUDIO_EXCLUSIVE` | Reject ordinary sessions in test backend; boolean | false; C true only | `services/public_audio_testing.py` | No |
| `TOGETHER_PUBLIC_AUDIO_KEY` | Local test session key; >=24 ASCII characters | unset; C prompted, never printed | `services/public_audio_testing.py` | **Yes** |
| `TOGETHER_STT_MODEL_NAME` | tiny.en/base.en | tiny.en; A/B/C tiny.en | `transcription/config.py` | No |
| `TOGETHER_STT_MODEL_REPOSITORY` | Official Systran repository matching model | selected by model; profiles tiny.en | `transcription/config.py` | No |
| `TOGETHER_STT_MODEL_CACHE` | Existing cache directory inside backend; resolved path | `backend/transcription/models`; launchers select it | `transcription/config.py`, asset checker | Path may be private |
| `TOGETHER_STT_DEVICE`, `TOGETHER_STT_COMPUTE_TYPE` | CPU only; float32/int8/int8_float32 | cpu/int8; all profiles CPU/int8 | `transcription/config.py` | No |
| `TOGETHER_STT_CPU_THREADS`, `TOGETHER_STT_NUM_WORKERS`, `TOGETHER_STT_BEAM_SIZE` | Positive integers | 4/1/1; profiles 4/1/1 | `transcription/config.py` | No |
| `TOGETHER_STT_LANGUAGE`, `WORD_TIMESTAMPS_ENABLED` | Language must be en; timestamps boolean | en/true; profiles en/true | `transcription/config.py` | No |
| `HF_HUB_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY`, `PYANNOTE_METRICS_ENABLED` | Offline/telemetry controls | Worker/service code sets offline and telemetry controls; profiles 1/1/0 | STT and diarization workers | No |
| `VITE_USE_MOCK_API` | Real API only when literal `false`; otherwise mock | mock if absent; A true, B/C false | `frontend/src/services/conversationService.ts` | No |
| `VITE_VOICE_ENROLLMENT_ENABLED` | Enrollment only when literal `true` | false if absent; A/B/C true | `frontend/src/App.tsx` | No |
| `VITE_PUBLIC_AUDIO_TESTING` | Dev-only test route when literal `true`, real API and enrollment enabled | false if absent; C true only | `frontend/src/main.tsx` | No |
| `VITE_BACKEND_PROXY_TARGET` | Vite proxy target URL | Vite default loopback port 8000; launcher selects its own backend port | `frontend/vite.config.ts` | No credentials allowed |
| `VITE_API_BASE_URL` | Browser API base URL | empty if absent; launchers use their own loopback frontend origin | frontend API services | No credentials allowed |
| `VITE_CONVERSATION_PROCESSING_TIMEOUT_MS` | Frontend processing timeout, milliseconds; positive finite | 600000; A/B/C 600000 | `apiConversationService.ts` | No |
| `VITE_ENROLLMENT_DURATION_SECONDS`, `VITE_MAX_ENROLLMENT_PARTICIPANTS` | Duration 1–120 seconds; participant cap integer 2–5 | 15/5 fallback and profiles | `frontend/src/App.tsx` | No |
| `VITE_ENROLLMENT_MOCK_OUTCOME` | Mock failure only when literal `failure` in dev | success; profiles success | `frontend/src/App.tsx` | No |
| `VITE_SHOW_TRANSCRIPTION_DEBUG`, `VITE_DEV_TRANSCRIPT_DEBUG` | Dev panel flags; first takes precedence when present | off; profiles false | `frontend/src/App.tsx` | No |
| `ENABLE_TRANSCRIPTION_DEBUG`, `TRANSCRIPTION_DEBUG_TRANSCRIPTS` | Legacy development debug helper; first takes precedence when present | off; profiles false | `transcription_client.development_transcript_debug_enabled` | No |

`VOICE_MATCHING_MODE` is used by the standalone matching policy/demo; the live service explicitly uses cluster mode. The older normal frontend developer panel expects fields the current conversation route does not populate; setting its legacy flags does not enable an alternate public diagnostics endpoint. Manual settings remain subject to their individual consumers: the profile inspector validates supported values, but it is not a universal startup validator for processes launched outside these scripts.

## Safe inspection

From the project root:

```powershell
cd .\backend
.\.venv\Scripts\python.exe .\dev_configuration.py inspect --profile local
.\.venv\Scripts\python.exe .\dev_configuration.py assets
```

`inspect --profile` reports a proposed profile in the inspecting process; plain `inspect` reads the current process and backend `.env` only. It cannot inspect the environment of an already-running service or Vite's `.env.local`. `assets` checks file presence without loading models or downloading. Output deliberately excludes tokens, keys, raw environment values, participant data and transcripts.
