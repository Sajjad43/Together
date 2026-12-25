# Step 7.9F.1 — Git repository completeness and source protection

Audit date: 2026-12-25. **Verdict: READY WITH LIMITATIONS.** The source is eligible for Git and ignore coverage has improved, but it remains largely untracked and requires human review before staging. No files were staged, committed, pushed, deleted or migrated; no application behavior, active environment files or dependencies were changed. A local commit would still need deliberate staging and review.

## Repository state

| Item | Observed state |
|---|---|
| Repository root | Workspace root (`FamilyConversationAgent/`). |
| Branch and history | `master`; one existing commit, `bcb2f26`, dated 2026-12-22. |
| Remotes | `git remote` returned no configured names. No remote URLs or credentials were printed. |
| Tracked files | 40; no backend source files are tracked. |
| Staged changes | None, checked with `git diff --cached --name-only`. |
| Modified tracked files | 15 at inspection, including root `.gitignore`, frontend code, examples and docs; user changes predate this audit except the additional root ignore rules. |
| Untracked files | 156 eligible files after ignore changes and before this report was created; includes source, documentation, examples and historical reports. This count is not a source-only count. |
| Untracked source files | **110** using the explicit extension set `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.css`, `.html`, `.ps1` under `backend/`, `frontend/`, `tools/`, and `documentation/`: 82 backend, 24 frontend, 4 tools. This definition excludes Markdown, JSON, dependency manifests and `.gitkeep` files. |
| Nested repositories | No Git submodule entries in the index and no nested `.git` directories found in the project source directories searched; dependency/model/data trees and inaccessible cache directories were excluded from that traversal. No assertion is made about every ignored file. |
| Approximate portable source size | 815,112 bytes (~0.78 MiB) across 165 eligible tracked/untracked files selected from backend, frontend source/manifests/config, and mini-LibriSpeech scripts before this report. Includes small documentation/examples within those trees; excludes model weights, virtual environments, audio, root historical reports and generated outputs. It is an estimate, not a migration package. |

Counts describe the working tree at audit time and change when files are added. Earlier Git status emitted access-denied warnings for local cache directories; their names are now ignored and they were not inspected or removed.

## Required files missing from Git

The **entire `backend/` implementation is untracked**, including `main.py`, `routes/`, `services/`, `models/`, `requirements.txt`, `start_public_audio_testing.py`, `transcription/`, `diarization/`, tests, benchmarks, `.env.example` and its local `.gitignore`. In particular, `backend/diarization/test_diarization.py` contains `decode_audio` used by the real `diarization/worker.py` and `voice_embedding.py`; its test-like filename must not cause it to be omitted. `backend/models/*.py` contains runtime application schemas, not downloaded model weights.

Untracked frontend code includes the real and mock enrollment components, `PublicAudioTesting.tsx`, enrollment services and types, their tests, and `frontend/start_public_audio_testing.ps1`. The previously tracked frontend files also contain unstaged modifications that need review. `tools/mini_librispeech/` contains untracked scripts and a README. `documentation/` contains the seven pre-Phase-8 audit documents. The root `PHASE_7_9B_FROZEN_CONFIG.json` is untracked and eligible, but contains a local absolute dataset path and should be reviewed for path disclosure before sharing. Historical `PHASE_*.md` reports are untracked and need individual content/privacy review; do not stage them wholesale.

No required application source was identified as incorrectly ignored in the paths checked. `git check-ignore` confirmed `backend/models/conversation.py`, `backend/diarization/test_diarization.py`, and the frozen configuration are **not ignored**; `frontend/package-lock.json` remains tracked. This is not proof that every conceivable file is present: use the commands below and review imports, tests and data separately. `backend/requirements.txt` does not explicitly list `python-dotenv` despite its runtime import; no complete platform-specific diarization dependency lock was found. These are reproducibility risks, not files to invent during this protection task.

## Sensitive and generated material

| Category | Observed locations / protection | Review limits |
|---|---|---|
| Active environment configuration | `backend/.env`, `frontend/.env`: ignored. | Existence checked; values are not reproduced here. Keep secrets separate and do not stage. |
| Model caches and virtual environments | `backend/.venv/`, `.venv-stt/`, `.venv-diarization/`, `backend/diarization/models/`, `backend/transcription/models/`, `frontend/node_modules/`: ignored. | Models and packages are separately required for execution, but should not be copied into source control. |
| Public recordings / data | Local data directories and audio extensions are ignored; dataset roots are outside the repository. | Ignoring cannot classify data or protect copies under unknown names/extensions. |
| Transcripts and diagnostics | `phase_7_9d_output/`, `phase_7_9d2_output/`, `phase_7_9c_results/` are ignored. `PHASE_7_9D_TRANSCRIPTION_REPORT.md` contains generated transcripts and is now ignored, even though its input is described as public. Root scores and per-round CSV, and `backend/benchmarks/benchmark_results.csv`, are now ignored. | Existing files remain on disk; verify their provenance and any redistribution conditions separately. Other historical reports can contain fictional examples, local paths or results and need individual review. |
| Embeddings and arrays | `backend/diarization/embeddings/` was already ignored; root rules now ignore `.npy` and `.npz`. | These extensions can also hold legitimate fixtures; future necessary fixtures require an explicit reviewed exception. Other vector formats are not automatically protected. |
| Credentials / keys | `.env`, `.env.*` except examples, `*.pem`, `*.key`, `*.p12`, `*.pfx` are ignored. A filename-only high-confidence content pattern scan of accessible source and separately tracked `HEAD` content found no matches for common private-key headers or token formats. | Pattern matching is incomplete; does not prove absence of secrets, does not scan all ignored/model/dependency data, and may miss other credentials or participant information. No secret values were displayed. |
| Temporary files / logs | Request temporary audio is outside source under the OS temp directory; ignored log and cache paths are not committed by default. | Crashes and alternate paths still require operational cleanup and privacy review. |

No tracked audio/key file was found by filename/extension review. This is not a comprehensive secret scan of all historical Git objects; do not rewrite history as part of this step. Tracked examples and frontend modifications should still be reviewed for inadvertent local information and changes in behavior before committing. Git ignore does **not** untrack already tracked files and is not a confidentiality boundary.

## Ignore rule changes and validation

Root `.gitignore` now covers cross-directory Python environments and caches, local `.env` with `.env.example` exception, common private-key containers, model checkpoints and Hugging Face caches, additional audio formats, array artifacts, generated caption files and the specific benchmark output directories/files listed above. Existing nested `backend/.gitignore` and `frontend/.gitignore` were retained. `backend/models/` is not broadly ignored; its Python schemas remain eligible. `PHASE_7_9B_FROZEN_CONFIG.json` and source/test files remain eligible. Exact historical result paths are used rather than ignoring all Markdown, JSON, CSV or `test_*` files. Because some rules are extension-based, future intentionally shareable binary assets/fixtures require an explicit review and exception.

`git check-ignore -v` confirmed representative active env files, all three virtual environments, both model locations, the three experiment output directories and the transcript report are ignored. `git add --dry-run` on the candidate source directories and frozen config listed the backend schemas, runtime decoder, tests and frontend source without staging. An initial sandboxed dry run could not create Git's temporary index lock; the authorized rerun completed successfully. Ignored does not mean securely deleted or guaranteed safe outside these paths.

## Recommended files to add after review

Review the dry-run list and changes before taking any action:

1. Root `.gitignore`; all eligible files in `backend/` (application, routes, services, Python schemas, transcription, diarization, workers, tests, benchmark scripts, templates and local startup); `PHASE_7_9B_FROZEN_CONFIG.json` after reviewing its local path.
2. `frontend/src/`, `frontend/vite.config.ts`, `frontend/.env.example`, `frontend/README.md`, `frontend/start_public_audio_testing.ps1`; existing tracked `frontend/package.json`, `package-lock.json`, TypeScript configs and `index.html` are already in the index but should be included if modified. Review all tracked frontend changes.
3. `tools/mini_librispeech/` source/README (its downloaded `data/` is ignored), `documentation/` and this `docs/GIT_READINESS_REPORT.md`.
4. Only individually reviewed historical `PHASE_*.md` reports if they are needed; never automatically add the ignored transcript report, scores or benchmark result directories. Consider whether documentation referring to locally retained reports needs a separately sanitized, shareable replacement.

From the repository root, after review, a future explicit staging workflow could be:

```powershell
git status --short --untracked-files=all
git diff -- .gitignore frontend
git add --dry-run -- .gitignore backend frontend/src frontend/vite.config.ts frontend/.env.example frontend/README.md frontend/start_public_audio_testing.ps1 frontend/package.json frontend/package-lock.json frontend/tsconfig.json frontend/tsconfig.app.json frontend/tsconfig.node.json frontend/index.html tools/mini_librispeech documentation docs PHASE_7_9B_FROZEN_CONFIG.json
# Examine every listed path and its content; stage only after review:
git add -- .gitignore backend frontend/src frontend/vite.config.ts frontend/.env.example frontend/README.md frontend/start_public_audio_testing.ps1 frontend/package.json frontend/package-lock.json frontend/tsconfig.json frontend/tsconfig.app.json frontend/tsconfig.node.json frontend/index.html tools/mini_librispeech documentation docs PHASE_7_9B_FROZEN_CONFIG.json
git status --short
git diff --cached --stat
git diff --cached --check
git diff --cached
git ls-files --others --exclude-standard
# Only after reviewing the staged content and remaining untracked paths:
git commit -m "Track Together application source and documentation"
git status --short
```

These commands are instructions only; the staging and commit commands were not run. `git diff --cached` may display sensitive data if review failed, so run it in a private terminal. The dry run is a point-in-time preview; new unignored files could appear before staging. No unrestricted `git add .` or push is recommended. If any candidate contains secrets, recordings, transcripts, participant data, model weights or unwanted local paths, exclude or sanitize it before staging; do not rely solely on ignore rules.

## Lightweight regression verification

| Check | Result | Qualification |
|---|---|---|
| Backend `.venv` `pytest tests -q -p no:cacheprovider` | 84 passed, 2 skipped | Tests include simulated inference; warnings reported. |
| STT `.venv-stt` selected service/transcription/word timestamp pytest files | 5 passed, 1 skipped | No heavy inference. |
| Diarization `.venv-diarization` `unittest diarization.test_speaker_alignment` | 4 passed | Lightweight alignment tests. |
| Frontend `npm run test` | 30 passed across 8 test files | Simulated browser/media. |
| Frontend `npm run build` | Passed TypeScript and Vite production build | Build outputs are ignored; no physical microphone or ML benchmark was run. |

Tests support that the ignore-only change did not affect the checked application behavior; they do not prove complete functionality or data protection. Remaining blockers before claiming a protected, complete commit are the unstaged review, missing dependency specification, historic/output sensitivity review, possible unknown-format secrets and the fact that nothing has yet been committed.
