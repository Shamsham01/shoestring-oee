import { quantityWithUnit } from './uom'

function goodFromQualityAccount(quality, processed) {
  if (!quality || !Number.isInteger(processed) || processed < 1) return null
  if (Number.isInteger(quality.processed) && quality.processed !== processed) return null
  if (Number.isInteger(quality.final_accepted)) return quality.final_accepted
  if (Number.isInteger(quality.final_good)) return quality.final_good
  const explicit = (quality.first_pass_good || 0) + (quality.rework_accepted || 0)
  if (quality.first_pass_good != null || quality.rework_accepted != null) {
    return explicit
  }
  const scrap = (quality.first_pass_scrap || 0) + (quality.rework_scrap || 0) + (quality.scrap || 0)
  if (Number.isInteger(quality.processed)) {
    return Math.max(0, quality.processed - scrap)
  }
  return null
}

/** Good parts that count toward completing the work order (scrap does not). */
export function jobOrderGood(job, quality, bars, progress) {
  const fromProgress = progress != null && Number.isInteger(Number(progress.done))
    ? Math.max(0, Number(progress.done))
    : null
  const fromJob = job != null && Number.isInteger(job.good_total) ? job.good_total : null
  if (fromProgress != null && fromJob != null) {
    return Math.max(fromProgress, fromJob)
  }
  if (fromProgress != null) return fromProgress
  if (fromJob != null) return fromJob
  const processed = Number(job?.processed_total)
  const fromBars = bars?.quality?.good
  if (Number.isInteger(fromBars) && (!Number.isInteger(processed) || fromBars <= processed)) {
    return fromBars
  }
  const fromQuality = goodFromQualityAccount(quality, processed)
  if (fromQuality != null) return fromQuality
  return Number.isInteger(processed) ? processed : 0
}

export function jobPlannedQuantity(job, progress) {
  const current = Number(job?.current_planned_quantity)
  const baseline = Number(job?.planned_quantity)
  const fromJob = Number.isInteger(current) ? current : baseline
  if (Number.isInteger(fromJob)) {
    return Math.max(0, fromJob)
  }
  if (progress != null && Number.isFinite(Number(progress.planned))) {
    return Math.max(0, Number(progress.planned) || 0)
  }
  return 0
}

export function remainingGoodParts(job, quality, bars, progress) {
  const planned = jobPlannedQuantity(job, progress)
  const good = jobOrderGood(job, quality, bars, progress)
  const derived = Math.max(0, planned - good)
  if (progress != null && Number.isFinite(Number(progress.remaining))) {
    const fromProgress = Math.max(0, Number(progress.remaining) || 0)
    const fromJob = job != null && Number.isInteger(job.good_total) ? job.good_total : null
    const fromPanel = progress != null && Number.isInteger(Number(progress.done))
      ? Number(progress.done) : null
    if (fromJob != null && fromPanel != null && fromJob > fromPanel) {
      return derived
    }
    return fromProgress
  }
  return derived
}

export function jobProgressPercent(good, planned) {
  if (!planned || planned <= 0 || !Number.isFinite(good)) return 0
  return Math.round((good / planned) * 1000) / 10
}

export function jobProgressLabel(job, good, planned, unit) {
  const uom = unit || job?.product_unit_of_measure || 'pcs'
  return `${quantityWithUnit(good, uom)} / ${quantityWithUnit(planned, uom)}`
}