import { useCallback, useEffect, useRef, useState } from 'react'

export type MicrophoneState = 'idle' | 'requesting' | 'active' | 'error'

function getMicrophoneError(error: unknown) {
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError' || error.name === 'SecurityError') return 'Microphone permission was not allowed. You can enable it in your browser settings and try again.'
    if (error.name === 'NotFoundError') return 'No microphone was found. Connect a microphone and try again.'
    if (error.name === 'NotReadableError' || error.name === 'AbortError') return 'The microphone is unavailable because another application may be using it.'
  }
  return 'We could not access the microphone. Please check your browser and device settings.'
}

export function useMicrophone() {
  const streamRef = useRef<MediaStream | null>(null)
  const requestIdRef = useRef(0)
  const [state, setState] = useState<MicrophoneState>('idle')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const stopMicrophone = useCallback(() => {
    requestIdRef.current += 1
    streamRef.current?.getTracks().forEach((track) => track.stop())
    streamRef.current = null
    setState('idle')
  }, [])

  const startMicrophone = useCallback(async () => {
    stopMicrophone()
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setErrorMessage(null)

    if (!window.isSecureContext) {
      setState('error')
      setErrorMessage('Microphone access requires a secure connection. Use HTTPS or localhost.')
      return false
    }

    if (!navigator.mediaDevices?.getUserMedia) {
      setState('error')
      setErrorMessage('This browser does not support microphone access.')
      return false
    }

    setState('requesting')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false })
      if (requestId !== requestIdRef.current) {
        stream.getTracks().forEach((track) => track.stop())
        return false
      }
      streamRef.current = stream
      setState('active')
      return true
    } catch (error) {
      if (requestId !== requestIdRef.current) return false
      setState('error')
      setErrorMessage(getMicrophoneError(error))
      return false
    }
  }, [stopMicrophone])

  const getMicrophoneStream = useCallback(() => streamRef.current, [])

  useEffect(() => {
    const stopWhenHidden = () => {
      if (document.visibilityState === 'hidden') stopMicrophone()
    }
    document.addEventListener('visibilitychange', stopWhenHidden)
    return () => {
      document.removeEventListener('visibilitychange', stopWhenHidden)
      requestIdRef.current += 1
      streamRef.current?.getTracks().forEach((track) => track.stop())
      streamRef.current = null
    }
  }, [stopMicrophone])

  return { state, errorMessage, startMicrophone, stopMicrophone, getMicrophoneStream }
}
