import { useEffect, useRef, useState } from 'react'
import { AudioTestingPanel } from './components/AudioTestingPanel'
import { DiscardRecordingDialog } from './components/DiscardRecordingDialog'
import type { CompletedRecording } from './hooks/useAudioRecorder'
import { useAudioRecorder } from './hooks/useAudioRecorder'
import { useConversation } from './hooks/useConversation'
import { useMicrophone } from './hooks/useMicrophone'
import { conversationService } from './services/conversationService'
import { ConversationScreen } from './screens/ConversationScreen'
import { EndScreen } from './screens/EndScreen'
import { WelcomeScreen } from './screens/WelcomeScreen'

function App() {
  const conversation = useConversation()
  const microphone = useMicrophone()
  const recorder = useAudioRecorder()
  const { status, activateRecording, pauseDiscussion, reportError } = conversation
  const { state: microphoneState, startMicrophone, getMicrophoneStream } = microphone
  const { state: recorderState, startRecording, pauseRecording } = recorder
  const sessionActiveRef = useRef(false)
  const isFinalizingRef = useRef(false)
  const resumeAppendRef = useRef(false)
  const requestIdRef = useRef(0)
  const requestControllerRef = useRef<AbortController | null>(null)
  const sessionIdRef = useRef<string | null>(null)
  const [isFinalizing, setIsFinalizing] = useState(false)
  const [isDiscardDialogOpen, setIsDiscardDialogOpen] = useState(false)
  const [lastRecording, setLastRecording] = useState<CompletedRecording | null>(null)

  useEffect(() => {
    if (status === 'starting' && sessionActiveRef.current) void startMicrophone()
  }, [startMicrophone, status])

  useEffect(() => {
    const stream = getMicrophoneStream()
    const canStart = recorderState === 'idle' || recorderState === 'paused'
    if (status !== 'starting' || microphoneState !== 'active' || !stream || !canStart) return
    const append = resumeAppendRef.current
    resumeAppendRef.current = false
    if (!startRecording(stream, { append })) reportError()
  }, [getMicrophoneStream, microphoneState, recorderState, reportError, startRecording, status])

  useEffect(() => {
    if (status === 'starting' && recorderState === 'recording') activateRecording()
  }, [activateRecording, recorderState, status])

  useEffect(() => {
    const pauseForBackgrounding = () => {
      if (document.visibilityState === 'hidden' && status === 'recording') {
        void pauseRecording()
        pauseDiscussion()
      }
    }
    document.addEventListener('visibilitychange', pauseForBackgrounding)
    return () => document.removeEventListener('visibilitychange', pauseForBackgrounding)
  }, [pauseDiscussion, pauseRecording, status])

  useEffect(() => () => requestControllerRef.current?.abort(), [])

  const startConversation = async () => {
    sessionActiveRef.current = true
    requestIdRef.current += 1
    resumeAppendRef.current = false
    setLastRecording(null)
    const controller = new AbortController()
    requestControllerRef.current = controller
    try {
      const response = await conversationService.startSession({ signal: controller.signal, requestId: `session-start-${requestIdRef.current}` })
      if (!sessionActiveRef.current || controller.signal.aborted) return
      sessionIdRef.current = response.sessionId
      conversation.startConversation(response)
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) conversation.reportError()
    }
  }

  const requestFollowingPrompt = async (audioSegments: CompletedRecording[], isSkip: boolean) => {
    const sessionId = sessionIdRef.current
    const roundId = conversation.roundId
    if (!sessionId || !roundId) { conversation.reportError(); return }
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    const controller = new AbortController()
    requestControllerRef.current = controller
    try {
      const nextPrompt = isSkip
        ? await conversationService.skipQuestion(sessionId, roundId, { signal: controller.signal, requestId: `${roundId}:${requestId}` })
        : await conversationService.submitConversation(sessionId, roundId, audioSegments, { signal: controller.signal, requestId: `${roundId}:${requestId}` })
      if (sessionActiveRef.current && requestId === requestIdRef.current) conversation.completeProcessing(nextPrompt)
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return
      if (sessionActiveRef.current && requestId === requestIdRef.current) conversation.reportError()
    } finally {
      if (requestId === requestIdRef.current) {
        isFinalizingRef.current = false
        setIsFinalizing(false)
      }
    }
  }

  const finishPrompt = async () => {
    if (isFinalizingRef.current || conversation.status !== 'recording') return
    isFinalizingRef.current = true
    setIsFinalizing(true)
    conversation.beginProcessing()
    const completedRound = await recorder.finishRecording()
    microphone.stopMicrophone()
    if (!completedRound?.segments.length || !sessionActiveRef.current) {
      isFinalizingRef.current = false
      setIsFinalizing(false)
      if (sessionActiveRef.current) conversation.reportError()
      return
    }
    setLastRecording(completedRound.segments.at(-1) ?? null)
    await requestFollowingPrompt(completedRound.segments, false)
  }

  const pauseConversation = () => {
    if (conversation.status !== 'recording') return
    void recorder.pauseRecording()
    microphone.stopMicrophone()
    conversation.pauseDiscussion()
  }

  const resumeConversation = () => {
    if (conversation.status !== 'paused') return
    resumeAppendRef.current = true
    recorder.resumeRecording()
    conversation.resumeDiscussion()
  }

  const skipPrompt = () => {
    if (conversation.status !== 'recording' && conversation.status !== 'paused') return
    recorder.discardRecording()
    microphone.stopMicrophone()
    resumeAppendRef.current = false
    conversation.beginProcessing()
    void requestFollowingPrompt([], true)
  }

  const discardCurrentRecording = () => {
    recorder.discardRecording()
    microphone.stopMicrophone()
    resumeAppendRef.current = false
    setLastRecording(null)
    setIsDiscardDialogOpen(false)
    if (conversation.status === 'recording') conversation.pauseDiscussion()
  }

  const endSession = () => {
    sessionActiveRef.current = false
    requestIdRef.current += 1
    requestControllerRef.current?.abort()
    if (sessionIdRef.current) void conversationService.endSession(sessionIdRef.current, { requestId: `session-end-${requestIdRef.current}` }).catch(() => undefined)
    recorder.discardRecording()
    microphone.stopMicrophone()
    resumeAppendRef.current = false
    setLastRecording(null)
    setIsDiscardDialogOpen(false)
    sessionIdRef.current = null
    conversation.endSession()
    isFinalizingRef.current = false
    setIsFinalizing(false)
  }

  if (conversation.status === 'welcome') return <WelcomeScreen onStart={() => void startConversation()} />
  if (conversation.status === 'ended') return <EndScreen onReturnHome={conversation.returnHome} />

  return <>{isDiscardDialogOpen && <DiscardRecordingDialog onCancel={() => setIsDiscardDialogOpen(false)} onConfirm={discardCurrentRecording} />}<ConversationScreen status={conversation.status} topic={conversation.topic} context={conversation.context} prompt={conversation.prompt} elapsedSeconds={conversation.elapsedSeconds} finishPrompt={() => void finishPrompt()} skipPrompt={skipPrompt} discardRecording={() => setIsDiscardDialogOpen(true)} togglePause={conversation.status === 'paused' ? resumeConversation : pauseConversation} endSession={endSession} isMicrophoneActive={microphone.state === 'active'} isAudioRecording={recorder.state === 'recording'} isFinalizing={isFinalizing} microphoneError={microphone.errorMessage ?? recorder.errorMessage} />{import.meta.env.DEV && <AudioTestingPanel recording={lastRecording} />}</>
}

export default App
