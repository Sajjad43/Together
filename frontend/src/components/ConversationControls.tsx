import { ArrowRight, LoaderCircle } from 'lucide-react'

type ConversationControlsProps = { isProcessing: boolean; isRecording: boolean; isPaused: boolean; onDone: () => void; onSkip: () => void; onDiscard: () => void }

export function ConversationControls({ isProcessing, isRecording, isPaused, onDone, onSkip, onDiscard }: ConversationControlsProps) {
  const canManageRecording = isRecording || isPaused
  const helperText = isPaused ? 'Recording is paused. Tap Resume when you are ready.' : 'Tap Done when everyone has finished sharing.'
  return <footer className="conversation-controls"><p>{helperText}</p><div className="conversation-controls__actions"><button className="button button--discard-link" type="button" onClick={onDiscard} disabled={!canManageRecording}>Discard Recording</button><button className="button button--skip" type="button" onClick={onSkip} disabled={!canManageRecording}>Skip Question</button><button className="button button--done" type="button" onClick={onDone} disabled={!isRecording}>{isProcessing ? <><LoaderCircle aria-hidden="true" className="button__spinner" size={20} /><span>Generating your next question…</span></> : <><span>Done</span><ArrowRight aria-hidden="true" size={22} strokeWidth={2.25} /></>}</button></div></footer>
}
