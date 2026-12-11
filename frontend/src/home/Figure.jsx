export default function Figure({ figure }) {
  if (figure.kind === 'missing') {
    return (
      <span className="home-missing">
        <span className="home-missing-primary">{figure.primary}</span>
        {figure.detail ? <span className="home-missing-detail">{figure.detail}</span> : null}
      </span>
    )
  }
  return (
    <span className="home-figure">
      <span className="home-figure-primary">{figure.primary}</span>
      {figure.detail ? <span className="home-figure-detail">{figure.detail}</span> : null}
    </span>
  )
}
