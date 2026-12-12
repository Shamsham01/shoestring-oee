import { useEffect, useState } from 'react'

export default function CockpitShiftToast({ message, onDismiss }) {
  const [visible, setVisible] = useState(Boolean(message))

  useEffect(() => {
    if (!message) {
      setVisible(false)
      return undefined
    }
    setVisible(true)
    const timer = window.setTimeout(() => {
      setVisible(false)
      onDismiss?.()
    }, 5000)
    return () => window.clearTimeout(timer)
  }, [message, onDismiss])

  if (!message || !visible) return null

  return (
    <div className="op-cockpit-toast" role="status" data-testid="shift-notice-toast">
      <span>{message}</span>
      <button
        type="button"
        className="op-cockpit-toast-close"
        aria-label="Dismiss"
        onClick={() => {
          setVisible(false)
          onDismiss?.()
        }}
      >
        ×
      </button>
    </div>
  )
}