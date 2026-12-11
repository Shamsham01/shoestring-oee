export function clampPct(value) {
  if (!Number.isFinite(value)) return null
  return Math.min(100, Math.max(0, value))
}

/** Race positions: actual = output %; standard = elapsed standard productive time vs total. */
export function computeRaceMetrics(result) {
  const progress = result?.progress || {}
  const planned = Math.max(0, Number(progress.planned) || 0)
  const done = Math.max(0, Number(progress.done) || 0)
  const remaining = Math.max(0, planned - done)

  let actualPct = null
  if (planned > 0) {
    actualPct = done >= planned ? 100 : clampPct((done / planned) * 100)
  }

  const stdEta = result?.eta_at_standard
  const learning = Boolean(
    stdEta && !stdEta.available
    && (stdEta.reason === 'learning' || stdEta.reason === 'no_approved_standard'),
  )
  const standardAvailable = Boolean(stdEta?.available && planned > 0)

  let productiveElapsedSec = null
  const paceEta = result?.eta_at_current_pace
  const paceRemSec = Number(paceEta?.remaining_productive_seconds)
  if (paceEta?.available && Number.isFinite(paceRemSec) && remaining > 0 && done > 0) {
    productiveElapsedSec = (paceRemSec * done) / remaining
  } else if (result.performance?.available && Number.isFinite(result.performance.operating_minutes)) {
    productiveElapsedSec = result.performance.operating_minutes * 60
  } else if (done <= 0) {
    productiveElapsedSec = 0
  }

  let standardPct = null
  if (standardAvailable) {
    const remSec = Number(stdEta.remaining_productive_seconds)
    const idealMin = result.performance?.ideal_minutes
    let standardBudgetDoneSec = null
    if (result.performance?.available && Number.isFinite(idealMin)) {
      standardBudgetDoneSec = idealMin * 60
    } else if (Number.isFinite(remSec) && remSec >= 0 && remaining > 0 && done > 0) {
      standardBudgetDoneSec = (remSec * done) / remaining
    } else if (done <= 0) {
      standardBudgetDoneSec = 0
    }
    const totalStdSec = Number.isFinite(standardBudgetDoneSec) && Number.isFinite(remSec)
      ? standardBudgetDoneSec + remSec
      : null
    if (
      Number.isFinite(totalStdSec) && totalStdSec > 0
      && Number.isFinite(productiveElapsedSec)
    ) {
      standardPct = clampPct((productiveElapsedSec / totalStdSec) * 100)
    }
  }

  let deltaLabel = null
  let deltaMinutes = null
  if (stdEta?.available && paceEta?.available && stdEta.finish_at && paceEta.finish_at) {
    const stdT = new Date(stdEta.finish_at).getTime()
    const paceT = new Date(paceEta.finish_at).getTime()
    if (Number.isFinite(stdT) && Number.isFinite(paceT)) {
      deltaMinutes = Math.round((paceT - stdT) / 60_000)
      const aheadMin = Math.abs(deltaMinutes)
      if (deltaMinutes < 0) {
        deltaLabel = aheadMin === 0 ? 'On pace' : `Ahead by ${aheadMin} min`
      } else if (deltaMinutes === 0) {
        deltaLabel = 'On pace'
      } else {
        deltaLabel = `Behind by ${aheadMin} min`
      }
    }
  }

  let status = 'unknown'
  if (actualPct != null && standardPct != null) {
    const diff = actualPct - standardPct
    if (diff > 0.5) status = 'ahead'
    else if (diff < -0.5) status = 'behind'
    else status = 'on-pace'
    if (!deltaLabel) {
      if (status === 'ahead') deltaLabel = 'Ahead'
      else if (status === 'behind') deltaLabel = 'Behind'
      else deltaLabel = 'On pace'
    }
  } else if (learning || !standardAvailable) {
    status = 'no-standard'
  }

  return {
    planned,
    done,
    actualPct,
    standardPct,
    standardAvailable,
    learning,
    status,
    deltaLabel,
    deltaMinutes,
    stdEta,
    paceEta,
  }
}

export function formatRacePct(pct) {
  if (pct == null || !Number.isFinite(pct)) return '—'
  const rounded = Math.round(pct * 10) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}