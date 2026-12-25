import { useCallback, useEffect, useRef, useState } from 'react'
import { useAudioRecorder } from './useAudioRecorder'
import { useMicrophone } from './useMicrophone'
import { createMockVoiceEnrollmentService } from '../services/mockVoiceEnrollmentService'
import type { EnrollmentConfiguration, EnrollmentParticipant, EnrollmentStatus } from '../types/voiceEnrollment'

export type EnrollmentScreen = 'selection' | 'introduction' | 'overview' | 'individual' | 'complete'
const isHidden = () => document.visibilityState === 'hidden'

export function useVoiceEnrollment(config: EnrollmentConfiguration) {
  const service = useRef(createMockVoiceEnrollmentService()).current
  const microphone = useMicrophone()
  const recorder = useAudioRecorder()
  const [screen, setScreen] = useState<EnrollmentScreen>('selection')
  const [count, setCount] = useState(2)
  const [participants, setParticipants] = useState<EnrollmentParticipant[]>([])
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [phase, setPhase] = useState<'idle' | 'requesting' | 'recording' | 'processing' | 'success' | 'failed'>('idle')
  const [remaining, setRemaining] = useState(config.durationSeconds)
  const [error, setError] = useState<string | null>(null)
  const generation = useRef(0)
  const busy = useRef(false)
  const controller = useRef<AbortController | null>(null)
  const active = useRef(true)
  const phaseRef = useRef(phase)
  phaseRef.current = phase
  const update = useCallback((id: string, status: EnrollmentStatus) => setParticipants((people) => people.map((person) => person.id === id ? { ...person, status } : person)), [])

  const cancel = useCallback(() => {
    generation.current += 1
    controller.current?.abort()
    controller.current = null
    recorder.discardRecording()
    microphone.stopMicrophone()
    busy.current = false
  }, [microphone.stopMicrophone, recorder.discardRecording])

  useEffect(() => {
    active.current = true
    return () => { active.current = false; cancel(); service.clearEnrollmentProfiles() }
  }, [cancel, service])

  useEffect(() => {
    const handleHidden = () => {
      if (document.visibilityState === 'hidden' && (phaseRef.current === 'recording' || phaseRef.current === 'requesting')) {
        cancel()
        if (currentId) update(currentId, 'failed')
        setPhase('failed')
        setError('Recording stopped because the app was in the background. Please try again when you are ready.')
      }
    }
    document.addEventListener('visibilitychange', handleHidden)
    return () => document.removeEventListener('visibilitychange', handleHidden)
  }, [cancel, currentId, update])

  useEffect(() => {
    if (phase === 'recording' && (recorder.state === 'error' || recorder.state === 'idle')) {
      cancel()
      if (currentId) update(currentId, 'failed')
      setPhase('failed')
      setError('Recording stopped unexpectedly. Please try again.')
    }
  }, [phase, recorder.state, cancel, currentId, update])

  const finish = useCallback(async () => {
    if (!currentId || phaseRef.current !== 'recording') return
    phaseRef.current = 'processing'
    setPhase('processing')
    update(currentId, 'processing')
    const ticket = generation.current
    const stopped = recorder.finishRecording()
    microphone.stopMicrophone()
    let completed = await stopped
    if (!active.current || ticket !== generation.current) return
    let audio: Blob | null = completed?.segments[0]?.blob ?? null
    completed = null
    recorder.discardRecording()
    if (!audio?.size) { busy.current = false; update(currentId, 'failed'); setPhase('failed'); setError("We couldn't hear your voice clearly. Please try speaking a little closer to the tablet."); return }
    const abortController = new AbortController()
    controller.current = abortController
    try {
      const pending = service.enrollParticipant(currentId, audio, { signal: abortController.signal, outcome: config.mockOutcome })
      audio = null
      const result = await pending
      if (!active.current || ticket !== generation.current || abortController.signal.aborted) return
      update(currentId, result.success ? 'enrolled' : 'failed')
      setPhase(result.success ? 'success' : 'failed')
      setError(result.success ? null : "We couldn't hear your voice clearly. Please try speaking a little closer to the tablet. (Simulated result.)")
    } catch {
      if (active.current && ticket === generation.current && !abortController.signal.aborted) { update(currentId, 'failed'); setPhase('failed'); setError('The practice could not be completed. Please try again.') }
    } finally { audio = null; if (ticket === generation.current) { busy.current = false; controller.current = null } }
  }, [config.mockOutcome, currentId, microphone.stopMicrophone, recorder.discardRecording, recorder.finishRecording, service, update])

  useEffect(() => {
    if (phase !== 'recording') return
    const end = Date.now() + config.durationSeconds * 1000
    const tick = () => { const seconds = Math.max(0, Math.ceil((end - Date.now()) / 1000)); setRemaining(seconds); if (seconds === 0) void finish() }
    const interval = window.setInterval(tick, 200)
    return () => window.clearInterval(interval)
  }, [phase, config.durationSeconds, finish])

  const start = async () => {
    if (!currentId || busy.current || isHidden()) return
    busy.current = true
    const ticket = ++generation.current
    setError(null); setRemaining(config.durationSeconds); phaseRef.current = 'requesting'; setPhase('requesting'); update(currentId, 'recording')
    const allowed = await microphone.startMicrophone()
    if (!active.current || ticket !== generation.current) return
    if (isHidden()) { cancel(); update(currentId, 'failed'); setPhase('failed'); setError('Recording stopped because the app was in the background. Please try again when you are ready.'); return }
    const stream = microphone.getMicrophoneStream()
    if (!allowed || !stream) { busy.current = false; update(currentId, 'failed'); setPhase('failed'); setError('Microphone access was not available. Check your browser permissions and try again.'); return }
    if (!recorder.startRecording(stream)) { microphone.stopMicrophone(); busy.current = false; update(currentId, 'failed'); setPhase('failed'); setError('Recording could not be started. Please try again.'); return }
    phaseRef.current = 'recording'; setPhase('recording')
  }

  const selectCount = (newCount: number) => { setCount(newCount); setParticipants(service.createParticipants(newCount)); setScreen('introduction') }
  const openPerson = (id: string) => { cancel(); setCurrentId(id); setError(null); setPhase('idle'); setRemaining(config.durationSeconds); setScreen('individual') }
  const backToOverview = () => { cancel(); if (currentId && (phaseRef.current === 'recording' || phaseRef.current === 'requesting' || phaseRef.current === 'processing')) update(currentId, 'not_enrolled'); setPhase('idle'); setScreen('overview') }
  const decline = (id: string) => { cancel(); service.declineEnrollment(id); update(id, 'declined'); setPhase('idle'); setScreen('overview') }
  const declineAll = () => { cancel(); participants.forEach((person) => service.declineEnrollment(person.id)); setParticipants((people) => people.map((person) => ({ ...person, status: 'declined' }))); setScreen('complete') }
  const discard = () => { cancel(); if (currentId) update(currentId, 'not_enrolled'); setError(null); setRemaining(config.durationSeconds); setPhase('idle') }
  const remove = (id: string) => { service.removeEnrollment(id); update(id, 'not_enrolled') }
  const reset = () => { cancel(); service.clearEnrollmentProfiles(); setParticipants([]); setScreen('selection') }
  return { screen, setScreen, count, setCount, participants, current: participants.find((person) => person.id === currentId), phase, remaining, error, selectCount, openPerson, backToOverview, decline, declineAll, discard, remove, reset, start, finish, cancel }
}
