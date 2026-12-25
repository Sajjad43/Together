import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import DeveloperPanel from '../components/DeveloperPanel'
import type { DevelopmentDebug } from '../types/conversation'

const data: DevelopmentDebug = {
  session_id: 'S001', round_id: 'R001', question: 'What did we enjoy?', topic: 'Activity',
  audio_duration_seconds: 4, audio_segment_count: 2, diarization_enabled: true,
  speaker_mode: 'auto', detected_speakers: 2, transcription_status: 'completed', diarization_status: 'completed',
  transcript: 'Fictional hello.', word_count: 2,
  segments: [{ source_segment_index: 1, start_seconds: 0, end_seconds: 2, text: 'Fictional hello.' }],
  words: [{ source_segment_index: 1, text: ' hello.', start_seconds: 1, end_seconds: 2 }],
  turns: [{ speaker: 'SPEAKER_00', start: 0, end: 1, duration: 1, text: 'Fictional', word_count: 1, uncertain: false }, { speaker: 'UNKNOWN', start: 1, end: 2, duration: 1, text: ' hello.', word_count: 1, uncertain: true }],
  speaker_intervals: [{ speaker: 'SPEAKER_00', start: 0, end: 2 }, { speaker: 'SPEAKER_01', start: 1, end: 3 }],
  speaking_duration_per_speaker: { SPEAKER_00: 2, SPEAKER_01: 2 }, word_count_per_speaker: { SPEAKER_00: 1, UNKNOWN: 1 },
  unassigned_word_count: 1, ambiguous_word_count: 1, transcription_seconds: 1, backend_seconds: 2, frontend_wait_seconds: 2.5,
}

describe('Developer panel', () => {
  it('starts collapsed and displays completed-round data, overlap and uncertainty', () => {
    const clear = vi.fn()
    render(<DeveloperPanel result={data} phase="idle" onClear={clear} />)
    const details = screen.getByLabelText('Developer panel')
    expect(details).not.toHaveAttribute('open')
    fireEvent.click(screen.getByText(/Developer Panel/))
    expect(within(details).getByText('R001')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Speaker Dialogue' }))
    expect(screen.getByText(/Overlapping speech detected/)).toBeInTheDocument()
    expect(screen.getByText(/UNKNOWN.*Review attribution/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Participation' }))
    expect(screen.getByText(/Unknown words: 1; ambiguous words: 1/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Performance' }))
    expect(screen.getAllByText('N/A').length).toBeGreaterThan(0)
    fireEvent.click(screen.getByRole('button', { name: 'Clear Results' }))
    expect(clear).toHaveBeenCalledOnce()
  })

  it('shows fallback and identifies older results during a failed request', () => {
    render(<DeveloperPanel result={{ ...data, diarization_status: 'failed', fallback_status: 'timeout' }} phase="error" onClear={() => {}} />)
    fireEvent.click(screen.getByText(/Developer Panel/))
    expect(screen.getByText(/previous completed round/)).toBeInTheDocument()
    expect(screen.getByText(/aggregate fallback was used/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Participation' }))
    expect(screen.getByText('Speaker statistics are unavailable for this round.')).toBeInTheDocument()
  })
})
