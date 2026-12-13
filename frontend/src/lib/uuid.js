/**
 * Random UUID for idempotency keys that works outside secure contexts.
 *
 * crypto.randomUUID() only exists in secure contexts (HTTPS or localhost).
 * When the app is served over plain HTTP on a LAN or Tailscale address, for
 * example http://100.100.206.39:8088 from a phone, it is undefined and any
 * command that builds a key throws before sending a request.
 * crypto.getRandomValues() is available in insecure contexts, so it is used
 * to build an RFC 4122 version 4 UUID instead.
 */
export function randomId() {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') {
    return c.randomUUID()
  }
  if (!c || typeof c.getRandomValues !== 'function') {
    throw new Error('No secure random source is available to create an id.')
  }
  const bytes = c.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40 // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80 // RFC 4122 variant
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
