import { ArrowRight, LoaderCircle } from 'lucide-react'

type ConversationControlsProps = { isProcessing: boolean; isRecording: boolean; isPaused: boolean; isError: boolean; canRetry: boolean; onDone: () => void; onSkip: () => void; onDiscard: () => void; onRetry: () => void; onRecordAgain: () => void }

export function ConversationControls({ isProcessing, isRecording, isPaused, isError, canRetry, onDone, onSkip, onDiscard, onRetry, onRecordAgain }: ConversationControlsProps) {
  const canManageRecording = isRecording || isPaused
  const helperText = isError ? 'Choose how you would like to continue.' : isPaused ? 'Recording is paused. Tap Resume when you are ready.' : 'Tap Done when everyone has finished sharing.'
  return <footer className="conversation-controls"><p>{helperText}</p><div className="conversation-controls__actions"><button className="button button--discard-link" type="button" onClick={onDiscard} disabled={!canManageRecording}>Discard Recording</button><button className="button button--skip" type="button" onClick={onSkip} disabled={!(canManageRecording || isError) || isProcessing}>Skip Question</button>{isError ? <><button className="button button--skip" type="button" onClick={onRecordAgain}>Record Again</button><button className="button button--done" type="button" onClick={onRetry} disabled={!canRetry}>Try Again</button></> : <button className="button button--done" type="button" onClick={onDone} disabled={!isRecording}>{isProcessing ? <><LoaderCircle aria-hidden="true" className="button__spinner" size={20} /><span>Preparing your next question…</span></> : <><span>Done</span><ArrowRight aria-hidden="true" size={22} strokeWidth={2.25} /></>}</button>}</div></footer>
}
