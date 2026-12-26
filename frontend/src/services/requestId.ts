// IDs are scoped to one server session; the counter covers browsers without randomUUID.
let sequence = 0

export function createRequestId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') return globalThis.crypto.randomUUID()
  sequence += 1
  return `${Date.now().toString(36)}-${sequence.toString(36)}`
}
