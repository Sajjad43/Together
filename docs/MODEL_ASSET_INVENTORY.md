# Model asset inventory

These are presence and size observations on the audited machine, not verification of model inference, file integrity, license compliance for a particular use, or a clean download. Model files are ignored by Git and were not downloaded or modified in this step.

| Asset | Purpose / identifier | Expected location and observed size | Environment / loading | Availability and licensing |
|---|---|---|---|---|
| Faster-Whisper tiny.en | English speech transcription, `Systran/faster-whisper-tiny.en` | `backend/transcription/models/models--Systran--faster-whisper-tiny.en/` cache; approximately 78.1 MB in the inspected cache. Local `refs/main` recorded revision `0d3d19a32d3338f10357c0889762bd8d64bbdeba`. | `.venv-stt`; `transcription/model_loader.py` uses Faster-Whisper/CTranslate2, CPU/int8 by profile and `local_files_only=True`. | The [model repository](https://huggingface.co/Systran/faster-whisper-tiny.en) identifies MIT licensing. Initial download requires network access and any applicable provider terms; inference is configured offline. |
| Pyannote Community-1 | Multi-speaker diarization, `pyannote/speaker-diarization-community-1` | `backend/diarization/models/community-1/`; inspected tree approximately 33.7 MB, including segmentation and embedding. Local metadata recorded revision `3533c8cf8e369892e6b79ff1bf80f7b0286a54ee`. | `.venv-diarization`; `diarization/worker.py` loads the local pipeline on CPU and preserves overlap intervals. | The [model card](https://huggingface.co/pyannote/speaker-diarization-community-1) describes CC-BY-4.0 and gated access requirements. Confirm access and license terms before obtaining or redistributing. |
| WeSpeaker embedding | Voice enrollment and matching, bundled WeSpeaker VoxCeleb ResNet34 LM checkpoint | `community-1/embedding/pytorch_model.bin`, approximately 26.6 MB, included in the Community-1 tree size above. | `.venv-diarization`; `diarization/voice_embedding.py` loads this local checkpoint and fingerprints it for model identity. | The [embedding model documentation](https://huggingface.co/pyannote-community/speaker-diarization-community-1/blob/main/embedding/README.md) discusses source-data licensing. Verify the exact checkpoint, provenance and permissions before reuse. |
| Segmentation and PLDA support | Community-1 segmentation and clustering dependencies | `community-1/segmentation/pytorch_model.bin` approximately 5.9 MB; `community-1/plda/plda.npz` and `xvec_transform.npz` approximately 0.27 MB combined. Included in the tree total. | `.venv-diarization`; referenced by the local Community-1 `config.yaml`. | Distributed as part of the local pipeline; check component provenance and permissions separately. |

Check the expected files without loading models or accessing the network:

```powershell
cd .\backend
.\.venv\Scripts\python.exe .\dev_configuration.py assets
```

The checker returns booleans for `whisper_tiny_en`, the currently selected `whisper_selected_model`, `community1`, and `wespeaker`. It checks required names only; a true result does not verify hashes, file contents, model compatibility, sufficient RAM or accepted licensing. The current tiny.en profile check returned true for all four. Assets are deliberately excluded from Git. See [DEPENDENCY_MANAGEMENT.md](DEPENDENCY_MANAGEMENT.md) for environment requirements and [CONFIGURATION_GUIDE.md](CONFIGURATION_GUIDE.md) for cache restrictions.
