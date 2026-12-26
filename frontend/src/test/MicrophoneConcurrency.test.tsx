import { act, renderHook } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { useMicrophone } from '../hooks/useMicrophone'

it('serializes overlapping microphone acquisition requests and stops the stale stream', async () => {
  const resolvers: ((stream: MediaStream) => void)[] = []
  const getUserMedia = vi.fn(() => new Promise<MediaStream>((resolve) => { resolvers.push(resolve) }))
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia } })
  const firstTrack = { stop: vi.fn() }; const secondTrack = { stop: vi.fn() }
  const stream = (track: { stop: () => void }) => ({ getTracks: () => [track] }) as unknown as MediaStream
  const { result, unmount } = renderHook(() => useMicrophone())
  let first!: Promise<boolean>; let second!: Promise<boolean>
  act(() => { first = result.current.startMicrophone(); second = result.current.startMicrophone() })
  expect(getUserMedia).toHaveBeenCalledTimes(1)
  await act(async () => { resolvers[0](stream(firstTrack)); await first })
  expect(firstTrack.stop).toHaveBeenCalledTimes(1)
  expect(getUserMedia).toHaveBeenCalledTimes(2)
  await act(async () => { resolvers[1](stream(secondTrack)); expect(await second).toBe(true) })
  unmount()
  expect(secondTrack.stop).toHaveBeenCalledTimes(1)
})
