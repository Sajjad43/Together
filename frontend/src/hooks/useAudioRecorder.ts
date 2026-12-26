import { useCallback, useEffect, useRef, useState } from 'react'

export type RecorderState = 'idle' | 'recording' | 'paused' | 'error'
export type CompletedRecording = { blob: Blob; mimeType: string }
export type CompletedRoundRecording = { segments: CompletedRecording[] }

const preferredMimeTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
type StopMode = 'pause' | 'finish' | 'discard' | null

function selectMimeType() { return preferredMimeTypes.find((type) => MediaRecorder.isTypeSupported(type)) }

export function useAudioRecorder() {
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const segmentsRef = useRef<CompletedRecording[]>([])
  const stopModeRef = useRef<StopMode>(null)
  const resolverRef = useRef<((result: CompletedRoundRecording | null) => void) | null>(null)
  const stopPromiseRef = useRef<Promise<CompletedRoundRecording | null> | null>(null)
  const [state, setState] = useState<RecorderState>('idle')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const startRecording = useCallback((stream: MediaStream, options: { append?: boolean } = {}) => {
    if (recorderRef.current?.state === 'recording' || recorderRef.current?.state === 'paused') return false
    if (typeof MediaRecorder === 'undefined') { setState('error'); setErrorMessage('This browser does not support audio recording.'); return false }
    if (!options.append) segmentsRef.current = []
    chunksRef.current = []
    stopModeRef.current = null
    stopPromiseRef.current = null
    setErrorMessage(null)

    const preferredMimeType = selectMimeType()
    let recorder: MediaRecorder
    try { recorder = preferredMimeType ? new MediaRecorder(stream, { mimeType: preferredMimeType }) : new MediaRecorder(stream) }
    catch { setState('error'); setErrorMessage('Audio recording could not be started with this microphone stream.'); return false }

    recorder.ondataavailable = (event) => {
      if (recorderRef.current === recorder && stopModeRef.current !== 'discard' && event.data.size > 0) chunksRef.current.push(event.data)
    }
    recorder.onstop = () => {
      if (recorderRef.current !== recorder) return
      const mode = stopModeRef.current
      const mimeType = recorder.mimeType || preferredMimeType || 'audio/webm'
      const segment = mode !== 'discard' && chunksRef.current.length > 0 ? { blob: new Blob(chunksRef.current, { type: mimeType }), mimeType } : null
      if (segment) segmentsRef.current = [...segmentsRef.current, segment]
      recorderRef.current = null
      chunksRef.current = []
      stopModeRef.current = null
      setState(mode === 'pause' ? 'paused' : 'idle')
      const result = mode === 'finish' ? { segments: [...segmentsRef.current] } : null
      resolverRef.current?.(result)
      resolverRef.current = null
      stopPromiseRef.current = null
    }
    recorder.onerror = () => { setState('error'); setErrorMessage('Audio recording stopped unexpectedly. Please try the next question again.') }
    recorderRef.current = recorder
    try { recorder.start(); setState('recording'); return true }
    catch { recorderRef.current = null; setState('error'); setErrorMessage('Audio recording could not be started.'); return false }
  }, [])

  const stopCurrentSegment = useCallback((mode: Exclude<StopMode, null>) => {
    const recorder = recorderRef.current
    if (!recorder) return Promise.resolve<CompletedRoundRecording | null>(mode === 'finish' ? { segments: [...segmentsRef.current] } : null)
    if (stopPromiseRef.current) return stopPromiseRef.current
    stopModeRef.current = mode
    const stopPromise = new Promise<CompletedRoundRecording | null>((resolve) => { resolverRef.current = resolve })
    stopPromiseRef.current = stopPromise
    recorder.stop()
    return stopPromise
  }, [])

  const finishRecording = useCallback(() => stopCurrentSegment('finish'), [stopCurrentSegment])
  const pauseRecording = useCallback(() => stopCurrentSegment('pause'), [stopCurrentSegment])
  const resumeRecording = useCallback(() => state === 'paused', [state])

  const discardRecording = useCallback(() => {
    const recorder = recorderRef.current
    segmentsRef.current = []
    chunksRef.current = []
    stopModeRef.current = 'discard'
    recorderRef.current = null
    if (recorder && recorder.state !== 'inactive') recorder.stop()
    resolverRef.current?.(null)
    resolverRef.current = null
    stopPromiseRef.current = null
    setState('idle')
  }, [])

  useEffect(() => () => discardRecording(), [discardRecording])
  return { state, errorMessage, startRecording, finishRecording, pauseRecording, resumeRecording, discardRecording }
}
