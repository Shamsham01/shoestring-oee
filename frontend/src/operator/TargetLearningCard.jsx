import { Button } from 'react-bootstrap'
import { exclusionSummaryText, learningStaffingText } from './learningLabels'

function formatMmSs(totalSeconds) {
  const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0))
  const mm = String(Math.floor(seconds / 60)).padStart(2, '0')
  const ss = String(seconds % 60).padStart(2, '0')
  return `${mm}:${ss}`
}

export default function TargetLearningCard({
  learning,
  blocked,
  reworkSeconds,
  onReworkTimeStart,
  onReworkTimeEnd,
  hideStartButton = false,
}) {
  if (!learning || learning.learning_mode === false) return null
  const valid = Number(learning.valid_observations) || 0
  const minimum = Math.max(1, Number(learning.min_observations) || 1)
  const shown = Math.min(valid, minimum)
  const targetReady = valid >= minimum
  const showStartRework = !hideStartButton && !targetReady && !learning.open_rework
  const staffing = learningStaffingText(learning.staffing_arrangement)
  const exclusionNote = exclusionSummaryText(learning)

  return (
    <article
      className="op-cockpit-card op-cockpit-learning-card"
      data-testid="target-learning-card"
      aria-labelledby="target-learning-heading"
    >
      <header className="op-cockpit-learning-head">
        <h3 id="target-learning-heading" className="op-cockpit-learning-title">
          Target Learning in Progress
        </h3>
        <span className="op-cockpit-learning-badge">Learning mode</span>
      </header>
      <p className="op-cockpit-learning-count tabular-nums" id="target-learning-count">
        {valid}
        {' / '}
        {minimum}
        {' '}
        clean observations
      </p>
      <progress
        className="op-cockpit-learning-progress"
        max={minimum}
        value={shown}
        aria-label="Target learning progress"
        aria-describedby="target-learning-count"
      />
      {exclusionNote && (
        <p className="op-cockpit-learning-exclusion" role="status" data-testid="learning-exclusion-note">
          {exclusionNote}
        </p>
      )}
      {staffing && (
        <p className="op-cockpit-learning-staffing">{staffing}</p>
      )}
      <p className="op-cockpit-learning-note">
        At
        {' '}
        {minimum}
        {' '}
        valid observations for this product, operation and area, the shared standard activates automatically and full OEE returns here.
      </p>
      <div className="op-cockpit-learning-actions">
        {learning.open_rework && (
          <Button
            type="button"
            variant="outline-primary"
            size="sm"
            disabled={blocked}
            onClick={() => onReworkTimeEnd?.()}
            data-testid="learning-rework-stop"
          >
            Stop rework time ·
            {' '}
            {formatMmSs(reworkSeconds)}
          </Button>
        )}
        {showStartRework && (
          <Button
            type="button"
            variant="outline-primary"
            size="sm"
            disabled={blocked}
            onClick={() => onReworkTimeStart?.()}
            data-testid="learning-rework-start"
          >
            Start rework time
          </Button>
        )}
      </div>
    </article>
  )
}
