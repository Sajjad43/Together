import { useEffect, useState } from 'react'
import type { CompletedRecording } from '../hooks/useAudioRecorder'

type AudioTestingPanelProps = { recording: CompletedRecording | null }

function formatBytes(bytes: number) {
  return bytes < 1024 * 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function AudioTestingPanel({ recording }: AudioTestingPanelProps) {
  const [duration, setDuration] = useState<number | null>(null)
  const [audioUrl, setAudioUrl] = useState<string | null>(null)

  useEffect(() => {
    if (!recording) return
    const url = URL.createObjectURL(recording.blob)
    queueMicrotask(() => { setAudioUrl(url); setDuration(null) })
    return () => URL.revokeObjectURL(url)
  }, [recording])

  if (!recording || !audioUrl) return null

  return <aside className="audio-testing-panel" aria-label="Development audio testing panel"><p className="audio-testing-panel__label">Development audio check</p><audio controls src={audioUrl} onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)} /><dl><div><dt>Size</dt><dd>{formatBytes(recording.blob.size)}</dd></div><div><dt>Format</dt><dd>{recording.mimeType}</dd></div><div><dt>Duration</dt><dd>{duration === null || !Number.isFinite(duration) ? 'Loading…' : `${duration.toFixed(1)} seconds`}</dd></div></dl></aside>
}
