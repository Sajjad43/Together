import { useEffect, useRef } from 'react'

type DiscardRecordingDialogProps = { onCancel: () => void; onConfirm: () => void }

export function DiscardRecordingDialog({ onCancel, onConfirm }: DiscardRecordingDialogProps) {
  const cancelButtonRef = useRef<HTMLButtonElement>(null)
  useEffect(() => { cancelButtonRef.current?.focus() }, [])
  return <div className="discard-dialog__backdrop" role="presentation" onMouseDown={onCancel}><section className="discard-dialog" role="dialog" aria-modal="true" aria-labelledby="discard-title" aria-describedby="discard-description" onMouseDown={(event) => event.stopPropagation()}><h2 id="discard-title">Discard this recording?</h2><p id="discard-description">This permanently removes the unsent audio from this question. Nothing will be uploaded.</p><div className="discard-dialog__actions"><button className="button button--skip" ref={cancelButtonRef} type="button" onClick={onCancel}>Keep recording</button><button className="button button--discard" type="button" onClick={onConfirm}>Discard recording</button></div></section></div>
}
