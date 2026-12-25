type DevelopmentTranscriptPanelProps = {
  transcript: string | null
  onClear: () => void
}

/** Loaded only in a Vite development build with the explicit debug flag. */
export default function DevelopmentTranscriptPanel({ transcript, onClear }: DevelopmentTranscriptPanelProps) {
  if (!transcript) return null

  return <aside className="development-transcript-panel" aria-label="Development transcript inspector">
    <p className="development-transcript-panel__label">Development transcript — sensitive</p>
    <p className="development-transcript-panel__notice">Visible only on this local development page. It is not saved.</p>
    <p className="development-transcript-panel__text">{transcript}</p>
    <button className="development-transcript-panel__clear" type="button" onClick={onClear}>Clear transcript</button>
  </aside>
}
