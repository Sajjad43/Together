import { useEffect, useRef, useState } from 'react'
import { createApiVoiceEnrollmentService } from '../services/apiVoiceEnrollmentService'
import type { ServerParticipant } from '../services/apiVoiceEnrollmentService'
import { createRequestId } from '../services/requestId'

type Session = { sessionId: string; token: string; roundId: string; prompt: string }
type Result = {
  round_id: string; audio_duration_seconds: number; processing_seconds: number; detected_speakers: number
  diarization_status: string; matching_status: string; aggregate_transcript: string; llm_ready_transcript: string
  matching: { speaker_label: string; participant_alias: string | null; status: string; similarity: number | null; margin: number | null; clean_seconds: number | null }[]
  utterances: { start: number | null; end: number | null; participant_alias: string | null; attribution: string; overlap: boolean; text: string }[]
}
const api = import.meta.env.VITE_API_BASE_URL ?? ''
const number = (n: number | null | undefined) => n == null ? 'unavailable' : n.toFixed(2)
class PublicTestError extends Error {}

export default function PublicAudioTesting() {
  const [key, setKey] = useState('')
  const [session, setSession] = useState<Session | null>(null)
  const [people, setPeople] = useState<ServerParticipant[]>([])
  const [name, setName] = useState('')
  const [samples, setSamples] = useState<Record<string, File | undefined>>({})
  const [audio, setAudio] = useState<File | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const generation = useRef(0)
  const busyRef = useRef(false)
  const controller = useRef<AbortController | null>(null)
  const sessionRef = useRef<Session | null>(null); sessionRef.current = session
  const actionRef = useRef<{ round: string; id: string; name: string; size: number; modified: number } | null>(null)

  useEffect(() => { if (!busy) return; const start = Date.now(); const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 250); return () => window.clearInterval(timer) }, [busy])
  useEffect(() => () => { generation.current++; controller.current?.abort() }, [])
  const run = async (work: (ticket: number, signal: AbortSignal) => Promise<void>) => {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true); setElapsed(0); setError(null)
    const ticket = generation.current; const abort = new AbortController(); controller.current = abort
    try { await work(ticket, abort.signal) } catch (caught) { if (ticket === generation.current) setError(caught instanceof PublicTestError ? caught.message : 'The test could not be completed. Check the selected public WAV and local services, then retry.') }
    finally { if (ticket === generation.current) { busyRef.current = false; setBusy(false); controller.current = null } }
  }
  const begin = () => void run(async (ticket, signal) => {
    const response = await fetch(`${api}/api/session/start`, { method: 'POST', headers: { 'X-Public-Audio-Key': key }, signal, cache: 'no-store' })
    if (!response.ok) throw Error('Session unavailable')
    const data = await response.json() as { session_id: string; round_id: string; prompt: string }
    const token = response.headers.get('X-Voice-Session-Token')
    if (!token || !data.session_id || !data.round_id) throw Error('Invalid response')
    if (ticket === generation.current) { setSession({ sessionId: data.session_id, token, roundId: data.round_id, prompt: data.prompt }); setKey('') }
  })
  const add = () => session && void run(async (ticket) => {
    const person = await createApiVoiceEnrollmentService(session.sessionId, session.token).create(name.trim())
    if (ticket === generation.current) { setPeople((old) => [...old, person]); setName('') }
  })
  const update = (person: ServerParticipant) => setPeople((old) => old.map((p) => p.participant_id === person.participant_id ? person : p))
  const enroll = (person: ServerParticipant) => session && void run(async (ticket, signal) => {
    const sample = samples[person.participant_id]; if (!sample) return
    setSamples((old) => ({ ...old, [person.participant_id]: undefined }))
    const answer = await createApiVoiceEnrollmentService(session.sessionId, session.token).enroll(person.participant_id, person.display_name ?? '', sample, signal)
    if (answer.status !== 'ENROLLED' || answer.participant_id !== person.participant_id) throw Error('Enrollment not confirmed')
    if (ticket === generation.current) update(answer)
  })
  const decline = (person: ServerParticipant) => session && void run(async (ticket) => {
    const answer = await createApiVoiceEnrollmentService(session.sessionId, session.token).decline(person.participant_id)
    if (ticket === generation.current) update(answer)
  })
  const remove = (person: ServerParticipant) => session && void run(async (ticket) => {
    await createApiVoiceEnrollmentService(session.sessionId, session.token).remove(person.participant_id)
    if (ticket === generation.current) { setPeople((old) => old.filter((p) => p.participant_id !== person.participant_id)); setSamples((old) => { const next = { ...old }; delete next[person.participant_id]; return next }) }
  })
  const refresh = () => session && void run(async (ticket) => {
    const statuses = await createApiVoiceEnrollmentService(session.sessionId, session.token).status()
    if (ticket === generation.current) setPeople(statuses)
  })
  const process = () => session && audio && void run(async (ticket, signal) => {
    const prior = actionRef.current
    const action = prior && prior.round === session.roundId && prior.name === audio.name && prior.size === audio.size && prior.modified === audio.lastModified ? prior : { round: session.roundId, id: createRequestId(), name: audio.name, size: audio.size, modified: audio.lastModified }
    actionRef.current = action
    const form = new FormData(); form.append('session_id', session.sessionId); form.append('round_id', session.roundId); form.append('request_id', action.id); form.append('audio_segments', audio, audio.name)
    setAudio(null); setResult(null)
    const timeout = window.setTimeout(() => controller.current?.abort(), 600_000)
    let response: Response
    try { response = await fetch(`${api}/api/conversation/reflect`, { method: 'POST', headers: { 'X-Voice-Session-Token': session.token }, body: form, signal, cache: 'no-store' }) }
    finally { window.clearTimeout(timeout) }
    if (!response.ok) {
      if (response.headers.get('X-Public-Test-Failure') === 'insufficient_memory') throw new PublicTestError('Not enough memory for diarization. Close other applications and retry this round.')
      throw Error('Processing failed')
    }
    const data = await response.json() as { session_id: string; round_id: string; prompt: string; public_test_debug?: Result }
    const currentRound = /^R(\d+)$/.exec(session.roundId); const nextRound = /^R(\d+)$/.exec(data.round_id)
    if (data.session_id !== session.sessionId || !currentRound || !nextRound || Number(nextRound[1]) !== Number(currentRound[1]) + 1) throw Error('Invalid response')
    if (ticket === generation.current) {
      actionRef.current = null
      setSession({ ...session, roundId: data.round_id, prompt: data.prompt })
      if (data.public_test_debug?.round_id === session.roundId) setResult(data.public_test_debug)
      else setError('The round advanced, but authorized diagnostics were unavailable. Check the backend diagnostics flag.')
    }
  })
  const end = () => {
    const current = sessionRef.current
    generation.current++; controller.current?.abort(); controller.current = null; busyRef.current = false
    actionRef.current = null
    setSession(null); setPeople([]); setSamples({}); setAudio(null); setResult(null); setName(''); setKey(''); setBusy(false); setError(null)
    if (current) void fetch(`${api}/api/session/end`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Voice-Session-Token': current.token }, body: JSON.stringify({ session_id: current.sessionId }), cache: 'no-store' }).catch(() => undefined)
  }
  return <main className="enrollment-screen"><section className="enrollment-page enrollment-page--wide"><h1>Development Testing — Public Test Audio Only</h1><p className="enrollment-description">Local experiments only. Files are checked against the public benchmark; the microphone is not used.</p>
    {!session ? <div className="enrollment-note"><label htmlFor="test-key">Local testing key</label><input id="test-key" type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" /><button className="button button--start" disabled={busy || !key} onClick={begin}>Create test session</button></div> : <>
      <p>Current round: {session.roundId} · {session.prompt}</p><div className="enrollment-actions"><label htmlFor="test-name">Participant name</label><input id="test-name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /><button className="button button--quiet" disabled={busy || !name.trim()} onClick={add}>Register participant</button><button className="button button--quiet" disabled={busy} onClick={refresh}>Refresh enrollment status</button><button className="button button--quiet" onClick={end}>End and reset session</button></div>
      <div className="enrollment-grid">{people.map((person) => <article className="enrollment-person" key={person.participant_id}><h2>{person.display_name}</h2><p>Status: {person.status}</p><label>Enrollment WAV for {person.display_name}<input type="file" accept=".wav,audio/wav" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; setSamples((old) => ({ ...old, [person.participant_id]: file })); e.target.value = '' }} /></label><button className="button button--quiet" disabled={busy || !samples[person.participant_id]} onClick={() => enroll(person)}>{person.status === 'ENROLLED' ? 'Re-enroll' : 'Upload enrollment'}</button><button className="button button--quiet" disabled={busy} onClick={() => decline(person)}>Skip</button><button className="button button--quiet" disabled={busy} onClick={() => remove(person)}>Remove</button></article>)}</div>
      <div className="enrollment-note"><label htmlFor="conversation-file">Conversation WAV</label><input id="conversation-file" type="file" accept=".wav,audio/wav" disabled={busy} onChange={(e) => { setAudio(e.target.files?.[0] ?? null); e.target.value = '' }} /><span>{audio?.name ?? 'No file selected'}</span><button className="button button--start" disabled={busy || !audio} onClick={process}>Process test conversation</button></div>
    </>}
    {busy && <p role="status">Processing test request… {elapsed} seconds</p>}{error && <p role="alert" className="enrollment-error">{error}</p>}
    {result && <section className="enrollment-note" aria-label="Test results"><h2>Completed round {result.round_id}</h2><p>Audio {number(result.audio_duration_seconds)} s · Processing {number(result.processing_seconds)} s · Detected speakers {result.detected_speakers}</p><p>Diarization: {result.diarization_status} · Matching: {result.matching_status}</p><h3>Matching decisions</h3><ul>{result.matching.map((m) => <li key={m.speaker_label}>{m.speaker_label}: {m.participant_alias ?? 'UNKNOWN'} · {m.status} · similarity {number(m.similarity)} · margin {number(m.margin)} · clean speech {number(m.clean_seconds)} s</li>)}</ul><details><summary>Aggregate Whisper transcript</summary><p>{result.aggregate_transcript}</p></details><details><summary>Participant-annotated transcript</summary>{result.utterances.map((u, i) => <p key={i}>[{number(u.start)}–{number(u.end)}] {u.participant_alias ?? 'UNKNOWN'} · {u.attribution}{u.overlap ? ' · overlap' : ''}: {u.text}</p>)}</details><details><summary>Pseudonymous LLM-ready transcript</summary><pre style={{ whiteSpace: 'pre-wrap' }}>{result.llm_ready_transcript}</pre></details></section>}
  </section></main>
}
