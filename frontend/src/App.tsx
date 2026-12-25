import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { AudioTestingPanel } from './components/AudioTestingPanel'
import { DiscardRecordingDialog } from './components/DiscardRecordingDialog'
import type { CompletedRecording } from './hooks/useAudioRecorder'
import type { DevelopmentDebug } from './types/conversation'
import { useAudioRecorder } from './hooks/useAudioRecorder'
import { useConversation } from './hooks/useConversation'
import { useMicrophone } from './hooks/useMicrophone'
import { conversationService } from './services/conversationService'
import { ConversationServiceError } from './services/apiConversationService'
import { ConversationScreen } from './screens/ConversationScreen'
import { EndScreen } from './screens/EndScreen'
import { WelcomeScreen } from './screens/WelcomeScreen'
import { VoiceEnrollmentFlow } from './components/VoiceEnrollmentFlow'
import { SessionEnrollmentFlow } from './components/SessionEnrollmentFlow'
import type { ConversationResponse } from './types/conversation'

const DeveloperPanel = import.meta.env.DEV
  ? lazy(() => import('./components/DeveloperPanel'))
  : null
const showDeveloperPanel = import.meta.env.DEV && (import.meta.env.VITE_SHOW_TRANSCRIPTION_DEBUG ?? import.meta.env.VITE_DEV_TRANSCRIPT_DEBUG) === 'true'
const enrollmentEnabled = import.meta.env.VITE_VOICE_ENROLLMENT_ENABLED === 'true'
const mockApi = import.meta.env.VITE_USE_MOCK_API !== 'false'
const configuredDuration = Number(import.meta.env.VITE_ENROLLMENT_DURATION_SECONDS)
const configuredMaximum = Number(import.meta.env.VITE_MAX_ENROLLMENT_PARTICIPANTS)
const enrollmentConfig = {
  durationSeconds: Number.isFinite(configuredDuration) && configuredDuration >= 1 && configuredDuration <= 120 ? configuredDuration : 15,
  maxParticipants: Number.isInteger(configuredMaximum) && configuredMaximum >= 2 && configuredMaximum <= 5 ? configuredMaximum : 5,
  mockOutcome: import.meta.env.DEV && import.meta.env.VITE_ENROLLMENT_MOCK_OUTCOME === 'failure' ? 'failure' as const : 'success' as const,
}

function App() {
  const conversation = useConversation()
  const microphone = useMicrophone()
  const recorder = useAudioRecorder()
  const { status, activateRecording, pauseDiscussion, reportError } = conversation
  const { state: microphoneState, startMicrophone, getMicrophoneStream } = microphone
  const { state: recorderState, startRecording, pauseRecording } = recorder
  const sessionActiveRef = useRef(false)
  const isStartingRef = useRef(false)
  const isFinalizingRef = useRef(false)
  const resumeAppendRef = useRef(false)
  const requestIdRef = useRef(0)
  const requestControllerRef = useRef<AbortController | null>(null)
  const sessionIdRef = useRef<string | null>(null)
  const preparedSessionRef = useRef<ConversationResponse | null>(null)
  const [isFinalizing, setIsFinalizing] = useState(false)
  const [isDiscardDialogOpen, setIsDiscardDialogOpen] = useState(false)
  const [lastRecording, setLastRecording] = useState<CompletedRecording | null>(null)
  const [pendingSegments, setPendingSegments] = useState<CompletedRecording[]>([])
  const [processingError, setProcessingError] = useState<string | null>(null)
  const [developmentDebug, setDevelopmentDebug] = useState<DevelopmentDebug | null>(null)
  const [debugPhase, setDebugPhase] = useState<'idle' | 'processing' | 'error'>('idle')
  const [showEnrollment, setShowEnrollment] = useState(false)
  const [preparingSession, setPreparingSession] = useState(false)
  const [sessionStartError, setSessionStartError] = useState<string | null>(null)
  const debugStartedRef = useRef<number | null>(null)

  const familyFriendlyError = (error: unknown) => {
    if (error instanceof ConversationServiceError && error.code === 'no_speech') return "We couldn't hear a conversation. Would you like to try again?"
    if (error instanceof DOMException && error.name === 'TimeoutError') return "We couldn't prepare the next question. Please try again."
    return "We couldn't prepare the next question. Please try again."
  }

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

  const startConversation = async (withEnrollment = false) => {
    if (isStartingRef.current) return
    isStartingRef.current = true
    setPreparingSession(true)
    setSessionStartError(null)
    sessionActiveRef.current = true
    requestIdRef.current += 1
    resumeAppendRef.current = false
    setLastRecording(null)
    setDevelopmentDebug(null)
    setDebugPhase('idle')
    const controller = new AbortController()
    requestControllerRef.current = controller
    try {
      const response = await conversationService.startSession({ signal: controller.signal, requestId: `session-start-${requestIdRef.current}` })
      if (!sessionActiveRef.current || controller.signal.aborted) return
      sessionIdRef.current = response.sessionId
      if (withEnrollment) {
        if (!mockApi && !response.voiceAccessToken) {
          void conversationService.endSession(response.sessionId).catch(() => undefined)
          sessionIdRef.current = null
          sessionActiveRef.current = false
          setSessionStartError('Voice setup is unavailable. Please check that the backend is running and try again.')
          return
        }
        preparedSessionRef.current = response
        setShowEnrollment(true)
      } else conversation.startConversation(response)
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) {
        if (withEnrollment) setSessionStartError('We could not start the session. Please try again.')
        else conversation.reportError()
      }
      sessionActiveRef.current = false
    } finally {
      isStartingRef.current = false
      setPreparingSession(false)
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
      if (sessionActiveRef.current && requestId === requestIdRef.current) {
        setPendingSegments([])
        setLastRecording(null)
        if (!isSkip) {
          const debug = nextPrompt?.developmentDebug
          setDevelopmentDebug(debug && debug.session_id === sessionId && debug.round_id === roundId ? { ...debug, frontend_wait_seconds: debugStartedRef.current === null ? undefined : (performance.now() - debugStartedRef.current) / 1000 } : null)
          setDebugPhase('idle')
        } else setDebugPhase('idle')
        recorder.discardRecording()
        setProcessingError(null)
        conversation.completeProcessing(nextPrompt)
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return
      if (sessionActiveRef.current && requestId === requestIdRef.current) {
        setProcessingError(familyFriendlyError(error))
        if (!isSkip) setDebugPhase('error')
        conversation.reportError()
      }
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
    debugStartedRef.current = performance.now()
    setDebugPhase('processing')
    setIsFinalizing(true)
    conversation.beginProcessing()
    const completedRound = await recorder.finishRecording()
    microphone.stopMicrophone()
    if (!completedRound?.segments.length || !sessionActiveRef.current) {
      isFinalizingRef.current = false
      setIsFinalizing(false)
      if (sessionActiveRef.current) {
        setProcessingError("We couldn't hear a conversation. Would you like to try again?")
        setDebugPhase('error')
        conversation.reportError()
      }
      return
    }
    setPendingSegments(completedRound.segments)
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
    if (isFinalizingRef.current || (conversation.status !== 'recording' && conversation.status !== 'paused' && conversation.status !== 'error')) return
    isFinalizingRef.current = true
    setIsFinalizing(true)
    recorder.discardRecording()
    microphone.stopMicrophone()
    setPendingSegments([])
    setLastRecording(null)
    setProcessingError(null)
    resumeAppendRef.current = false
    conversation.beginProcessing()
    void requestFollowingPrompt([], true)
  }

  const discardCurrentRecording = () => {
    recorder.discardRecording()
    microphone.stopMicrophone()
    resumeAppendRef.current = false
    setLastRecording(null)
    setPendingSegments([])
    setIsDiscardDialogOpen(false)
    if (conversation.status === 'recording') conversation.pauseDiscussion()
  }

  const retrySubmission = () => {
    if (isFinalizingRef.current || conversation.status !== 'error' || pendingSegments.length === 0) return
    isFinalizingRef.current = true
    debugStartedRef.current = performance.now()
    setDebugPhase('processing')
    setIsFinalizing(true)
    setProcessingError(null)
    conversation.beginProcessing()
    void requestFollowingPrompt(pendingSegments, false)
  }

  const recordAgain = () => {
    if (isFinalizingRef.current || conversation.status !== 'error') return
    recorder.discardRecording()
    microphone.stopMicrophone()
    setPendingSegments([])
    setLastRecording(null)
    setProcessingError(null)
    setDebugPhase('idle')
    conversation.recordAgain()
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
    setPendingSegments([])
    setProcessingError(null)
    setDevelopmentDebug(null)
    setDebugPhase('idle')
    debugStartedRef.current = null
    setIsDiscardDialogOpen(false)
    sessionIdRef.current = null
    preparedSessionRef.current = null
    conversation.endSession()
    isFinalizingRef.current = false
    setIsFinalizing(false)
  }

  const cancelSetup = () => {
    const session = sessionIdRef.current
    sessionActiveRef.current = false
    requestControllerRef.current?.abort()
    preparedSessionRef.current = null
    sessionIdRef.current = null
    setShowEnrollment(false)
    if (session) void conversationService.endSession(session).catch(() => undefined)
  }
  const beginPreparedConversation = () => {
    const response = preparedSessionRef.current
    if (!response || !sessionActiveRef.current) return
    preparedSessionRef.current = null
    setShowEnrollment(false)
    conversation.startConversation(response)
  }
  if (conversation.status === 'welcome' && showEnrollment && preparedSessionRef.current) {
    const prepared = preparedSessionRef.current
    return mockApi ? <VoiceEnrollmentFlow config={enrollmentConfig} onBack={cancelSetup} onStart={beginPreparedConversation} /> : <SessionEnrollmentFlow sessionId={prepared.sessionId} token={prepared.voiceAccessToken!} duration={enrollmentConfig.durationSeconds} maxParticipants={enrollmentConfig.maxParticipants} onBack={cancelSetup} onStart={beginPreparedConversation} />
  }
  if (conversation.status === 'welcome') return <WelcomeScreen onStart={() => void startConversation(enrollmentEnabled)} pending={preparingSession} error={sessionStartError} />
  if (conversation.status === 'ended') return <EndScreen onReturnHome={conversation.returnHome} />

  return <>{isDiscardDialogOpen && <DiscardRecordingDialog onCancel={() => setIsDiscardDialogOpen(false)} onConfirm={discardCurrentRecording} />}<ConversationScreen status={conversation.status} topic={conversation.topic} context={conversation.context} prompt={conversation.prompt} elapsedSeconds={conversation.elapsedSeconds} finishPrompt={() => void finishPrompt()} skipPrompt={skipPrompt} discardRecording={() => setIsDiscardDialogOpen(true)} retrySubmission={retrySubmission} recordAgain={recordAgain} togglePause={conversation.status === 'paused' ? resumeConversation : pauseConversation} endSession={endSession} isMicrophoneActive={microphone.state === 'active'} isAudioRecording={recorder.state === 'recording'} isFinalizing={isFinalizing} microphoneError={processingError ?? microphone.errorMessage ?? recorder.errorMessage} canRetry={pendingSegments.length > 0} />{import.meta.env.DEV && <AudioTestingPanel recording={lastRecording} />}{showDeveloperPanel && DeveloperPanel && <Suspense fallback={null}><DeveloperPanel result={developmentDebug} phase={debugPhase} diagnostic={processingError} onClear={() => setDevelopmentDebug(null)} /></Suspense>}</>
}

export default App
