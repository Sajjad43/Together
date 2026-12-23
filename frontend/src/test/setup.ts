import '@testing-library/jest-dom/vitest'
import { afterEach, vi } from 'vitest'
import { cleanup } from '@testing-library/react'

afterEach(() => cleanup())

Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })

if (!URL.createObjectURL) URL.createObjectURL = vi.fn(() => 'blob:test-audio')
if (!URL.revokeObjectURL) URL.revokeObjectURL = vi.fn()
