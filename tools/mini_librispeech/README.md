# Mini LibriSpeech local development experiments

This directory prepares controlled tests from public, prerecorded read speech.
It is separate from family research data and does not modify the application.
All generated data is under the Git-ignored `data/` directory. The model
evaluation is local, CPU-only, and does not upload audio. The dataset download
itself requires internet access.

## Source and attribution

The source is [OpenSLR SLR31, Mini LibriSpeech](https://www.openslr.org/31/),
specifically `dev-clean-2.tar.gz`. OpenSLR identifies the resource as licensed
under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).
It is a subset of the [LibriSpeech corpus](https://www.openslr.org/12/), created
by Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev Khudanpur from
LibriVox audiobooks. Please credit the dataset authors and OpenSLR and link to
the license when sharing results or derived recordings; disclose that clips
were selected, joined, overlapped, truncated and/or volume-adjusted. No
endorsement by the authors is implied. Check the source archive and license
for attribution requirements before redistributing derived material.

OpenSLR publishes an MD5 checksum for the archive. The downloader fetches the
official checksum, checks it against the expected published value
`6d7ab67ac6a1d2c993d050e16d61080d`, verifies the downloaded archive, and rejects
archive links, traversal, and oversized extractions. MD5 here checks against the
publisher's provided checksum; it is not a signature or proof of provenance.
This workspace's download was successfully verified and extracted.

## Prepare and repeat

Use Windows PowerShell from the repository root. The existing diarization
environment contains PyAV, NumPy and PyTorch; nothing is installed by these
scripts. The first command downloads approximately 120 MiB and extracts it:

```powershell
cd <project-root>
.\backend\.venv-diarization\Scripts\python.exe tools\mini_librispeech\download_dataset.py
.\backend\.venv-diarization\Scripts\python.exe tools\mini_librispeech\prepare_experiments.py --seed 42 --silence 0.5 --output-name my_run
```

The downloader refuses to overwrite an existing extraction; skip it if the
dataset was already prepared. The preparer refuses to overwrite a nonempty
output directory. To repeat the same seed safely, choose another fresh name:

```powershell
.\backend\.venv-diarization\Scripts\python.exe tools\mini_librispeech\prepare_experiments.py --seed 42 --silence 0.5 --output-name repeat_42
```

The seed controls speaker/clip ordering. Identical data and code should select
the same clips; model inference itself can vary by platform and version. To
change the pause between non-overlapping turns, change `--silence` in seconds.

The prepared output contains:

- `selection.json`: P01–P05, original source identifiers, chapters and
  disjoint enrollment, calibration, evaluation and conversation allocations.
- `enrollment/Pxx_5s.wav`, `_10s.wav`, `_15s.wav`, `_20s.wav`: progressively
  longer versions made from the *same* person's enrollment-only clips. They
  are nested duration conditions, not independent enrollment recordings.
- `calibration/` and `evaluation/`: two independent-source WAV utterances per
  person and split; `sample_index.json` records their source IDs.
- `conversations/`: 12 WAV/JSON pairs covering 2/3/4/5 voices, an enrolled
  person silent, a dominant speaker, short turns, overlapping clips, P05 as
  an unenrolled person, different volumes and two independent rounds. The
  scenario files use distinct conversation-source utterances across all
  generated scenarios, including both rounds. P05 enrollment files are
  prepared for optional closed-set experiments, but the default evaluator
  enrolls P01–P04 only.

All output audio is 16 kHz mono PCM WAV. Source files are never changed. Split
assignment rejects repeated source identifiers and byte-identical files; it
cannot detect every acoustically identical re-encoding. Pseudonyms are not
anonymous: the ignored selection manifest retains source IDs for provenance.
Chapter separation is partial because the chosen people have only 2–3
chapters. Calibration and evaluation use distinct recordings but can share a
chapter, and some enrollment clips share that chapter too. Conversation clips
come from a different chapter. This is not a strict independent-condition test.

The 5/10/15/20-second enrollment samples measure decoded **audio duration**,
including pauses. They do not establish that all those seconds contain speech.
The provided JSON gives exact source-clip boundaries and clip-overlap schedules,
not manually verified speech boundaries. `speech_intervals` is `null`; a
single source clip may contain silence. Do not treat these source-clip bounds
as speech ground truth or calculate DER from them.

## Verify and inspect scenarios

```powershell
.\backend\.venv-diarization\Scripts\python.exe -m unittest discover -s tools\mini_librispeech -p test_framework.py -v
Get-ChildItem tools\mini_librispeech\data\prepared_v2\conversations
```

This workspace already has `prepared_v2`, generated with seed 42 and 0.5 s
silence. Verify the relevant `.json` next to a `.wav`; `clip_activity` records
the active clip count and overlaps. The four tests cover unsafe archive paths,
split reuse, proxy overlap handling, and real output format/reference checks.

## Local model experiments

The evaluator runs the existing diarization worker in its own process, then
loads the existing WeSpeaker extractor and applies the existing segment-level
matching logic. P01–P04 are experimental enrolled profiles; P05 is unknown.
Automatic speaker-count example:

```powershell
.\backend\.venv-diarization\Scripts\python.exe tools\mini_librispeech\evaluate.py --prepared prepared_v2 --scenario 01_two_speakers
```

For a controlled known-count comparison, add `--speakers 2`. Replace the
scenario name with any `.wav` basename from `conversations`. Add
`--transcribe` to run the existing Faster-Whisper word timestamp worker and
speaker alignment before loading the embedding model. Models run sequentially
in the existing separate Python environments; this option requires both
cached model installations. The result gives only word counts and uncertainty,
not a transcript file. Re-run once per scenario, including `11_round_1` and
`11_round_2`, so previous discussion recordings are not accumulated.

Matching acceptance is disabled by default. For an explicitly experimental
run, provide **all** of `--similarity`, `--margin` and `--min-speech` using
thresholds calibrated on the calibration split. The extraction gate
`--extract-min-seconds` defaults to 1 second of *interval*, not verified speech.
No values are recommended here: the existing Phase 7.5 report found no
validated thresholds. The standalone score and duration comparisons are
experimental; they are not wired to the live profile manager or application.
The existing main-backend profile manager uses a separate environment, so
this tool keeps temporary profiles in the evaluator process and calls the
existing matcher directly. It does not persist vectors.

The output identifies speaker counts, durations and rates for matching against
**clip activity**, timings and the evaluator process's peak working set.
Overlapping reference clips are excluded from attribution proxy rates. A clip
can contain silence, so these are not measured speech attribution accuracy,
false acceptance/rejection rates for real speech, or diarization error rates.
The child diarization worker's peak memory is not measured. Without reviewed
speech annotations, DER is explicitly `null`. If matching is disabled, the
UNKNOWN results reflect policy, not a model accuracy measurement.

For meaningful DER and participant-attribution metrics, create and manually
review time-aligned speech/overlap reference annotations, then use the existing
Phase 6/7 benchmark tools with those references and independently selected
calibration parameters. Do not use final evaluation samples to pick thresholds.
Different samples from the same few readers are correlated; report raw counts,
dataset size and uncertainty, and avoid generalizing from this small subset.

## Current run and limitations

The verified source checksum, five-speaker selection, split checks and
generated WAV/reference structure were tested locally. At the time of this
run only about **0.79 GiB** of RAM was available, below the existing
diarization worker's 1 GiB minimum. A subsequent evaluator attempt failed in
the local model worker; its original error output did not distinguish memory
pressure from another worker failure. Completed model inference, real latency,
memory, DER and identification accuracy were **not measured**. Close other
memory-intensive applications, verify sufficient available RAM, and run the
commands above. A 1 GiB availability check is a minimum guard, not a guarantee
that inference will fit.

This dataset contains controlled adult-style read speech. It does not establish
accuracy on spontaneous family conversation, overlapping family speech,
children, accents, recording devices, or healthcare populations.
