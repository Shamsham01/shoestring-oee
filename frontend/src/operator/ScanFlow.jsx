import { useEffect, useId, useState } from 'react'
import { Alert, Button, Form } from 'react-bootstrap'
import { useQuery } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { IconBox, IconSearch } from '../components/icons'
import Loading from '../components/Loading'

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'back']

function press(digits, key) {
  if (key === 'clear') return ''
  if (key === 'back') return digits.slice(0, -1)
  if (digits.length >= 7) return digits
  return `${digits}${key}`
}

function initialDigits(draft) {
  if (draft.suggested_quantity != null && draft.suggested_quantity >= 1) {
    return String(draft.suggested_quantity)
  }
  return '1'
}

export default function ScanDraft({
  draft, creating, adding, error, runningNumber, onDismiss, onCreate, onAdd, asModal = false,
  canStartProduction = true,
}) {
  const headingId = useId()
  const [selection, setSelection] = useState(null)
  const [digits, setDigits] = useState('1')
  const [operationId, setOperationId] = useState('')
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')

  useEffect(() => {
    setSelection(null)
    setOperationId('')
    setSearch('')
    setDebounced('')
    setDigits(initialDigits(draft))
  }, [draft.code, draft.outcome, draft.quantity_mode, draft.suggested_quantity])

  useEffect(() => {
    const term = search.trim()
    if (!term) {
      setDebounced('')
      return undefined
    }
    const timer = setTimeout(() => setDebounced(term), 300)
    return () => clearTimeout(timer)
  }, [search])

  const catalogue = useQuery({
    queryKey: ['products', 'scan', debounced],
    queryFn: ({ signal }) => api.products({ search: debounced, page_size: 20 }, signal),
    enabled: draft.outcome === 'none' && !selection && Boolean(debounced),
  })

  const chosen = selection || ((draft.outcome === 'item' || draft.outcome === 'order') ? draft : null)
  const operations = chosen?.operations?.length ? chosen.operations : (draft.operations || [])
  const operation = chosen?.operation || draft.operation
  const needsOperation = Boolean(chosen) && !operation && operations.length > 0 && !operationId
  const quantityReady = /^[1-9]\d*$/.test(digits)
  const ready = Boolean(chosen) && chosen.can_create !== false && !needsOperation && quantityReady && !creating && !adding

  function chooseProduct(product) {
    setSelection({
      outcome: 'item',
      product,
      order: null,
      quantity_mode: product.quantity_mode || 'BATCH',
      operation: draft.operation,
      operations: draft.operations || [],
      suggested_quantity: 1,
      can_create: true,
    })
    setDigits('1')
    setOperationId('')
  }

  function chooseRecord(choice) {
    if (choice.kind === 'order') {
      setSelection({
        outcome: 'order',
        product: {
          id: choice.product, code: choice.code, name: choice.name,
          quantity_mode: choice.quantity_mode,
        },
        order: {
          id: choice.id, order_number: choice.code,
          product_name: choice.name, quantity_mode: choice.quantity_mode,
        },
        quantity_mode: choice.quantity_mode,
        operation: null,
        operations: draft.operations || [],
        suggested_quantity: null,
        can_create: true,
      })
    } else {
      chooseProduct({
        id: choice.id, code: choice.code, name: choice.name,
        quantity_mode: choice.quantity_mode,
      })
      return
    }
    setDigits('1')
    setOperationId('')
  }

  function payload() {
    const product = chosen.product
    const order = chosen.order
    return {
      code: draft.code,
      target: chosen.outcome === 'order' ? 'order' : 'item',
      product: product?.id,
      order: order?.id,
      planned_quantity: Number(digits),
      operation: operationId || operation?.id,
    }
  }

  function submit() {
    if (!ready) return
    onCreate(payload())
  }

  function add() {
    if (!ready || !onAdd) return
    onAdd(payload())
  }

  const productCode = chosen?.product?.code
    || (chosen?.outcome === 'order' ? chosen.order?.order_number : null)
  const title = chosen?.outcome === 'order'
    ? (chosen.order?.order_number || draft.code)
    : (chosen?.product?.code || draft.code)

  const body = (
    <>
      {!asModal && (
        <button type="button" className="btn btn-link op-back px-0" onClick={onDismiss}>
          Back to jobs
        </button>
      )}
      {asModal && (
        <div className="op-draft-modal-head">
          <h2 id={headingId} className="h4 mb-0">{draft.outcome === 'none' && !chosen ? 'No match' : title}</h2>
          <button type="button" className="btn-close" aria-label="Close" onClick={onDismiss} />
        </div>
      )}
      {!asModal && (
        <h2 id={headingId}>{draft.outcome === 'none' && !chosen ? 'No match' : title}</h2>
      )}
      {draft.message && (!chosen || chosen.can_create === false) && (
        <Alert variant={draft.outcome === 'none' ? 'warning' : 'info'}>{draft.message}</Alert>
      )}
      {runningNumber && chosen && (
        <p className="op-scan-note">Starting this job suspends {runningNumber}.</p>
      )}

      {draft.outcome === 'choose' && !chosen && (
        <div className="op-choice-list">
          {draft.choices.map((choice) => (
            <button
              key={`${choice.kind}-${choice.id}`}
              type="button"
              className="op-choice"
              onClick={() => chooseRecord(choice)}
            >
              <span>{choice.kind === 'order' ? 'Order' : 'Item'} {choice.code}</span>
              <span>{choice.name}</span>
            </button>
          ))}
        </div>
      )}

      {draft.outcome === 'none' && !chosen && (
        <Form onSubmit={(event) => event.preventDefault()} aria-labelledby={headingId}>
          <Form.Group className="op-field" controlId="catalogue-search">
            <Form.Label>Product</Form.Label>
            <Form.Control
              type="search"
              value={search}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              enterKeyHint="search"
              placeholder="Item number or name"
              onChange={(event) => setSearch(event.target.value)}
            />
          </Form.Group>
          {catalogue.isFetching && <Loading label="Searching the catalogue" />}
          {catalogue.isError && <Alert variant="danger">{catalogue.error.message}</Alert>}
          {debounced && !catalogue.isFetching && !catalogue.isError && (
            <div className="op-choice-list">
              {pageRows(catalogue.data).map((product) => (
                <button
                  key={product.id}
                  type="button"
                  className="op-choice"
                  onClick={() => chooseProduct(product)}
                >
                  <IconBox />
                  <span className="ss-mono">{product.code}</span>
                  <span>{product.name}</span>
                </button>
              ))}
              {!pageRows(catalogue.data).length && (
                <p>No product matches that search.</p>
              )}
            </div>
          )}
          {!debounced && (
            <p className="op-scan-note">
              <IconSearch />
              Search the catalogue, then set the quantity and start.
            </p>
          )}
        </Form>
      )}

      {chosen && (
        <>
          {productCode && chosen.outcome !== 'order' && (
            <p className="op-scan-item">
              <span className="op-scan-item-label">Item number</span>
              <span className="ss-mono">{productCode}</span>
            </p>
          )}
          <p className="op-work-product">
            <span className="op-scan-item-label">Description</span>
            <span>{chosen.product?.name || chosen.order?.product_name}</span>
            {chosen.outcome === 'order' ? ` · Order ${chosen.order?.order_number}` : ''}
          </p>
          {operation && !needsOperation && (
            <p className="op-scan-note">Operation {operation.name}</p>
          )}
          {needsOperation && (
            <div className="op-choice-list" role="group" aria-label="Operation">
              {operations.map((row) => (
                <button
                  key={row.id}
                  type="button"
                  className="op-choice"
                  onClick={() => setOperationId(row.id)}
                >
                  {row.name}
                </button>
              ))}
            </div>
          )}
          {operationId && (
            <p className="op-scan-note">
              Operation {operations.find((row) => row.id === operationId)?.name}
            </p>
          )}
          <Form.Group className="op-field" controlId="scan-planned-quantity">
            <Form.Label>Planned quantity</Form.Label>
            <Form.Control
              type="number"
              inputMode="numeric"
              min={1}
              step={1}
              value={digits}
              data-testid="planned-quantity"
              aria-live="polite"
              onChange={(event) => {
                const next = event.target.value.replace(/\D/g, '').slice(0, 7)
                setDigits(next)
              }}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && ready) {
                  event.preventDefault()
                  submit()
                }
              }}
            />
          </Form.Group>
          <div className="op-pad op-scan-pad" role="group" aria-label="Planned quantity keypad">
            {KEYS.map((key) => (
              <Button
                key={key}
                type="button"
                variant="outline-secondary"
                className="op-pad-key"
                onClick={() => setDigits((current) => press(current, key))}
              >
                {key === 'clear' ? 'Clear' : key === 'back' ? 'Delete' : key}
              </Button>
            ))}
          </div>
          {chosen.can_create === false && draft.message && null}
          {error && <Alert variant="danger">{error}</Alert>}
          <p className="op-scan-note">Create and add puts the job on your schedule and does not start it.</p>
          <div className="op-draft-actions">
            <Button
              type="button"
              variant="primary"
              className="op-start"
              disabled={!ready}
              onClick={add}
            >
              {adding ? 'Adding…' : 'Create and add'}
            </Button>
            <Button
              type="button"
              variant="outline-primary"
              className="op-start"
              disabled={!ready || !canStartProduction}
              onClick={submit}
            >
              {creating ? 'Starting…' : 'Create and start'}
            </Button>
          </div>
        </>
      )}
    </>
  )

  if (asModal) {
    return <div className="op-draft-modal" data-testid="scan-draft-modal">{body}</div>
  }
  return (
    <section className="op-panel op-draft" aria-labelledby={headingId}>
      {body}
    </section>
  )
}