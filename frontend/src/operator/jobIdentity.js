const GENERATED_REFERENCE = /^(?:(?=[a-f0-9]{32}$)(?=[a-f0-9]*[a-f])[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|P-\d+-[a-f0-9]{32}|CELL-[a-f0-9]{20}|scan-[a-f0-9]{32}(?:-\d+)?)$/i

/** Display only references a person can recognise; IDs still travel in API calls. */
export function readableReference(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  return text && !GENERATED_REFERENCE.test(text) ? text : ''
}

export function itemIdentity(row, fallback = 'this job') {
  const code = row?.product_code?.trim()
  const name = (row?.product_name || row?.product_description)?.trim()
  return [...new Set([code, name].filter(Boolean))].join(' · ')
    || readableReference(row?.job_number) || readableReference(row?.order_number) || fallback
}

export function identityDetails(row, stepSequence = row?.step_sequence) {
  const job = readableReference(row?.job_number)
  const order = readableReference(row?.order_number)
  const step = Number(stepSequence) > 0 ? `Step ${stepSequence}` : ''
  return [step, job ? `Job ${job}` : order ? `Order ${order}` : ''].filter(Boolean).join(' · ')
}

function coveredJob(coverageJob, selectedJob) {
  const sameJob = coverageJob?.id && coverageJob.id === selectedJob?.id
  return sameJob ? {
    ...selectedJob,
    ...coverageJob,
    product_code: coverageJob.product_code || selectedJob.product_code,
    product_name: coverageJob.product_name || selectedJob.product_name,
  } : coverageJob || selectedJob
}

export function coverageJobLabel(coverageJob, selectedJob) {
  return itemIdentity(coveredJob(coverageJob, selectedJob))
}

export function coverageJobReference(coverageJob, selectedJob) {
  const row = coveredJob(coverageJob, selectedJob)
  return readableReference(row?.job_number) || readableReference(row?.order_number)
}
