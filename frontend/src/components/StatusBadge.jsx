const TONES = new Set(['good', 'warning', 'error', 'info', 'idle'])

export default function StatusBadge({ tone = 'idle', children }) {
  const name = TONES.has(tone) ? tone : 'idle'
  return <span className={`ss-badge ss-badge-${name}`}>{children}</span>
}
