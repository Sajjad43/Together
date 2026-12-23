import type { CSSProperties } from 'react'

const barHeights = [18, 30, 42, 26, 48, 34, 22]
type AudioWaveformProps = { side: 'left' | 'right'; active: boolean }

export function AudioWaveform({ side, active }: AudioWaveformProps) {
  return <div className={`audio-waveform audio-waveform--${side} ${active ? 'audio-waveform--active' : ''}`} aria-hidden="true">{barHeights.map((height, index) => <span className="audio-waveform__bar" key={`${side}-${index}`} style={{ '--bar-height': `${height}px`, '--delay': `${index * 120}ms` } as CSSProperties} />)}</div>
}
