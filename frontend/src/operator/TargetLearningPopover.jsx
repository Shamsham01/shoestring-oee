import { useEffect, useId, useRef, useState } from 'react'
import { Button } from 'react-bootstrap'

const STAFFING = {
  ONE: 'Staffing: one operator.',
  TWO_OR_MORE: 'Staffing: two or more operators.',
  UNSTAFFED: 'No operator is on this job, so a new observation is not counted yet.',
  UNSTAFFED_HINT: 'Use Start my shift in the Shift pill, then join this job.',
}

export default function TargetLearningPopover({
  learning,
  blocked,
  onReworkTimeStart,
  onReworkTimeEnd,
  reworkSeconds,
  hideLearningPill = false,
}) {
  const popoverId = useId()
  const triggerRef = useRef(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!open) return undefined
    function onDoc(event) {
      if (triggerRef.current?.contains(event.target)) return
      const panel = document.getElementById(popoverId)
      if (panel?.contains(event.target)) return
      setOpen(false)
    }
    function onKey(event) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('pointerdown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, popoverId])

  if (!learning) return null
  const learningMode = learning.learning_mode !== false
  const valid = Number(learning.valid_observations) || 0
  const minimum = Math.max(1, Number(learning.min_observations) || 1)
  const shown = Math.min(valid, minimum)
  const unstaffed = learning.staffing_arrangement === 'UNSTAFFED'
  const staffing = unstaffed ? STAFFING.UNSTAFFED : (STAFFING[learning.staffing_arrangement] || '')
  const targetReady = valid >= minimum
  const showStartRework = learningMode && !targetReady && !learning.open_rework

  if (!learningMode && !learning.open_rework) return null

  return (
    <div className="op-cockpit-learning-wrap">
      {learning.open_rework && (
        <button
          type="button"
          className="op-cockpit-pill op-cockpit-pill-rework-live"
          onClick={() => onReworkTimeEnd?.()}
          disabled={blocked}
          data-testid="rework-timer-bar"
        >
          Rework · {formatMmSs(reworkSeconds)}
        </button>
      )}
      {learningMode && !hideLearningPill && (
        <button
          type="button"
          ref={triggerRef}
          className="op-cockpit-pill op-cockpit-pill-learning"
          aria-expanded={open}
          aria-controls={popoverId}
          onClick={() => setOpen((value) => !value)}
          data-testid="target-learning-pill"
        >
          Target learning {shown}/{minimum}
        </button>
      )}
      {open && learningMode && (
        <div id={popoverId} className="op-learning-popover" role="dialog" aria-labelledby={`${popoverId}-title`}>
          <h3 id={`${popoverId}-title`} className="op-learning-popover-title">Target learning</h3>
          <p className="op-learning-popover-count">{valid} of {minimum} valid observations</p>
          <progress max={minimum} value={shown} aria-label="Target learning progress" />
          <p className="op-learning-popover-note">
            When this job reaches {minimum} valid observations, the learned standard activates
            automatically and True OEE, Performance, and ETA at standard appear here.
          </p>
          {staffing && <p className="op-learning-popover-staffing">{staffing}</p>}
          {unstaffed && <p className="op-learning-popover-staffing">{STAFFING.UNSTAFFED_HINT}</p>}
          {showStartRework && (
            <Button
              type="button"
              variant="outline-primary"
              size="sm"
              className="op-learning-rework-start"
              disabled={blocked}
              onClick={() => onReworkTimeStart?.()}
            >
              Start rework time
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

function formatMmSs(totalSeconds) {
  const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0))
  const mm = String(Math.floor(seconds / 60)).padStart(2, '0')
  const ss = String(seconds % 60).padStart(2, '0')
  return `${mm}:${ss}`
}