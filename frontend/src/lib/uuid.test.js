import { afterEach, describe, expect, it, vi } from 'vitest'
import { randomId } from './uuid'

const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

// Replace globalThis.crypto with a stand-in for this test only.
function stubCrypto(value) {
  vi.stubGlobal('crypto', value)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('randomId', () => {
  it('uses crypto.randomUUID when it is available', () => {
    const randomUUID = vi.fn(() => '11111111-2222-4333-8444-555555555555')
    const getRandomValues = vi.fn()
    stubCrypto({ randomUUID, getRandomValues })
    expect(randomId()).toBe('11111111-2222-4333-8444-555555555555')
    expect(randomUUID).toHaveBeenCalledTimes(1)
    expect(getRandomValues).not.toHaveBeenCalled()
  })

  it('falls back to getRandomValues when randomUUID is undefined (insecure context)', () => {
    const real = globalThis.crypto
    stubCrypto({ getRandomValues: (array) => real.getRandomValues(array) })
    const ids = Array.from({ length: 200 }, () => randomId())
    for (const id of ids) expect(id).toMatch(V4)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('sets the version and variant bits in the fallback', () => {
    // All zero bytes and all 0xff bytes are the extremes the bit masks must fix.
    for (const fill of [0x00, 0xff]) {
      stubCrypto({
        getRandomValues: (array) => {
          array.fill(fill)
          return array
        },
      })
      expect(randomId()).toMatch(V4)
    }
  })

  it('matches the native format when randomUUID is present', () => {
    expect(randomId()).toMatch(V4)
  })
})
