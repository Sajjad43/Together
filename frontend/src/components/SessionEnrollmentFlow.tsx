import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Check, LoaderCircle, Mic, UserRound } from 'lucide-react'
import { useAudioRecorder } from '../hooks/useAudioRecorder'
import { useMicrophone } from '../hooks/useMicrophone'
import { createApiVoiceEnrollmentService, VoiceEnrollmentError } from '../services/apiVoiceEnrollmentService'
import type { ServerParticipant } from '../services/apiVoiceEnrollmentService'

type Person = ServerParticipant & { draft: string }
type Phase = 'idle' | 'requesting' | 'recording' | 'processing' | 'success' | 'failed'
type Props = { sessionId: string; token: string; duration: number; maxParticipants: number; onBack: () => void; onStart: () => void }

function message(error: unknown) {
  if (error instanceof VoiceEnrollmentError) {
    if (error.code === 'expired') return 'This session has ended. Please return home and start again.'
    if (error.code === 'invalid_audio') return 'We could not use that recording. Please speak a little longer and try again.'
    if (error.code === 'timeout') return 'Voice registration is taking too long. Please check the status and try again.'
    if (error.code === 'unavailable') return 'Voice registration is unavailable right now. Please try again.'
  }
  return 'We could not complete that step. Please try again.'
}

function statusLabel(status: ServerParticipant['status']) {
  return ({ NOT_ENROLLED: 'Waiting', ENROLLING: 'Processing', ENROLLED: 'Ready', DECLINED: 'Skipped', FAILED: 'Failed', REVOKED: 'Waiting' })[status]
}

export function SessionEnrollmentFlow({ sessionId, token, duration, maxParticipants, onBack, onStart }: Props) {
  const service = useMemo(() => createApiVoiceEnrollmentService(sessionId, token), [sessionId, token])
  const microphone = useMicrophone()
  const recorder = useAudioRecorder()
  const [screen, setScreen] = useState<'setup' | 'overview' | 'individual' | 'ready'>('setup')
  const [people, setPeople] = useState<Person[]>([])
  const peopleRef = useRef(people); peopleRef.current = people
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const phaseRef = useRef(phase); phaseRef.current = phase
  const [elapsed, setElapsed] = useState(0)
  const startedAt = useRef(0)
  const generation = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const active = useRef(true)
  const current = people.find((person) => person.participant_id === currentId)
  const update = useCallback((participant: ServerParticipant) => setPeople((items) => items.map((person) => person.participant_id === participant.participant_id ? { ...participant, draft: participant.display_name ?? person.draft } : person)), [])

  const cancelAudio = useCallback(() => {
    generation.current += 1
    controller.current?.abort(); controller.current = null
    recorder.discardRecording(); microphone.stopMicrophone()
  }, [microphone.stopMicrophone, recorder.discardRecording])

  useEffect(() => {
    active.current = true
    return () => { active.current = false; cancelAudio() }
  }, [cancelAudio])

  useEffect(() => {
    const hidden = () => {
      if (document.visibilityState === 'hidden' && ['requesting', 'recording'].includes(phaseRef.current)) {
        cancelAudio(); setPhase('failed'); setError('Recording stopped when the app went into the background. Please try again.')
      }
    }
    document.addEventListener('visibilitychange', hidden)
    return () => document.removeEventListener('visibilitychange', hidden)
  }, [cancelAudio])

  useEffect(() => {
    if (phase === 'recording' && (recorder.state === 'idle' || recorder.state === 'error')) {
      cancelAudio(); setPhase('failed'); setError('Recording stopped unexpectedly. Please try again.')
    }
  }, [phase, recorder.state, cancelAudio])

  const run = async (action: () => Promise<void>) => {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true); setError(null)
    try { await action() } catch (caught) { if (active.current) setError(message(caught)) }
    finally { busyRef.current = false; if (active.current) setBusy(false) }
  }
  const add = () => void run(async () => {
    const clean = name.trim()
    if (!clean || peopleRef.current.length >= maxParticipants) return
    const created = await service.create(clean)
    if (active.current) { setPeople((items) => [...items, { ...created, draft: created.display_name ?? clean }]); setName('') }
  })
  const rename = (person: Person) => void run(async () => {
    const clean = person.draft.trim()
    if (!clean) { setError('Please enter a name.'); return }
    update(await service.rename(person.participant_id, clean))
  })
  const remove = (id: string) => void run(async () => { await service.remove(id); if (active.current) setPeople((items) => items.filter((person) => person.participant_id !== id)) })
  const skip = (id: string) => void run(async () => { update(await service.decline(id)); if (active.current) { setScreen('overview'); setPhase('idle') } })
  const refreshStatus = useCallback(async () => {
    const statuses = await service.status()
    const byId = new Map(statuses.map((item) => [item.participant_id, item]))
    if (peopleRef.current.some((person) => !byId.has(person.participant_id))) throw new VoiceEnrollmentError('expired')
    if (active.current) setPeople((items) => items.map((person) => ({ ...byId.get(person.participant_id)!, draft: person.draft })))
    return statuses
  }, [service])

  const finish = useCallback(async () => {
    if (phaseRef.current !== 'recording' || !currentId) return
    phaseRef.current = 'processing'; setPhase('processing'); setError(null)
    const ticket = generation.current
    const stopped = recorder.finishRecording(); microphone.stopMicrophone()
    let completed = await stopped
    if (!active.current || ticket !== generation.current) return
    let audio: Blob | null = completed?.segments[0]?.blob ?? null
    completed = null; recorder.discardRecording()
    if (!audio?.size) { setPhase('failed'); setError('The recording was empty. Please try again.'); return }
    const person = peopleRef.current.find((item) => item.participant_id === currentId)
    if (!person) { audio = null; setPhase('failed'); setError('This participant is no longer available.'); return }
    const abortController = new AbortController(); controller.current = abortController
    try {
      const pending = service.enroll(person.participant_id, person.display_name ?? person.draft, audio, abortController.signal)
      audio = null
      const result = await pending
      if (!active.current || ticket !== generation.current || abortController.signal.aborted) return
      if (result.participant_id !== currentId || result.status !== 'ENROLLED') throw new VoiceEnrollmentError('failed')
      update(result); setPhase('success')
    } catch (caught) {
      if (!active.current || ticket !== generation.current || abortController.signal.aborted) return
      try { await refreshStatus() } catch { /* Show the original safe error. */ }
      if (active.current && ticket === generation.current) { setPhase('failed'); setError(message(caught)) }
    } finally { audio = null; if (ticket === generation.current) controller.current = null }
  }, [currentId, microphone.stopMicrophone, recorder.discardRecording, recorder.finishRecording, refreshStatus, service, update])

  useEffect(() => {
    if (phase !== 'recording') return
    const tick = () => { const seconds = Math.min(duration, Math.floor((Date.now() - startedAt.current) / 1000)); setElapsed(seconds); if (seconds >= duration) void finish() }
    const timer = window.setInterval(tick, 200)
    return () => window.clearInterval(timer)
  }, [duration, finish, phase])

  const start = async () => {
    if (!currentId || phaseRef.current === 'requesting' || phaseRef.current === 'recording' || phaseRef.current === 'processing' || document.visibilityState === 'hidden') return
    const ticket = ++generation.current; phaseRef.current = 'requesting'; setPhase('requesting'); setError(null); setElapsed(0)
    const allowed = await microphone.startMicrophone()
    if (!active.current || ticket !== generation.current) return
    // Visibility can change while the browser permission dialog is open.
    if (document.visibilityState !== 'visible') { cancelAudio(); setPhase('failed'); setError('Recording stopped while the app was in the background.'); return }
    const stream = microphone.getMicrophoneStream()
    if (!allowed || !stream || !recorder.startRecording(stream)) { microphone.stopMicrophone(); setPhase('failed'); setError('The microphone could not be started. Check your device and browser permission, then try again.'); return }
    startedAt.current = Date.now(); phaseRef.current = 'recording'; setPhase('recording')
  }
  const leaveIndividual = () => { cancelAudio(); setPhase('idle'); setError(null); setScreen('overview') }
  const choosePerson = (id: string) => { cancelAudio(); setCurrentId(id); setElapsed(0); setError(null); setPhase('idle'); setScreen('individual') }
  const goReady = () => void run(async () => {
    const statuses = await refreshStatus()
    if (peopleRef.current.some((person) => !['ENROLLED', 'DECLINED'].includes(statuses.find((p) => p.participant_id === person.participant_id)?.status ?? ''))) {
      setError('Please record or skip each voice before continuing.'); return
    }
    setScreen('ready')
  })
  const activeRecording = phase === 'recording'
  const pending = phase === 'requesting' || activeRecording || phase === 'processing'
  const ready = people.filter((person) => person.status === 'ENROLLED').length

  return <main className="enrollment-screen"><span className="brand"><span className="brand__mark" aria-hidden="true">t</span><span>Together</span></span>
    {screen === 'overview' && <div className="enrollment-actions"><button className="button button--quiet" disabled={busy} onClick={() => void run(async () => { await refreshStatus() })}>Refresh voice status</button></div>}
    {screen === 'setup' && <section className="enrollment-page" aria-labelledby="setup-title"><p className="eyebrow">Getting ready together</p><h1 id="setup-title">Who is joining today?</h1><p className="enrollment-description">Add everyone participating in today's conversation.</p><div className="enrollment-note"><label htmlFor="new-member">Preferred name</label><div className="enrollment-actions"><input id="new-member" value={name} maxLength={80} onChange={(event) => setName(event.target.value)} /><button className="button button--quiet" disabled={busy || !name.trim() || people.length >= maxParticipants} onClick={add}>Add family member</button></div></div><div className="session-people">{people.map((person) => <div key={person.participant_id}><label htmlFor={`name-${person.participant_id}`}>Name</label><input id={`name-${person.participant_id}`} aria-label={`Name for ${person.display_name ?? 'participant'}`} maxLength={80} value={person.draft} onChange={(event) => setPeople((items) => items.map((item) => item.participant_id === person.participant_id ? { ...item, draft: event.target.value } : item))} /><button className="button button--quiet" disabled={busy || !person.draft.trim() || person.draft.trim() === person.display_name} onClick={() => rename(person)}>Save name</button><button className="button button--quiet" disabled={busy} onClick={() => remove(person.participant_id)}>Remove<span className="sr-only"> {person.display_name}</span></button></div>)}</div>{error && <p className="enrollment-error" role="alert">{error}</p>}<div className="enrollment-actions"><button className="button button--quiet" disabled={busy} onClick={onBack}>Back</button><button className="button button--start" disabled={busy || people.length === 0 || people.some((p) => !p.draft.trim() || p.draft.trim() !== p.display_name)} onClick={() => { setError(null); setScreen('overview') }}>Continue to voice enrollment <ArrowRight size={20} aria-hidden="true" /></button></div></section>}
    {screen === 'overview' && <section className="enrollment-page enrollment-page--wide" aria-labelledby="voice-title"><p className="eyebrow">Optional voice enrollment</p><h1 id="voice-title">Let's get to know your voices</h1><p className="enrollment-description">Take turns recording a short voice sample. Speaker recognition is experimental and may not identify everyone.</p><p className="enrollment-hint">Skipping voice enrollment does not stop the group conversation from being recorded. A skipped voice may appear unidentified.</p><div className="enrollment-grid">{people.map((person) => <article className="enrollment-person" key={person.participant_id}><span className="enrollment-avatar"><UserRound aria-hidden="true" /></span><h2>{person.display_name}</h2><p>{statusLabel(person.status)}</p><button className="button button--quiet" disabled={busy} onClick={() => choosePerson(person.participant_id)}>{person.status === 'ENROLLED' ? 'Re-record' : 'Record'}<span className="sr-only"> for {person.display_name}</span></button>{person.status !== 'DECLINED' && <button className="button button--quiet" disabled={busy} onClick={() => skip(person.participant_id)}>Skip<span className="sr-only"> {person.display_name}</span></button>}</article>)}</div><p className="enrollment-description">{ready} of {people.length} voices registered</p>{error && <p className="enrollment-error" role="alert">{error}</p>}<div className="enrollment-actions"><button className="button button--quiet" disabled={busy} onClick={() => { setError(null); setScreen('setup') }}>Edit participants</button><button className="button button--start" disabled={busy || people.some((p) => !['ENROLLED', 'DECLINED'].includes(p.status))} onClick={goReady}>Continue</button></div></section>}
    {screen === 'individual' && current && <section className="enrollment-page enrollment-individual" aria-labelledby="turn-title"><span className="enrollment-avatar"><UserRound aria-hidden="true" /></span><h1 id="turn-title">{current.display_name}, it's your turn!</h1><p className="enrollment-description">Please read the following sentences aloud at your normal speaking volume, or speak naturally instead.</p><p className="enrollment-passage">On a sunny afternoon, I like to spend time outside. Sometimes I go for a walk, listen to music, or spend time with my family. Every day is a little different, and there is always something new to learn.</p><div className={`enrollment-mic ${activeRecording ? 'enrollment-mic--active' : ''}`} style={{ background: `conic-gradient(#27775f ${Math.min(100, elapsed / duration * 100)}%, #e1ded4 0)` }} role={activeRecording ? 'progressbar' : undefined} aria-label={activeRecording ? 'Recording progress' : undefined} aria-valuemin={activeRecording ? 0 : undefined} aria-valuemax={activeRecording ? duration : undefined} aria-valuenow={activeRecording ? elapsed : undefined}><span>{phase === 'success' ? <Check size={36} /> : <Mic size={36} />}</span></div><p className="enrollment-state" role="status">{activeRecording ? `Recording your voice · ${elapsed} seconds` : phase === 'processing' ? <><LoaderCircle className="button__spinner" size={18} aria-hidden="true" /> Registering your voice...</> : phase === 'requesting' ? 'Waiting for microphone permission…' : phase === 'success' ? 'Voice registration complete.' : 'Speak for at least one second; around 15 seconds is suggested.'}</p>{error && <p className="enrollment-error" role="alert">{error}</p>}<div className="enrollment-actions">{phase !== 'processing' && <button className="button button--quiet" onClick={leaveIndividual}>Cancel</button>}{activeRecording ? <button className="button button--start" disabled={elapsed < 1} onClick={() => void finish()}>Stop recording</button> : phase === 'success' ? <button className="button button--start" onClick={leaveIndividual}>Continue</button> : !pending && <button className="button button--start" onClick={() => void start()}>{phase === 'failed' ? 'Try again' : 'Start recording'}</button>}{!pending && phase !== 'success' && <button className="button button--quiet" disabled={busy} onClick={() => skip(current.participant_id)}>Skip voice enrollment</button>}</div></section>}
    {screen === 'ready' && <section className="enrollment-page" aria-labelledby="ready-title"><p className="eyebrow">Together</p><h1 id="ready-title">Ready to begin?</h1><p className="enrollment-description">The microphone will record the group discussion when the conversation begins.</p><div className="enrollment-complete-list">{people.map((person) => <div key={person.participant_id}><span className="enrollment-avatar"><UserRound aria-hidden="true" /></span><strong>{person.display_name}</strong><span>{statusLabel(person.status)}</span></div>)}</div><p className="enrollment-hint">Voice profiles are temporary and intended for this session. Recognition is experimental; skipping enrollment does not exclude anyone's speech from the group recording.</p><div className="enrollment-actions"><button className="button button--quiet" onClick={() => setScreen('setup')}>Edit participants</button><button className="button button--quiet" onClick={() => setScreen('overview')}>Record again</button><button className="button button--start" onClick={onStart}>Start family conversation</button></div></section>}
  </main>
}
