import { useState } from 'react'
import type { DevelopmentDebug } from '../types/conversation'

type Props = { result: DevelopmentDebug | null; phase: 'idle' | 'processing' | 'error'; diagnostic?: string | null; onClear: () => void }
const tabs = ['Overview', 'Aggregate Transcript', 'Speaker Dialogue', 'Participation', 'Performance'] as const
const colors = ['#27775f', '#326eaa', '#7854a3', '#b46b2c', '#24817c', '#9b4e6f', '#5a6c9a']
const color = (speaker: string) => speaker === 'UNKNOWN' ? '#747d78' : speaker === 'AMBIGUOUS' ? '#b88227' : colors[(Number(speaker.match(/\d+$/)?.[0] ?? 0)) % colors.length]
const number = (value: number | null | undefined, suffix = '') => typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(2)}${suffix}` : 'N/A'
const timestamp = (value: number | null | undefined) => number(value, ' s')

function overlapDuration(intervals: DevelopmentDebug['speaker_intervals']) {
  const overlap: [number, number][] = []
  intervals.forEach((a, i) => intervals.slice(i + 1).forEach((b) => {
    const start = Math.max(a.start, b.start), end = Math.min(a.end, b.end)
    if (a.speaker !== b.speaker && start < end) overlap.push([start, end])
  }))
  overlap.sort((a, b) => a[0] - b[0])
  let total = 0, previousEnd = -Infinity
  for (const [start, end] of overlap) { total += Math.max(0, end - Math.max(start, previousEnd)); previousEnd = Math.max(previousEnd, end) }
  return total
}

export default function DeveloperPanel({ result, phase, diagnostic, onClear }: Props) {
  const [tab, setTab] = useState<(typeof tabs)[number]>('Overview')
  const data = result
  const speakers = data ? Object.keys(data.speaking_duration_per_speaker ?? {}).sort() : []
  const totalDuration = speakers.reduce((sum, speaker) => sum + data!.speaking_duration_per_speaker[speaker], 0)
  const totalWords = speakers.reduce((sum, speaker) => sum + (data!.word_count_per_speaker?.[speaker] ?? 0), 0)
  const overlap = data ? overlapDuration(data.speaker_intervals) : 0
  const metrics: [string, string][] = data ? [
    ['Audio duration', timestamp(data.audio_duration_seconds)], ['Audio upload', timestamp(data.audio_upload_seconds)],
    ['Audio validation and staging', timestamp(data.audio_validation_seconds)], ['Transcription', timestamp(data.transcription_seconds)],
    ['Diarization', timestamp(data.diarization_seconds)], ['Speaker alignment', timestamp(data.alignment_seconds)],
    ['Backend processing', timestamp(data.backend_seconds)], ['Frontend wait after Done', timestamp(data.frontend_wait_seconds)],
    ['Backend real-time factor', data.audio_duration_seconds > 0 && data.backend_seconds != null ? number(data.backend_seconds / data.audio_duration_seconds) : 'N/A'],
    ['Detected speakers', data.detected_speakers?.toString() ?? 'N/A'], ['Unassigned words', data.diarization_status === 'completed' ? String(data.unassigned_word_count) : 'N/A'],
    ['Ambiguous words', data.diarization_status === 'completed' ? String(data.ambiguous_word_count) : 'N/A'],
  ] : []
  return <details className="developer-panel" aria-label="Developer panel">
    <summary>Developer Panel <span>Local development · sensitive</span></summary>
    <div className="developer-panel__content">
      <p className="developer-panel__notice">Development only. Results are kept in this page’s memory; use fictional conversations.</p>
      <p role="status">{phase === 'processing' ? 'Processing the current discussion. Any results below are from the previous completed round.' : phase === 'error' ? 'The current discussion could not be processed. Any results below are from the previous completed round.' : data ? `Showing completed round ${data.round_id}.` : 'No completed discussion results yet.'}</p>
      {phase === 'error' && diagnostic && <p className="developer-panel__warning">{diagnostic}</p>}
      <button type="button" className="developer-panel__clear" onClick={onClear} disabled={!data}>Clear Results</button>
      <div className="developer-panel__tabs" role="tablist" aria-label="Developer panel sections">{tabs.map((item) => <button key={item} type="button" role="tab" aria-selected={tab === item} onClick={() => setTab(item)}>{item}</button>)}</div>
      <section role="tabpanel" aria-label={tab}>
        {!data ? <p>No transcription is available yet.</p> : <>
          {data.diarization_status === 'failed' && <p className="developer-panel__warning">Diarization failed; aggregate fallback was used ({data.fallback_status ?? 'reason unavailable'}).</p>}
          {tab === 'Overview' && <dl className="developer-panel__grid">{Object.entries({ 'Session ID': data.session_id, 'Completed round': data.round_id, 'Question discussed': data.question, 'Topic': data.topic, 'Recording duration': timestamp(data.audio_duration_seconds), 'Audio segments': data.audio_segment_count, 'Transcription model': data.transcription_model ?? 'N/A', 'Diarization model': data.diarization_model ?? 'N/A', 'Diarization': data.diarization_enabled ? 'Enabled' : 'Disabled', 'Speaker mode': data.speaker_mode ?? 'N/A', 'Configured speaker count': data.configured_speakers ?? 'N/A', 'Detected speakers': data.detected_speakers ?? 'N/A', 'Transcription status': data.transcription_status, 'Diarization status': data.diarization_status, 'Fallback status': data.fallback_status ?? 'None' }).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
          {tab === 'Aggregate Transcript' && <><p className="developer-panel__transcript">{data.transcript || 'No transcription is available.'}</p><p>{data.word_count} words</p><h3>Transcription segments</h3>{data.segments.map((segment, index) => <p key={index}><small>Recording {segment.source_segment_index} · {timestamp(segment.start_seconds)}–{timestamp(segment.end_seconds)}</small><br />{segment.text}</p>)}<details><summary>Word-level timestamps</summary><ul>{data.words.map((word, index) => <li key={index}>{timestamp(word.start_seconds)}–{timestamp(word.end_seconds)}: {word.text} {word.probability == null ? '' : `(probability ${number(word.probability)})`}</li>)}</ul></details></>}
          {tab === 'Speaker Dialogue' && <><p>Speaker assignments are automatically estimated. Labels may change between rounds.</p>{data.diarization_status !== 'completed' ? <p>Speaker dialogue is unavailable for this round.</p> : <>{overlap > 0 && <p className="developer-panel__warning">Overlapping speech detected: {timestamp(overlap)}.</p>}{data.turns.map((turn, index) => <article key={index} className="developer-panel__turn" style={{ borderLeftColor: turn.uncertain ? color('AMBIGUOUS') : color(turn.speaker) }}><strong>{turn.speaker}{turn.uncertain ? ' · Review attribution' : ''}</strong><small>{timestamp(turn.start)}–{timestamp(turn.end)} · {timestamp(turn.duration)}</small><p>{turn.text}</p></article>)}</>}</>}
          {tab === 'Participation' && <><p>These estimates describe speaking time, not meaningful participation or engagement.</p>{data.diarization_status !== 'completed' ? <p>Speaker statistics are unavailable for this round.</p> : <><p>Overlapping speech: {timestamp(overlap)}. Unknown words: {data.unassigned_word_count}; ambiguous words: {data.ambiguous_word_count}.</p>{speakers.map((speaker) => { const duration = data.speaking_duration_per_speaker[speaker], count = data.word_count_per_speaker?.[speaker] ?? 0, percent = totalDuration ? 100 * duration / totalDuration : 0; return <article key={speaker} className="developer-panel__participation"><strong style={{ color: color(speaker) }}>{speaker}</strong><div className="developer-panel__bar"><span style={{ width: `${percent}%`, background: color(speaker) }} /></div><p>{number(duration, ' s')} · {data.speaker_intervals.filter((item) => item.speaker === speaker).length} intervals · {data.turns.filter((item) => item.speaker === speaker).length} turns · {count} words · {number(percent, '%')} of summed speaking time · {number(totalWords ? count / totalWords * 100 : 0, '%')} of attributed words</p></article> })}</>}</>}
          {tab === 'Performance' && <table className="developer-panel__table"><tbody>{metrics.map(([label, value]) => <tr key={label}><th scope="row">{label}</th><td>{value}</td></tr>)}</tbody></table>}
        </>}
      </section>
    </div>
  </details>
}
