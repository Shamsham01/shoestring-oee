const MAX_EDGE = 1024
const JPEG_QUALITY = 0.78

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const image = new Image()
    image.onload = () => {
      URL.revokeObjectURL(url)
      resolve(image)
    }
    image.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('Could not read the image.'))
    }
    image.src = url
  })
}

/** Resize an image file to a lightweight JPEG blob before upload. */
export async function resizeImageFile(file, { maxEdge = MAX_EDGE, quality = JPEG_QUALITY } = {}) {
  const image = await loadImage(file)
  const scale = Math.min(1, maxEdge / Math.max(image.width, image.height))
  const width = Math.max(1, Math.round(image.width * scale))
  const height = Math.max(1, Math.round(image.height * scale))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  ctx.drawImage(image, 0, 0, width, height)
  const blob = await new Promise((resolve, reject) => {
    canvas.toBlob((result) => {
      if (!result) reject(new Error('Could not compress the image.'))
      else resolve(result)
    }, 'image/jpeg', quality)
  })
  const base = (file.name || 'photo').replace(/\.[^.]+$/, '')
  return new File([blob], `${base}.jpg`, { type: 'image/jpeg', lastModified: Date.now() })
}