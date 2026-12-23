import { ConversationControls } from '../components/ConversationControls'
import { Header } from '../components/Header'
import { MicrophoneIndicator } from '../components/MicrophoneIndicator'
import { ReflectionPrompt } from '../components/ReflectionPrompt'
import type { ConversationStatus } from '../hooks/useConversation'

type ConversationScreenProps = { status: ConversationStatus; topic: string; context: string; prompt: string; elapsedSeconds: number; finishPrompt: () => void; skipPrompt: () => void; discardRecording: () => void; togglePause: () => void; endSession: () => void; isMicrophoneActive: boolean; isAudioRecording: boolean; isFinalizing: boolean; microphoneError: string | null }

export function ConversationScreen({ status, topic, context, prompt, elapsedSeconds, finishPrompt, skipPrompt, discardRecording, togglePause, endSession, isMicrophoneActive, isAudioRecording, isFinalizing, microphoneError }: ConversationScreenProps) {
  const isRecording = status === 'recording'
  const isPaused = status === 'paused'
  const isProcessing = status === 'processing' || isFinalizing
  return <main className="conversation-screen" id="conversation"><Header isPaused={isPaused} canPause={(isRecording || isPaused) && !isFinalizing} onTogglePause={togglePause} onEndSession={endSession} /><div className="conversation-screen__body"><ReflectionPrompt topic={`This Week · ${topic}`} context={context} question={prompt} /><MicrophoneIndicator isMicrophoneActive={isMicrophoneActive} isAudioRecording={isAudioRecording && !isProcessing && !isPaused} isPaused={isPaused} isProcessing={isProcessing} elapsedSeconds={elapsedSeconds} errorMessage={microphoneError} /></div><ConversationControls isProcessing={isProcessing} isRecording={isRecording && !isFinalizing} isPaused={isPaused} onDone={finishPrompt} onSkip={skipPrompt} onDiscard={discardRecording} /></main>
}
