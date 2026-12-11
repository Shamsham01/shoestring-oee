import { useEffect, useRef, useState } from 'react'
import { Button, Form } from 'react-bootstrap'
import { clock } from './clock'
import {
  QUALITY_ACTIONS, dispositionLabel, goodByDefault, qualityAvailable, qualityProblem, ratioLabel,
} from './words'

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'back']

export function QualitySummary({ account, compact = false }) {
  const reported = goodByDefault(account)
  const policyVersion = account.quality_policy_version || account.quality_definition
  return (
    <section
      className={compact ? 'op-panel op-quality-compact' : undefined}
      aria-label="Quality summary"
      data-testid="quality-summary"
    >
      {!compact && (
        <p>
          {reported
            ? 'Recorded output is good unless scrap or rework is reported. '
            : 'Unclassified units are not good. Rework still waiting is not accepted and is not scrap. '}
          These records cannot be edited or deleted. There is no correction on this screen.
        </p>
      )}
      {compact && reported && (
        <p className="small text-body-secondary mb-2">
          Recorded output counts as good unless you record scrap or rework.
        </p>
      )}
      {policyVersion ? (
        <p className={compact ? 'small text-body-secondary mb-2' : undefined} data-testid="quality-policy">
          {reported ? 'Good by Default' : 'Explicit confirmation'} ({policyVersion}).
        </p>
      ) : null}
      <dl className="op-quality">
        <Figure label="Processed" value={account.processed} />
        <Figure
          label={reported ? 'First-pass good' : 'First-pass accepted'}
          value={account.first_pass_good}
          testId="quality-first-pass"
        />
        <Figure
          label={reported ? 'Final good' : 'Final accepted'}
          value={reported ? (account.final_good ?? account.final_accepted) : account.final_accepted}
          testId="quality-final"
        />
        <Figure label="Scrap" value={account.scrap} testId="quality-scrap" />
        {reported ? (
          <Figure
            label="Successfully reworked"
            value={account.successfully_reworked ?? account.rework_accepted}
            testId="quality-reworked"
          />
        ) : (
          <>
            <Figure label="Rework required" value={account.rework_required} />
            <Figure label="Rework accepted" value={account.rework_accepted} testId="quality-rework-accepted" />
            <Figure label="Unclassified" value={account.unclassified} testId="quality-unclassified" />
            <Figure label="Rework still waiting" value={account.rework_unresolved} testId="quality-rework-waiting" />
            <Figure label="Unresolved" value={account.unresolved} testId="quality-unresolved" />
          </>
        )}
      </dl>
      <p data-testid="quality-rates" className={compact ? 'small mb-0' : undefined}>
        First-pass yield {ratioLabel(account.first_pass_yield)}.
        Final yield {ratioLabel(account.final_yield)}.
        Scrap rate {ratioLabel(account.scrap_rate)}.
        Rework rate {ratioLabel(account.rework_rate)}.
      </p>
      {account.flags?.includes('dispositions_exceed_processed') ? (
        <p role="status">The quality records do not fit the processed total, so the rates are not shown.</p>
      ) : null}
    </section>
  )
}

export function QualityHistory({ events, goodByDefaultPolicy = false }) {
  return (
    <div data-testid="quality-history">
      {!events.length ? <p>No quality records yet.</p> : (
    <ul className="op-history">
      {events.map((event) => (
        <li key={event.id}>
          {goodByDefaultPolicy && (event.disposition === 'REWORK_ACCEPTED'
            || event.quantity_category === 'REWORK_ACCEPTED')
            ? 'Rework recorded'
            : dispositionLabel(event.disposition || event.quantity_category)}
          : {event.quantity}
          {event.reason_name ? ` (${event.reason_name})` : ''}
        </li>
      ))}
    </ul>
      )}
    </div>
  )
}

export default function QualityPanel({
  account, events, blocked, onRecord, reasonsByDisposition, omit = [], readOnly = false,
}) {
  const [actionKey, setActionKey] = useState(null)
  const action = actionKey ? QUALITY_ACTIONS[actionKey] : null
  const reasons = action?.disposition ? (reasonsByDisposition[action.disposition] || []) : []
  const actions = Object.entries(QUALITY_ACTIONS).filter(([key]) => !omit.includes(key))

  return (
    <section aria-label="Quality">
      <QualitySummary account={account} />
      {readOnly ? (
        <p>This job is finished. These figures stay as recorded. They cannot be changed here.</p>
      ) : (
        <div className="op-actions">
          {actions.map(([key, item]) => (
            <Button
              key={key}
              type="button"
              variant={item.confirm ? 'outline-danger' : 'outline-primary'}
              disabled={blocked || qualityAvailable(account, item) < 1}
              onClick={() => setActionKey(key)}
            >
              {item.title}
            </Button>
          ))}
        </div>
      )}
      <h3 className="h6 mt-4">Quality history</h3>
      <QualityHistory events={events} goodByDefaultPolicy={goodByDefault(account)} />
      {action ? (
        <QualityDialog
          action={action}
          available={qualityAvailable(account, action)}
          reasons={reasons}
          onClose={() => setActionKey(null)}
          onSave={(path, fields, occurredAt) => {
            setActionKey(null)
            return onRecord(path, fields, occurredAt)
          }}
        />
      ) : null}
    </section>
  )
}

function Figure({ label, value, testId }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd data-testid={testId}>{value}</dd>
    </div>
  )
}

export function QualityDialog({ action, available, reasons, onClose, onSave }) {
  const ref = useRef(null)
  const [digits, setDigits] = useState('')
  const [reason, setReason] = useState('')
  const [occurredAt] = useState(() => clock.now().toISOString())
  const value = Number(digits)
  const problem = digits === '' ? '' : qualityProblem({ value, available })
  const reasonMissing = action.needsReason && !reason

  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])

  function press(key) {
    setDigits((current) => {
      if (key === 'clear') return ''
      if (key === 'back') return current.slice(0, -1)
      return (current + key).replace(/^0+(?=\d)/, '').slice(0, 7)
    })
  }

  function save() {
    if (digits === '' || problem || reasonMissing) return
    const fields = { quantity: value }
    if (reason) fields.reason = reason
    onSave(action.path, fields, occurredAt)
  }

  const waitingNote = action.note
    ? `${available} ${available === 1 ? 'unit is' : 'units are'} still recorded as good. ${action.note}`
    : `${available} ${available === 1 ? 'unit is' : 'units are'} waiting.`

  return (
    <dialog ref={ref} aria-labelledby="quality-title" onClose={onClose}>
      <h1 id="quality-title" className="h4">{action.title}</h1>
      <p>
        {waitingNote}
        {action.note ? '' : action.confirm
          ? ' Confirming records scrap. It cannot be edited or deleted, and this screen has no correction.'
          : ' This record cannot be edited or deleted, and this screen has no correction.'}
      </p>
      <p className="op-qty" data-testid="quality-quantity">{digits || '0'}</p>
      <div className="op-pad" aria-label="Quantity">
        {KEYS.map((key) => (
          <Button key={key} type="button" variant="outline-dark" onClick={() => press(key)}>
            {key === 'clear' ? 'Clear' : key === 'back' ? 'Delete' : key}
          </Button>
        ))}
      </div>
      <p role={problem ? 'alert' : undefined} className={problem ? 'op-note' : 'op-note op-reserve'}>
        {problem || 'Quantity check'}
      </p>
      {action.needsReason ? (
        <Form.Group className="mb-3">
          <Form.Label htmlFor="quality-reason">Reason</Form.Label>
          <Form.Select
            id="quality-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            required
          >
            <option value="">Choose a reason</option>
            {reasons.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </Form.Select>
          {reasons.length === 0 ? (
            <Form.Text>No reasons are available. Ask a supervisor to add one.</Form.Text>
          ) : null}
        </Form.Group>
      ) : null}
      <div className="d-flex gap-2 justify-content-end">
        <Button
          type="button"
          variant="outline-secondary"
          onClick={() => ref.current?.close()}
          autoFocus={action.confirm}
        >
          Cancel
        </Button>
        <Button
          type="button"
          variant={action.confirm ? 'danger' : 'primary'}
          onClick={save}
          disabled={digits === '' || Boolean(problem) || reasonMissing}
          autoFocus={!action.confirm}
        >
          {action.verb}
        </Button>
      </div>
    </dialog>
  )
}