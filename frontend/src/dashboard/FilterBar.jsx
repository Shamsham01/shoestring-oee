import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import './filterBar.css'

const EMPTY = { product_families: [], products: [], operations: [] }

function optionLabel(prefix, row, fallback) {
  if (!row) return fallback
  return `${prefix}: ${row.name}`
}

export default function FilterBar({
  idPrefix,
  periodName,
  periods,
  period,
  defaultPeriod,
  start,
  end,
  familyId,
  productId,
  operationId,
  onPeriod,
  onDate,
  onChange,
  onReset,
  onClear,
}) {
  const [open, setOpen] = useState(true)
  const [productQuery, setProductQuery] = useState('')
  const optionsQuery = useQuery({
    queryKey: ['dashboard-filter-options'],
    queryFn: ({ signal }) => api.dashboardFilterOptions(signal),
    staleTime: 60_000,
  })
  const options = optionsQuery.data || EMPTY
  const families = options.product_families || []
  const operations = options.operations || []
  const needle = productQuery.trim().toLowerCase()
  const products = (options.products || []).filter((row) => {
    if (familyId && row.product_family_id !== familyId) return false
    if (!needle) return true
    return `${row.code} ${row.name}`.toLowerCase().includes(needle)
  })
  const family = families.find((row) => row.id === familyId)
  const product = (options.products || []).find((row) => row.id === productId)
  const operation = operations.find((row) => row.id === operationId)
  const pills = []
  if (period !== defaultPeriod) {
    const label = periods.find(([key]) => key === period)?.[1] || period
    pills.push({ key: 'period', label })
  }
  if (start) pills.push({ key: 'start', label: `From ${start}` })
  if (end) pills.push({ key: 'end', label: `To ${end}` })
  if (familyId) pills.push({
    key: 'product_family_id',
    label: optionLabel('Family', family, `Family: ${familyId}`),
  })
  if (productId) pills.push({
    key: 'product_id',
    label: optionLabel('Product', product, `Product: ${productId}`),
  })
  if (operationId) pills.push({
    key: 'operation_id',
    label: optionLabel('Operation', operation, `Operation: ${operationId}`),
  })

  function changeFamily(value) {
    const updates = { product_family_id: value }
    if (productId) {
      const still = (options.products || []).some((row) => (
        row.id === productId && (!value || row.product_family_id === value)
      ))
      if (!still) updates.product_id = ''
    }
    setProductQuery('')
    onChange(updates)
  }

  const panelId = `${idPrefix}-filters`
  return (
    <search className="df-bar" aria-label="Dashboard filters" data-testid="dashboard-filters">
      <div className="df-tools">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((current) => !current)}
        >
          {open ? 'Hide filters' : 'Show filters'}
        </button>
        <button type="button" onClick={onReset}>Reset filters</button>
      </div>
      <div className="df-row" id={panelId} hidden={!open}>
        <fieldset>
          <legend>Period</legend>
          <div className="df-switch">
            {periods.map(([key, label]) => (
              <label key={key}>
                <input
                  type="radio"
                  name={periodName}
                  value={key}
                  checked={period === key}
                  onChange={() => onPeriod(key)}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-from`}>From</label>
          <input
            id={`${idPrefix}-from`}
            type="date"
            name="start"
            value={start}
            onChange={(event) => onDate('start', event.target.value)}
          />
        </div>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-to`}>To</label>
          <input
            id={`${idPrefix}-to`}
            type="date"
            name="end"
            value={end}
            onChange={(event) => onDate('end', event.target.value)}
          />
        </div>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-family`}>Product family</label>
          <select
            id={`${idPrefix}-family`}
            name="product_family_id"
            value={familyId}
            onChange={(event) => changeFamily(event.target.value)}
          >
            <option value="">All families</option>
            {families.map((row) => (
              <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
            ))}
          </select>
        </div>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-find`}>Find a product</label>
          <input
            id={`${idPrefix}-find`}
            type="search"
            name="product_query"
            value={productQuery}
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            onChange={(event) => setProductQuery(event.target.value)}
          />
        </div>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-product`}>Product</label>
          <select
            id={`${idPrefix}-product`}
            name="product_id"
            value={products.some((row) => row.id === productId) ? productId : ''}
            onChange={(event) => onChange({ product_id: event.target.value })}
          >
            <option value="">All products</option>
            {products.map((row) => (
              <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
            ))}
          </select>
        </div>
        <div className="df-field">
          <label htmlFor={`${idPrefix}-operation`}>Operation</label>
          <select
            id={`${idPrefix}-operation`}
            name="operation_id"
            value={operationId}
            onChange={(event) => onChange({ operation_id: event.target.value })}
          >
            <option value="">All operations</option>
            {operations.map((row) => (
              <option key={row.id} value={row.id}>{row.code} — {row.name}</option>
            ))}
          </select>
        </div>
      </div>
      {pills.length > 0 && (
        <ul className="df-pills" aria-label="Active filters">
          {pills.map((pill) => (
            <li key={pill.key} className="df-pill">
              <button type="button" onClick={() => onClear(pill.key)}>
                {pill.label}
                <span aria-hidden="true"> ×</span>
                <span className="df-sr"> Remove</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </search>
  )
}
