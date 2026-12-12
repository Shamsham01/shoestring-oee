import { describe, expect, it } from 'vitest'
import conf from '../../nginx/app-locations.conf?raw'

describe('operator content security policy', () => {
  it('allows blob images so location chat can preview and resize uploads', () => {
    const policy = conf.match(/Content-Security-Policy "([^"]+)"/)?.[1]
    expect(policy).toBeTruthy()
    const imgSrc = policy.split(';').map((part) => part.trim()).find((part) => part.startsWith('img-src'))
    expect(imgSrc).toBe("img-src 'self' data: blob:")
  })
})
