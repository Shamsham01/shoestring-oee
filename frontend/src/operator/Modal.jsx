import { useEffect, useRef } from 'react'

export default function Modal({
  open, labelledBy, ariaLabel, className = 'op-dialog', children, onDismiss,
}) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return undefined
    if (open && !dialog.open) dialog.showModal()
    else if (!open && dialog.open) dialog.close()
    return undefined
  }, [open])
  return (
    <dialog
      ref={ref}
      className={className}
      aria-labelledby={labelledBy || undefined}
      aria-label={!labelledBy ? ariaLabel : undefined}
      onClose={onDismiss}
    >
      {children}
    </dialog>
  )
}