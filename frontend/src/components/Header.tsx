import { Pause, Play } from 'lucide-react'

type HeaderProps = { isPaused: boolean; canPause: boolean; onTogglePause: () => void; onEndSession: () => void }

export function Header({ isPaused, canPause, onTogglePause, onEndSession }: HeaderProps) {
  return <header className="session-header"><a className="brand" href="#conversation" aria-label="Together home"><span className="brand__mark" aria-hidden="true">t</span><span>Together</span></a><div className="session-header__actions"><button className="button button--quiet" type="button" onClick={onTogglePause} disabled={!canPause}>{isPaused ? <Play aria-hidden="true" size={19} strokeWidth={2.25} /> : <Pause aria-hidden="true" size={19} strokeWidth={2.25} />}<span>{isPaused ? 'Resume' : 'Pause'}</span></button><button className="button button--end" type="button" onClick={onEndSession}>End Session</button></div></header>
}
