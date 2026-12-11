export default function EmptyState({ title, children }) {
  return (
    <div className="ss-empty">
      <p className="ss-empty-title">{title}</p>
      {children ? <p className="ss-empty-text">{children}</p> : null}
    </div>
  )
}
