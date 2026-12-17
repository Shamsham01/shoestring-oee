const API_ROOT = '/api/v1'
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export class ApiError extends Error {
  constructor(status, code, message, details = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

function readCookie(name) {
  const prefix = `${name}=`
  const match = document.cookie.split('; ').find((part) => part.startsWith(prefix))
  return match ? decodeURIComponent(match.slice(prefix.length)) : null
}

async function ensureCsrfCookie() {
  if (!readCookie('csrftoken')) {
    await request('/auth/csrf/')
  }
  return readCookie('csrftoken')
}

async function send(path, { method, body, signal, headers }) {
  try {
    return await fetch(`${API_ROOT}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
      signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check the connection and try again.')
  }
}

/** Fetch JSON from the API and normalise every failure to an ApiError. */
export function query(path, params = {}) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `${path}?${text}` : path
}

export async function request(path, { method = 'GET', body, signal, headers: extra } = {}) {
  const headers = { Accept: 'application/json', ...extra }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (!SAFE_METHODS.has(method)) {
    // Django rotates the token at login, so it is read fresh for every request.
    headers['X-CSRFToken'] = await ensureCsrfCookie()
  }

  const response = await send(path, { method, body, signal, headers })
  if (response.status === 204) return null

  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = data?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? `Request failed with status ${response.status}.`,
      error?.details ?? null,
    )
  }
  return data
}

/** Multipart upload. The browser sets the form boundary; do not set Content-Type. */
export async function postMultipart(path, fields, { signal } = {}) {
  const headers = { Accept: 'application/json', 'X-CSRFToken': await ensureCsrfCookie() }
  const body = new FormData()
  Object.entries(fields).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') body.append(key, value)
  })
  let response
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers,
      body,
      signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check the connection and try again.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = data?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? `Request failed with status ${response.status}.`,
      error?.details ?? null,
    )
  }
  return data
}

export async function uploadFile(path, file, { idempotencyKey, signal } = {}) {
  const headers = { Accept: 'application/json', 'X-CSRFToken': await ensureCsrfCookie() }
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey
  const body = new FormData()
  body.append('file', file)
  let response
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers,
      body,
      signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check the connection and try again.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = data?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? `Request failed with status ${response.status}.`,
      error?.details ?? null,
    )
  }
  return data
}

export const api = {
  /** Health returns a body for both 200 and 503, so it bypasses error mapping. */
  async health(signal) {
    const response = await send('/health/', { method: 'GET', signal, headers: { Accept: 'application/json' } })
    const data = await response.json().catch(() => null)
    if (!data) throw new ApiError(response.status, 'http_error', 'The server returned an unexpected response.')
    return data
  },
  me: (signal) => request('/auth/me/', { signal }),
  login: (username, password) => request('/auth/login/', { method: 'POST', body: { username, password } }),
  logout: () => request('/auth/logout/', { method: 'POST' }),
  systemStatus: (signal) => request('/system/status/', { signal }),
  stations: (params, signal) => request(query('/stations/', params), { signal }),
  station: (id, signal) => request(`/stations/${id}/`, { signal }),
  operatorCellDirectory: (signal) => request('/cells/operator-directory/', { signal }),
  postCellChat: (id, { body, image }) => {
    const path = `/cells/${encodeURIComponent(id)}/chat/`
    return image ? postMultipart(path, { body, image }) : request(path, { method: 'POST', body: { body } })
  },
  operatorCellCockpit: (id, signal) => request(`/cells/${encodeURIComponent(id)}/cockpit/`, { signal }),
  pullQueue: (id, signal) => request(`/workstations/${id}/pull-queue/`, { signal }),
  pullOrder: (id, orderId, idempotencyKey) => request(`/workstations/${id}/pull/`, {
    method: 'POST', body: { order_id: orderId }, headers: { 'Idempotency-Key': idempotencyKey },
  }),
  scanCellSchedule: (id, scan, plannedQuantity, operationId, idempotencyKey) => request(`/cells/${id}/schedule/scan/`, {
    method: 'POST', headers: { 'Idempotency-Key': idempotencyKey },
    body: { scan, planned_quantity: plannedQuantity, ...(operationId && { operation_id: operationId }) },
  }),
  workstationChat: (id, signal) => request(`/workstations/${id}/chat/`, { signal }),
  postWorkstationChat: (id, { body, jobId, image }, signal) => {
    if (image) {
      return postMultipart(`/workstations/${id}/chat/`, {
        body: body || '',
        job_id: jobId,
        image,
      }, { signal })
    }
    return request(`/workstations/${id}/chat/`, {
      method: 'POST',
      body: { body, job_id: jobId },
      signal,
    })
  },
  chatMentionable: (id, q, signal) => request(query(`/workstations/${id}/chat/mentionable/`, { q: q || '' }), { signal }),
  departments: (params, signal) => request(query('/departments/', params), { signal }),
  areas: (params, signal) => request(query('/areas/', params), { signal }),
  createDepartment: (body) => request('/departments/', { method: 'POST', body }),
  updateDepartment: (id, body) => request(`/departments/${id}/`, { method: 'PATCH', body }),
  createArea: (body) => request('/areas/', { method: 'POST', body }),
  updateArea: (id, body) => request(`/areas/${id}/`, { method: 'PATCH', body }),
  organisationTree: (params, signal) => request(query('/organisation/tree/', params), { signal }),
  productionCells: (params, signal) => request(query('/cells/', params), { signal }),
  createProductionCell: (body) => request('/cells/', { method: 'POST', body }),
  updateProductionCell: (id, body) => request(`/cells/${id}/`, { method: 'PATCH', body }),
  deleteProductionCell: (id) => request(`/cells/${id}/`, { method: 'DELETE' }),
  appendCellWorkstation: (id, body) => request(`/cells/${id}/workstations/`, { method: 'POST', body }),
  removeWorkstationFromCell: (cellId, stationId) => request(
    `/cells/${cellId}/workstations/${stationId}/`, { method: 'DELETE' }),
  reorderCellWorkstations: (id, station_ids) => request(`/cells/${id}/workstation-order/`, {
    method: 'POST', body: { station_ids },
  }),
  deleteOrganisationWorkstation: (id) => request(`/organisation/workstations/${id}/`, { method: 'DELETE' }),
  createOrganisationWorkstation: (body) => request('/organisation/workstations/', {
    method: 'POST', body,
  }),
  updateOrganisationWorkstation: (id, body) => request(`/organisation/workstations/${id}/`, {
    method: 'PATCH', body,
  }),
  jobs: (params, signal) => request(query('/jobs/', params), { signal }),
  job: (id, signal) => request(`/jobs/${id}/`, { signal }),
  jobByCode: (code, signal) => request(query('/jobs/lookup/', { code }), { signal }),
  scan: (code, station, signal) => request(query('/jobs/scan/', { code, station }), { signal }),
  createFromScan: (body) => request('/jobs/from-scan/', { method: 'POST', body }),
  currentSchedule: (workstation, signal) => request(
    query('/schedules/current/', { workstation }), { signal }),
  addScheduleEntry: (workstation, job) => request('/schedules/entries/', {
    method: 'POST', body: { workstation, job },
  }),
  scheduleFromScan: (body) => request('/schedules/from-scan/', { method: 'POST', body }),
  reorderSchedule: (workstation, entries) => request('/schedules/reorder/', {
    method: 'POST', body: { workstation, entries },
  }),
  removeScheduleEntry: (id) => request(`/schedules/entries/${id}/`, { method: 'DELETE' }),
  events: (id, signal) => request(query(`/jobs/${id}/events/`, { page_size: 50 }), { signal }),
  jobTime: (id, signal) => request(`/jobs/${id}/time/`, { signal }),
  interruptions: (params, signal) => request(query('/interruptions/', params), { signal }),
  interruptionSummary: (params, signal) => request(query('/interruptions/summary/', params), { signal }),
  reasons: (signal) => request(query('/reason-codes/', { kind: 'PAUSE', page_size: 100 }), { signal }),
  suspendReasons: (signal) => request(query('/reason-codes/', { kind: 'SUSPEND', page_size: 100 }), { signal }),
  products: (params, signal) => request(query('/products/', params), { signal }),
  catalogueImports: (signal) => request('/catalogue/imports/', { signal }),
  cataloguePreview: (file, signal) => uploadFile('/catalogue/import/preview/', file, { signal }),
  catalogueCommit: (file, idempotencyKey, signal) => uploadFile(
    '/catalogue/import/commit/', file, { idempotencyKey, signal }),
  operations: (params, signal) => request(query('/operations/', params), { signal }),
  jobQuality: (id, signal) => request(`/jobs/${id}/quality/`, { signal }),
  qualityEvents: (id, signal) => request(query(`/jobs/${id}/quality/events/`, { page_size: 50 }), { signal }),
  qualityReasons: (params, signal) => request(query('/quality/reasons/', { page_size: 100, ...params }), { signal }),
  qualitySummary: (params, signal) => request(query('/quality/summary/', params), { signal }),
  qualityPolicy: (signal) => request('/quality/policy/', { signal }),
  learningJob: (id, signal) => request(`/learning/jobs/${id}/`, { signal }),
  suggestedShift: (workstation, signal) => request(
    query('/participation/suggested-shift/', { workstation }), { signal }),
  participationCoverage: (workstation, signal) => request(
    query('/participation/coverage/', { workstation }), { signal }),
  startShift: (workstation, shift) => request('/participation/start/', {
    method: 'POST', body: { workstation, shift },
  }),
  joinJob: (job, workstation) => request('/participation/join/', {
    method: 'POST', body: { job, workstation },
  }),
  leaveJob: (job) => request('/participation/leave/', { method: 'POST', body: { job } }),
  endShift: () => request('/participation/end/', { method: 'POST', body: {} }),
  reconcileParticipationInterval: ({ interval_id, ended_at } = {}) => request(
    '/participation/reconcile/',
    { method: 'POST', body: { interval_id, ...(ended_at ? { ended_at } : {}) } },
  ),
  jobRunPerformance: (id, signal) => request(`/oee/jobs/${id}/`, { signal }),
  operatorPanel: (job, workstation, scope, signal) => request(
    query('/oee/operator-panel/', { job, workstation, scope }), { signal },
  ),
  workstationPeriodPerformance: (id, params, signal) => request(
    query(`/oee/workstations/${id}/`, params), { signal }),
  dashboardHome: (params, signal) => request(query('/dashboards/home/', params), { signal }),
  dashboardCharts: (params, signal) => request(query('/dashboards/charts/', params), { signal }),
  dashboardLive: (params, signal) => {
    if (params && typeof params === 'object' && typeof params.aborted === 'boolean') {
      return request('/dashboards/live/', { signal: params })
    }
    return request(query('/dashboards/live/', params || {}), { signal })
  },
  workstationToday: (workstation, signal) => request(
    `/oee/workstations/${workstation}/today/`, { signal },
  ),
  workstationTimeline: (workstation, date, signal) => request(
    query(`/oee/workstations/${workstation}/timeline/`, date ? { date } : {}), { signal },
  ),
  workstationDayJobs: (workstation, date, signal) => request(
    query(`/oee/workstations/${workstation}/jobs/`, date ? { date } : {}), { signal },
  ),
  notifications: (signal) => request('/notifications/', { signal }),
  readNotification: (id) => request(`/notifications/${id}/read/`, { method: 'POST' }),
  readAllNotifications: () => request('/notifications/read-all/', { method: 'POST' }),
  notificationAttention: (signal) => request('/notifications/attention/', { signal }),
  deferIdleGap: (workstation) => request('/production/idle-gap/defer/', {
    method: 'POST', body: { workstation },
  }),
  ownership: (signal) => request('/organisation/ownership/', { signal }),
  setDepartmentManager: (id, manager) => request(`/organisation/ownership/departments/${id}/`, {
    method: 'PATCH', body: { manager },
  }),
  setAreaSupervisors: (id, supervisors) => request(`/organisation/ownership/areas/${id}/`, {
    method: 'PATCH', body: { supervisors },
  }),
  unexplainedIdle: (params, signal) => request(query('/interruptions/unexplained/', params), { signal }),
  dashboardOverview: (params, signal) => request(query('/dashboards/overview/', params), { signal }),
  dashboardFilterOptions: (signal) => request('/dashboards/filter-options/', { signal }),
  manningOptions: (params, signal) => request(query('/manning/options/', params), { signal }),
  manningPlans: (params, signal) => request(query('/manning/plans/', params), { signal }),
  createManningPlan: (body) => request('/manning/plans/', { method: 'POST', body }),
  updateManningPlan: (id, body) => request(`/manning/plans/${id}/`, { method: 'PATCH', body }),
  deleteManningPlan: (id) => request(`/manning/plans/${id}/`, { method: 'DELETE' }),
  copyManningPlan: (body) => request('/manning/plans/copy/', { method: 'POST', body }),
  manningAssignments: (params, signal) => request(query('/manning/assignments/', params), { signal }),
  createManningAssignment: (body) => request('/manning/assignments/', { method: 'POST', body }),
  updateManningAssignment: (id, body) => request(`/manning/assignments/${id}/`, { method: 'PATCH', body }),
  deleteManningAssignment: (id) => request(`/manning/assignments/${id}/`, { method: 'DELETE' }),
  splitManningAssignment: (id, body) => request(`/manning/assignments/${id}/split/`, { method: 'POST', body }),
  manningLive: (params, signal) => request(query('/manning/live/', params), { signal }),
  andonViews: (signal) => request('/andon-views/', { signal }),
  andonView: (id, signal) => request(`/andon-views/${id}/`, { signal }),
  andonViewBySlug: (slug, signal) => request(`/andon-views/slug/${slug}/`, { signal }),
  createAndonView: (body) => request('/andon-views/', { method: 'POST', body }),
  updateAndonView: (id, body) => request(`/andon-views/${id}/`, { method: 'PATCH', body }),
  deleteAndonView: (id) => request(`/andon-views/${id}/`, { method: 'DELETE' }),
  andonLive: (signal) => request('/andon-views/live/', { signal }),
  andonLiveView: (id, signal) => request(`/andon-views/${id}/live/`, { signal }),
  andonLiveSlug: (slug, signal) => request(`/andon-views/slug/${encodeURIComponent(slug)}/live/`, { signal }),
  labourReport: (params, signal) => request(query('/reporting/labour/', params), { signal }),
  labourExportPath: (params) => `${API_ROOT}${query('/reporting/labour/', {
    format: 'csv', ...params,
  })}`,
  exportPath: (dataset, params) => `${API_ROOT}${query(`/export/${dataset}/`, {
    format: 'csv', ...params,
  })}`,
  learningReview: (signal) => request('/learning/review/', { signal }),
  reviewObservation: (id, body, idempotencyKey) => request(
    `/learning/observations/${id}/review/`,
    { method: 'POST', body, headers: { 'Idempotency-Key': idempotencyKey } },
  ),
  approveProposal: (id, idempotencyKey) => request(
    `/learning/proposals/${id}/approve/`,
    { method: 'POST', body: {}, headers: { 'Idempotency-Key': idempotencyKey } },
  ),
  selectQualityPolicy: (code) => request('/quality/policy/', { method: 'POST', body: { code } }),
  orders: (params, signal) => request(query('/orders/', params), { signal }),
  order: (id, signal) => request(`/orders/${id}/`, { signal }),
  orderJobs: (id, signal) => request(`/orders/${id}/jobs/`, { signal }),
  createOrder: (body, idempotencyKey) => request('/orders/', {
    method: 'POST', body, headers: { 'Idempotency-Key': idempotencyKey },
  }),
  reviseOrderPlan: (id, body, idempotencyKey) => request(`/orders/${id}/planned-quantity/`, {
    method: 'POST', body, headers: { 'Idempotency-Key': idempotencyKey },
  }),
  splitJob: (id, body, idempotencyKey) => request(`/jobs/${id}/split/`, {
    method: 'POST', body, headers: { 'Idempotency-Key': idempotencyKey },
  }),
  scheduleImports: (signal) => request('/orders/schedule/imports/', { signal }),
  schedulePreview: (file, signal) => uploadFile('/orders/schedule/import/preview/', file, { signal }),
  scheduleCommit: (file, idempotencyKey, signal) => uploadFile(
    '/orders/schedule/import/commit/', file, { idempotencyKey, signal }),
  calendarShifts: (signal) => request('/calendar/shifts/', { signal }),
  createCalendarShift: (body) => request('/calendar/shifts/', { method: 'POST', body }),
  patchCalendarShift: (id, body) => request(`/calendar/shifts/${id}/`, { method: 'PATCH', body }),
  deleteCalendarShift: (id) => request(`/calendar/shifts/${id}/`, { method: 'DELETE' }),
  calendarAssignments: (signal) => request('/calendar/assignments/', { signal }),
  createCalendarAssignment: (body) => request('/calendar/assignments/', { method: 'POST', body }),
  deleteCalendarAssignment: (id) => request(`/calendar/assignments/${id}/`, { method: 'DELETE' }),
  calendarBreaks: (signal) => request('/calendar/breaks/', { signal }),
  createCalendarBreak: (body) => request('/calendar/breaks/', { method: 'POST', body }),
  deleteCalendarBreak: (id) => request(`/calendar/breaks/${id}/`, { method: 'DELETE' }),
  calendarHolidays: (signal) => request('/calendar/holidays/', { signal }),
  createCalendarHoliday: (body) => request('/calendar/holidays/', { method: 'POST', body }),
  deleteCalendarHoliday: (id) => request(`/calendar/holidays/${id}/`, { method: 'DELETE' }),
  calendarExceptions: (signal) => request('/calendar/exceptions/', { signal }),
  createCalendarException: (body) => request('/calendar/exceptions/', { method: 'POST', body }),
  deleteCalendarException: (id) => request(`/calendar/exceptions/${id}/`, { method: 'DELETE' }),
  calendarPlanned: (params, signal) => request(query('/calendar/planned/', params), { signal }),
  /** Send one stored command. The key and body, including occurred_at, are the caller's. */
  command: (command, signal) => request(command.path, {
    method: 'POST',
    body: command.body,
    signal,
    headers: { 'Idempotency-Key': command.key },
  }),
}

export function pageRows(page) {
  if (Array.isArray(page)) return page
  return page?.results ?? []
}
