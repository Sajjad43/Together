# Standalone speaker alignment

This development tool runs the existing transcription and diarization models in
separate sequential subprocesses. It prints sensitive transcript text to the
terminal, keeps intermediate results in memory, and does not integrate with the
application. Use fictional recordings and avoid saving or sharing the output.

```powershell
cd backend
.\.venv-diarization\Scripts\python.exe -m diarization.alignment_dev "C:\path\fictional.mp3" --speakers 3 --summary
```

The comparison always runs unrestricted automatic detection and then the exact
count supplied by `--speakers` (default 3 for this development comparison).
For a paused discussion, provide the independently encoded segment paths in
order. They are decoded individually before joining the waveforms for one
diarization pass; a new command represents a new discussion round. The
`--silence-threshold` option controls turn splitting in seconds. Omit
`--summary` to print the complete structured word-level result.

Unknown and uncertain attribution must be reviewed. Speaker labels are not
identities, are not stable across runs, and do not establish accuracy. When a
transcription segment lacks a word list, its text is retained as one unknown
entry, so word counts for that case are entry counts rather than reliable
lexical word counts. Real multi-segment recordings and manually annotated
speaker references remain necessary before integration.

Run pure alignment tests with:

```powershell
.\.venv-diarization\Scripts\python.exe -m unittest diarization.test_speaker_alignment -v
```
