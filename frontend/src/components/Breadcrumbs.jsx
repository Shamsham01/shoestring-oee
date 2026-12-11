export default function Breadcrumbs({ items }) {
  return (
    <nav className="ss-crumbs" aria-label="Breadcrumb">
      <ol>
        {items.map((item, index) => {
          const current = index === items.length - 1
          return (
            <li key={item.label}>
              {current ? <span aria-current="page">{item.label}</span> : <span>{item.label}</span>}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
