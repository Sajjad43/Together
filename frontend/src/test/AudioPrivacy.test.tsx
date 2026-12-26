import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { useAudioRecorder } from '../hooks/useAudioRecorder'

afterEach(() => vi.unstubAllGlobals())

it('ignores late audio from a discarded recording when another recording starts', async () => {
  const instances: FakeRecorder[] = []
  class FakeRecorder {
    static isTypeSupported() { return true }
    state: RecordingState = 'inactive'
    mimeType = 'audio/webm'
    ondataavailable: ((event: BlobEvent) => void) | null = null
    onstop: (() => void) | null = null
    onerror: (() => void) | null = null
    constructor() { instances.push(this) }
    start() { this.state = 'recording' }
    stop() { this.state = 'inactive' }
  }
  vi.stubGlobal('MediaRecorder', FakeRecorder)
  const { result, unmount } = renderHook(() => useAudioRecorder())
  const stream = {} as MediaStream
  act(() => { result.current.startRecording(stream); result.current.discardRecording(); result.current.startRecording(stream) })
  const data = (value: string) => ({ data: new Blob([value]) }) as BlobEvent
  act(() => { instances[0].ondataavailable?.(data('discarded-secret')); instances[1].ondataavailable?.(data('current')) })
  let completed!: ReturnType<typeof result.current.finishRecording>
  act(() => { completed = result.current.finishRecording(); instances[1].onstop?.() })
  const recording = await completed
  expect(recording?.segments[0].blob.size).toBe(7)
  unmount()
})
