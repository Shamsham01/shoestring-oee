/** Target Learning progress. It shows a count, not a performance figure. */
export default function LearningStatus({ learning }) {
  if (!learning) return null
  const valid = Number(learning.valid_observations) || 0
  const minimum = Math.max(1, Number(learning.min_observations) || 1)
  const shown = Math.min(valid, minimum)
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
    </section>
  )
}
