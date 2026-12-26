import { useCallback, useEffect, useState } from 'react'
import type { ConversationResponse } from '../types/conversation'

export type ConversationStatus = 'welcome' | 'starting' | 'recording' | 'processing' | 'paused' | 'error' | 'ended'

export function useConversation() {
  const [status, setStatus] = useState<ConversationStatus>('welcome')
  const [elapsedSeconds, setElapsedSeconds] = useState(0)
  const [promptData, setPromptData] = useState<ConversationResponse | null>(null)

  useEffect(() => {
    if (status !== 'recording') return
    const timer = window.setInterval(() => setElapsedSeconds((seconds) => seconds + 1), 1_000)
    return () => window.clearInterval(timer)
  }, [status])

  const startConversation = useCallback((response: ConversationResponse) => { const { voiceAccessToken: _token, ...prompt } = response; setPromptData(prompt); setElapsedSeconds(0); setStatus('starting') }, [])
  const activateRecording = useCallback(() => { setStatus((current) => current === 'starting' ? 'recording' : current) }, [])
  const beginProcessing = useCallback(() => { setStatus((current) => current === 'recording' || current === 'paused' || current === 'error' ? 'processing' : current) }, [])
  const completeProcessing = useCallback((response: ConversationResponse | null) => {
    if (response === null) { setStatus('ended'); return }
    const { voiceAccessToken: _token, ...prompt } = response
    setPromptData(prompt)
    setElapsedSeconds(0)
    setStatus('starting')
  }, [])
  const pauseDiscussion = useCallback(() => { setStatus((current) => current === 'recording' ? 'paused' : current) }, [])
  const resumeDiscussion = useCallback(() => { setStatus((current) => current === 'paused' ? 'starting' : current) }, [])
  const skipPrompt = useCallback(() => {
    if (status !== 'recording' && status !== 'paused') return
    setElapsedSeconds(0)
  }, [status])
  const endSession = useCallback(() => { setPromptData(null); setStatus('ended') }, [])
  const reportError = useCallback(() => setStatus('error'), [])
  const recordAgain = useCallback(() => { setElapsedSeconds(0); setStatus((current) => current === 'error' || current === 'paused' ? 'starting' : current) }, [])
  const returnHome = useCallback(() => { setPromptData(null); setElapsedSeconds(0); setStatus('welcome') }, [])

  return { status, prompt: promptData?.prompt ?? '', topic: promptData?.topic ?? '', context: promptData?.context ?? '', roundId: promptData?.roundId ?? '', elapsedSeconds, startConversation, activateRecording, beginProcessing, completeProcessing, pauseDiscussion, resumeDiscussion, skipPrompt, endSession, reportError, recordAgain, returnHome }
}
