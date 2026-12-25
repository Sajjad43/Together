# Together local pipeline benchmark

## Scope and hardware

One 18.99-second, previously used three-speaker test MP3 was available. No
separate 15, 30, 60, 120, 180, or 300-second samples were available; no
measurements for those durations are implied. The stated machine is Windows 11,
AMD Ryzen 5 7520U (4 cores / 8 logical processors), approximately 14 GB RAM,
CPU only. A manually annotated speaker reference was not supplied.

The local models were Faster-Whisper 1.2.1 / CTranslate2 4.9.4, tiny.en CPU
INT8, and pyannote.audio 4.2.0 Community-1 on PyTorch 2.16.0+cpu. Four passes
were run per configuration: the first after model initialization and three
subsequent passes with that model resident in its worker. Models ran in
separate sequential environments, not concurrently.

## Results

| Configuration | Cold total estimate | Warm estimate avg / min / max | Warm estimated real-time factor | Detected speakers | Unassigned / ambiguous |
|---|---:|---:|---:|---:|---:|
| A: transcription only | 2.76 s | 1.69 / 1.68 / 1.70 s | 0.089 | n/a | n/a |
| B: words + automatic diarization | 25.18 s | 21.36 / 20.44 / 22.06 s | 1.125 | 2 | 2 / 1 |
| C: words + three speakers | 23.41 s | 18.97 / 18.95 / 19.01 s | 0.999 | 3 | 2 / 0 |

These totals are **estimates reconstructed from measured stages**, not direct
end-to-end live request timings. Each configuration batches four transcription
runs in one worker, exits it, and then batches four diarization runs in another.
Measured process startup and IPC overhead is amortized across the four runs;
that accounting does not represent the actual overhead of a single production
request. A separate decode probe is also included in the totals in addition to
the transcriber's own decoding. The cold number includes measured model-load
times, not a cold OS filesystem cache. Startup/import time is included only
through amortized worker overhead. Warm model residency is real but the two
models are not kept resident simultaneously. Run-specific data is in the CSV.

For warm runs, A inference took 0.959–0.986 s; B transcription took
1.089–1.464 s and diarization 13.78–15.47 s; C transcription took
1.056–1.090 s and diarization 13.06–13.10 s. Alignment was below 0.001 s per
run. The STT decode/signal probe was roughly 0.019–0.035 s and diarization's
decode was about 0.016–0.020 s. Model loading was 0.96 s for A, 4.02 s total
for B, and 3.61 s total for C in these runs. These durations are individual
measurements, not device guarantees.

The estimated warm additional latency versus A was approximately 19.67 s for
B and 17.28 s for C. Under the provisional engineering categories, A falls
under 5 s, B in 20–30 s, and C in 10–20 s. These are not usability thresholds;
later LLM inference and real service overhead will add latency. Measure actual
per-request wall time in the eventual integrated service before drawing a live
experience conclusion.

## Memory and accuracy

Sampled peak combined parent-and-worker working set was approximately 256 MiB
for A, 2,190 MiB for B, and 2,205 MiB for C. These are batch-wide sampled
peaks, not separate peaks per request; sampling can miss brief spikes. Available
system memory before workers ranged from approximately 1.64 to 2.14 GiB. The
OS may page under this pressure. Pyannote emitted a short-slice standard
deviation warning, although each run completed.

The recording is known to contain three speakers, but B estimated two. C was
given the count of three. This does not establish whether C attributed each
word correctly. No DER or speaker-confusion score is available without a
manually annotated reference. The local development command prints annotated
turns for review; no transcript is written to CSV or this report. The
zero-duration word and another uncertain word were retained as UNKNOWN. Review
both recognition and attribution against audio before relying on results.

## Recommendations

For local development, use A for responsive transcription-only workflows and
evaluate C only when the speaker count is genuinely known; use B when it is
not. Pyannote is the measured bottleneck. Consider warm workers with explicit
memory limits, avoiding duplicate decoding, and measuring real process IPC and
queueing before optimizing model settings. Test longer fictional discussions,
multiple pause/resume segments, repeated sessions, and reference-annotated audio.

For a future university server, start with independently managed transcription
and diarization workers, bounded queues, resource monitoring and measured
end-to-end latency. CPU/GPU hardware choice, capacity, model sizes and privacy
controls require server-specific measurements and review; none were measured
here. No inference API or deployment was added by this benchmark.

## Repeating

```powershell
cd backend
.\.venv-diarization\Scripts\python.exe -m benchmarks.benchmark_pipeline "C:\path\fictional.mp3" --speakers 3
```

Use one or more independent fictional recording paths. The command overwrites
the metrics-only `benchmark_results.csv` and prints sensitive test transcript
text to the terminal. With one audio input, `--reference-rttm C:\path\ref.rttm`
enables DER and confusion calculations (zero collar, overlap included).
