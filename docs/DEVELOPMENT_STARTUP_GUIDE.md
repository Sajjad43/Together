# Development startup guide

Open PowerShell in the project root. These single commands launch isolated process-scoped profiles; no packages are installed and no `.env` file is overwritten.

```powershell
# A — frontend practice using mock conversation and enrollment
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-mock.ps1

# B — real local backend, STT and automatic diarization; identity acceptance off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1

# C — allowlisted public audio, experimental matching and protected diagnostics
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-public-testing.ps1
```

Keep the selected window open. Default browser addresses: mock **http://127.0.0.1:5175/**, local **http://127.0.0.1:5176/**, public **http://127.0.0.1:5174/dev/public-audio**. For C, choose a private testing key of at least 24 ASCII characters when prompted, then enter it on the page; it is not displayed as you type. Use only the supplied benchmark WAVs. The public launcher verifies the original frozen artifact and refuses the sanitized example.

The launcher checks installed environments/packages, local model-file presence for B/C, configuration and ports before starting anything. Even mock mode requires the lightweight `backend/.venv` for the shared configuration CLI plus Node and existing frontend dependencies; it does not start a backend or model service. It starts only loopback services and checks its own STT model health, backend health and frontend HTTP response. B/C use a fresh in-memory shared secret between their managed backend and STT service. It does not reuse an occupied port or kill its owner, because another process's exact configuration, secret and model revision cannot be safely established from a basic health endpoint. It fails with a message instead. Services already running on your machine are not altered.

Default ports: A frontend 5175; B frontend 5176, backend 8010, STT 8001; C frontend 5174, backend 8011, STT 8001. If a default is occupied, either use the existing application according to its own instructions or choose distinct free ports, for example:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1 -FrontendPort 5192 -BackendPort 8092 -SttPort 8093
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-public-testing.ps1 -FrontendPort 5193 -BackendPort 8094 -SttPort 8095
```

Starting a second STT service consumes additional memory; the existing memory guard can refuse it. Do not stop an unrelated service merely to free a port. End the family session and wait for processing to finish, then press Ctrl+C in the launcher window. The launcher attempts to stop only the child processes it started. These Windows process stops are not a guarantee of graceful cleanup during inference or after forced termination; check the application's temporary-data policy if a process or computer crashes. Do not close the window while audio is processing.

Use `-CheckOnly` with any command to validate dependencies, assets, settings and port availability without starting services or loading a model. `-RunSeconds N` is a short automated smoke option, not a participant workflow. See [configuration](CONFIGURATION_GUIDE.md), [dependencies](DEPENDENCY_MANAGEMENT.md), and [model assets](MODEL_ASSET_INVENTORY.md). The existing manual `backend/start_public_audio_testing.py` and `frontend/start_public_audio_testing.ps1` remain available; the new launcher uses the same public policy definitions while managing the full stack.

Mock startup and cleanup were actually exercised. B/C were checked with `-CheckOnly` on alternate ports; their complete managed startup, interactive Ctrl+C behavior and real audio processing have **not** been verified in this step.
