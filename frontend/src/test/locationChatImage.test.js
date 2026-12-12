import { beforeEach, describe, expect, it, vi } from 'vitest'
import { resizeImageFile } from '../operator/locationChatImage'

describe('resizeImageFile', () => {
  beforeEach(() => {
    vi.stubGlobal('Image', class MockImage {
      constructor() {
        this.width = 2000
        this.height = 1500
        setTimeout(() => {
          if (this.onload) this.onload()
        }, 0)
      }
    })
    const drawImage = vi.fn()
    HTMLCanvasElement.prototype.getContext = () => ({ drawImage })
    HTMLCanvasElement.prototype.toBlob = (callback) => {
      callback(new Blob(['jpeg-bytes'], { type: 'image/jpeg' }))
    }
  })

  it('downscales large sources to a JPEG blob', async () => {
    const file = new File(['png'], 'fault.png', { type: 'image/png' })
    const resized = await resizeImageFile(file)
    expect(resized.type).toBe('image/jpeg')
    expect(resized.name).toBe('fault.jpg')
    expect(resized.size).toBeGreaterThan(0)
  })
})