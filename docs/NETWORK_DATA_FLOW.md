# Network and data flow

```mermaid
flowchart LR
  Mic[Microphone] --> Browser[Browser memory: audio and session credentials]
  Browser -->|multipart / API on configured origin| API[Backend: authorization and request processing]
  API --> Spool[Framework upload spool: RAM or OS temp]
  Spool --> Tmp[Request-specific temporary audio]
  Tmp -->|loopback HTTP| STT[Local STT: temporary copy and transcript]
  Tmp -->|local subprocess paths| Dia[Local diarization worker]
  Tmp -->|local subprocess paths| Voice[Local voice worker: embeddings]
  Voice --> Session[Session RAM: profiles, aliases, token, recovery records]
  STT --> Round[Round RAM: transcript and timestamps]
  Dia --> Round
  Session --> Round
  Round -->|scripted next prompt; public diagnostics only when enabled| Browser
  Tmp -.->|after request| Removed[Best-effort removal]
  Round -.->|after round| Removed
  Session -.->|end or expiry| Removed
```

Source inspection: browser calls the configured backend (Vite's dev proxy targets loopback); backend transcription client accepts only HTTP loopback and disables environment proxy use. An optional shared secret protects STT only if configured on both services. Local HTTP is not encrypted and another local process can interact with a service if host controls are inadequate. Voice and diarization use subprocess pipes, not an external API; worker stderr is discarded and stdout carries protocol data including ephemeral embeddings, not ordinary human-readable logs. Cached local inference sets Hugging Face offline/telemetry settings, and Whisper loader requests local files only; diarization and voice workers set offline and disable pyannote metrics. Explicit model download and package installation tools require network and are separate from normal inference.

Application source search found no analytics SDK, remote fonts or remote assets. Dependencies, browser extensions, OS components and deployment proxies were not independently audited. Configuration can change browser/backend origin. No packet capture, firewall isolation test, actual audio upload, or live model inference was performed for this step, so absence of all runtime external traffic is not proven.
