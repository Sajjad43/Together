import { Mic } from 'lucide-react'
import { AudioWaveform } from './AudioWaveform'

type MicrophoneIndicatorProps = { isMicrophoneActive: boolean; isAudioRecording: boolean; isPaused: boolean; isProcessing: boolean; elapsedSeconds: number; errorMessage: string | null }

function formatTimer(seconds: number) { return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}` }

export function MicrophoneIndicator({ isMicrophoneActive, isAudioRecording, isPaused, isProcessing, elapsedSeconds, errorMessage }: MicrophoneIndicatorProps) {
  const statusText = errorMessage ? 'Conversation needs attention' : isPaused ? 'Recording paused.' : isProcessing ? 'Preparing next question' : isAudioRecording ? 'Recording conversation' : isMicrophoneActive ? 'Preparing to record' : 'Connecting microphone'
  return <section className={`microphone-indicator ${isAudioRecording ? 'microphone-indicator--active' : 'microphone-indicator--inactive'}`} aria-label={`${statusText}: ${formatTimer(elapsedSeconds)}`}><div className="microphone-indicator__visual"><AudioWaveform side="left" active={isAudioRecording} /><div className="microphone-indicator__pulse"><div className="microphone-indicator__circle"><Mic aria-hidden="true" size={42} strokeWidth={2.25} /></div></div><AudioWaveform side="right" active={isAudioRecording} /></div><p className="microphone-indicator__label">{statusText}</p>{isAudioRecording && <p className="microphone-indicator__timer">{formatTimer(elapsedSeconds)}</p>}{errorMessage && <p className="microphone-indicator__error" role="alert">{errorMessage}</p>}</section>
}
