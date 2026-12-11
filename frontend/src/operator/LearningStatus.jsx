const STAFFING = {
  ONE: 'Staffing: one operator.',
  TWO_OR_MORE: 'Staffing: two or more operators.',
  UNSTAFFED: 'No operator is on this job, so a new observation is not counted yet.',
  UNSTAFFED_HINT: 'Use Start my shift in the Shift panel, then join this job.',
}

/** Target Learning progress. It shows a count, not a performance figure. */
export default function LearningStatus({ learning }) {
  if (!learning) return null
  const valid = Number(learning.valid_observations) || 0
  const minimum = Math.max(1, Number(learning.min_observations) || 1)
  const shown = Math.min(valid, minimum)
  const unstaffed = learning.staffing_arrangement === 'UNSTAFFED'
  const staffing = unstaffed ? STAFFING.UNSTAFFED : (STAFFING[learning.staffing_arrangement] || '')
  return (
    <section className="op-learning" aria-labelledby="learning-heading">
      <h3 id="learning-heading">Target Learning</h3>
      {learning.learning_mode && <p className="op-learning-mode">Learning mode</p>}
      <p id="learning-count">{valid} of {minimum} valid observations</p>
      <progress
        max={minimum}
        value={shown}
        aria-labelledby="learning-heading"
        aria-describedby="learning-count"
      />
      {staffing && <p className="op-learning-staffing">{staffing}</p>}
      {unstaffed && <p className="op-learning-staffing">{STAFFING.UNSTAFFED_HINT}</p>}
    </section>
  )
}
