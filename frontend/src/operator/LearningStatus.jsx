import { learningStaffingText } from './learningLabels'

/** Target Learning progress. It shows a count, not a performance figure. */
export default function LearningStatus({ learning }) {
  if (!learning) return null
  const valid = Number(learning.valid_observations) || 0
  const minimum = Math.max(1, Number(learning.min_observations) || 1)
  const shown = Math.min(valid, minimum)
  const staffing = learningStaffingText(learning.staffing_arrangement)
  const learningMode = learning.learning_mode !== false
  if (!learningMode) return null
  const autoNote = (
    <p className="op-learning-auto">
      When this target reaches {minimum} valid observations, the learned standard activates
      automatically and True OEE, Performance, and ETA at standard appear here.
    </p>
  )
  return (
    <section className="op-learning" aria-labelledby="learning-heading">
      <h3 id="learning-heading">Target Learning</h3>
      <p className="op-learning-mode">Learning mode</p>
      <p id="learning-count">{valid} of {minimum} valid observations</p>
      <progress
        max={minimum}
        value={shown}
        aria-labelledby="learning-heading"
        aria-describedby="learning-count"
      />
      {autoNote}
      {staffing && <p className="op-learning-staffing">{staffing}</p>}
    </section>
  )
}
