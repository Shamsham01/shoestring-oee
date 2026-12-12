const STAFFING = {
  ONE: 'Staffing: one operator.',
  TWO_OR_MORE: 'Staffing: two or more operators.',
  UNSTAFFED: 'No operator is on this job, so new observations are not counted yet.',
  UNSTAFFED_HINT: 'Join the shift on this job so observations can count.',
}

export const EXCLUSION_LABELS = {
  staffing_unknown: 'no operator joined',
  no_productive_time: 'outside shift calendar or no productive time',
  contains_rework_time: 'rework time in window',
  unassigned_downtime: 'unassigned downtime',
  below_min_quantity: 'below minimum quantity',
  multi_unit_entry: 'multi-unit entry on single-unit job',
  mixed_staffing: 'mixed staffing in one confirmation',
  uncertain_participation: 'uncertain participation',
  concurrent_jobs: 'concurrent jobs',
  outlier_fast: 'unusually fast cycle',
  outlier_slow: 'unusually slow cycle',
}

export function learningStaffingText(arrangement) {
  if (arrangement === 'UNSTAFFED') {
    return `${STAFFING.UNSTAFFED} ${STAFFING.UNSTAFFED_HINT}`
  }
  return STAFFING[arrangement] || ''
}

function labelForFlag(flag) {
  return EXCLUSION_LABELS[flag] || flag.replace(/_/g, ' ')
}

export function exclusionSummaryText(learning) {
  const excluded = Number(learning.excluded_observations)
  if (!Number.isFinite(excluded) || excluded < 1) return ''
  const flags = learning.latest_exclusion_flags || []
  const primary = flags.slice(0, 2).map(labelForFlag)
  if (primary.length) {
    return `${excluded} observation${excluded === 1 ? '' : 's'} excluded: ${primary.join('; ')}`
  }
  const counts = learning.exclusion_flag_counts
  if (counts && typeof counts === 'object') {
    const parts = Object.keys(counts).slice(0, 2).map((flag) => labelForFlag(flag))
    if (parts.length) {
      return `${excluded} observation${excluded === 1 ? '' : 's'} excluded: ${parts.join('; ')}`
    }
  }
  return `${excluded} recent observation${excluded === 1 ? '' : 's'} excluded from learning`
}