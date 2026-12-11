export function formatElapsed(seconds) {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours > 0) {
    return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  }
  return `${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function elapsedSeconds(startedAt, nowMs = Date.now()) {
  const start = new Date(startedAt).getTime()
  if (!Number.isFinite(start)) return 0
  return Math.max(0, (nowMs - start) / 1000)
}