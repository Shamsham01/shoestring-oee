import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { ROLES, hasAnyRole } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import ActualsStrip from '../dashboard/ActualsStrip'
import { DepartmentStrip, ZoneStrip } from '../dashboard/HierarchyCards'
import OverviewCharts from '../dashboard/OverviewCharts'
import WorkstationStrip from '../dashboard/WorkstationStrip'
import { PERIODS, entityKey, sameEntity } from '../dashboard/metrics'
import { formatWhen } from '../operator/words'
import '../dashboard/overview.css'

const REVIEWERS = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]

function keptSearch(params) {
  const next = new URLSearchParams()
  for (const key of ['period', 'start', 'end']) {
    const value = params.get(key)
    if (value) next.set(key, value)
  }
  return next
}

function withSearch(path, params) {
  const search = keptSearch(params).toString()
  return search ? `${path}?${search}` : path
}

export default function Dashboard() {
  const { user } = useAuth()
  const { departmentId, zoneId } = useParams()
  const [params, setParams] = useSearchParams()
  const period = PERIODS.some(([key]) => key === params.get('period'))
    ? params.get('period')
    : 'current_shift'
  const start = params.get('start') || ''
  const end = params.get('end') || ''
  const customReady = period !== 'custom' || (Boolean(start) && Boolean(end))
  const canReview = hasAnyRole(user, REVIEWERS)

  const overview = useQuery({
    queryKey: ['dashboard-overview', period, start, end, departmentId || '', zoneId || ''],
    queryFn: ({ signal }) => api.dashboardOverview({
      period,
      start: period === 'custom' ? start : '',
      end: period === 'custom' ? end : '',
      department: zoneId ? '' : (departmentId || ''),
      area: zoneId || '',
    }, signal),
    enabled: Boolean(user) && customReady,
    placeholderData: keepPreviousData,
    refetchInterval: () => (document.visibilityState === 'visible' ? 15_000 : false),
    refetchIntervalInBackground: false,
  })

  function setPeriod(next) {
    const search = new URLSearchParams(params)
    if (next === 'current_shift') search.delete('period')
    else search.set('period', next)
    if (next !== 'custom') {
      search.delete('start')
      search.delete('end')
    }
    setParams(search)
  }

  function setDate(name, value) {
    const search = new URLSearchParams(params)
    search.set('period', 'custom')
    if (value) search.set(name, value)
    else search.delete(name)
    setParams(search)
  }

  if (!user) return <Loading label="Checking your session" />

  const data = overview.data
  const department = (data?.departments || []).find((row) => sameEntity(row, departmentId))
  const zone = (data?.areas || []).find((row) => sameEntity(row, zoneId))
  const parent = zone
    ? (data?.departments || []).find((row) => (row.id || null) === (zone.department_id || null)
      || (zone.department_id == null && row.unassigned))
    : null
  const focus = zoneId ? zone : departmentId ? department : data?.site
  const kicker = zoneId ? 'Zone' : departmentId ? 'Department' : 'Site'
  const zones = (data?.areas || []).filter((row) => {
    if (!departmentId || zoneId) return true
    if (departmentId === 'none') return row.department_id == null
    return row.department_id === departmentId
  })
  const stations = (data?.workstations || []).filter((row) => {
    if (zoneId) return zoneId === 'none' ? !row.area_id : row.area_id === zoneId
    if (departmentId) {
      return departmentId === 'none' ? !row.department_id : row.department_id === departmentId
    }
    return true
  })
  const missing = data && ((departmentId && !department) || (zoneId && !zone))

  return (
    <div className="ov-page screen-fit" data-testid="screen-fit">
      <header className="ov-top">
        <div>
          {(departmentId || zoneId) && (
            <nav className="ov-crumbs" aria-label="Breadcrumb">
              <ol>
                <li><Link to={withSearch('/dashboard', params)}>Site</Link></li>
                {zone && parent ? (
                  <li>
                    <Link to={withSearch(`/dashboard/departments/${entityKey(parent)}`, params)}>
                      {parent.name}
                    </Link>
                  </li>
                ) : null}
                <li><span aria-current="page">{focus?.name || (departmentId ? 'Department' : 'Zone')}</span></li>
              </ol>
            </nav>
          )}
          <h1>Live overview</h1>
          <p className="ov-live">
            <span className="ov-live-dot" aria-hidden="true" />
            <span>Live</span>
            <time dateTime={data?.as_of || undefined}>
              {data?.as_of ? `Updated ${formatWhen(data.as_of)}` : 'Waiting for the latest figures'}
            </time>
          </p>
        </div>
        <div className="ov-controls">
          <fieldset>
            <legend>Period</legend>
            <div className="ov-switch">
              {PERIODS.map(([key, label]) => (
                <label key={key}>
                  <input
                    type="radio"
                    name="overview-period"
                    value={key}
                    checked={period === key}
                    onChange={() => setPeriod(key)}
                  />
                  {label}
                </label>
              ))}
            </div>
          </fieldset>
          {period === 'custom' && (
            <div className="ov-dates">
              <label>
                From
                <input type="date" value={start} onChange={(event) => setDate('start', event.target.value)} />
              </label>
              <label>
                To
                <input type="date" value={end} onChange={(event) => setDate('end', event.target.value)} />
              </label>
            </div>
          )}
          <button type="button" className="ov-refresh" onClick={() => overview.refetch()}>
            Refresh
          </button>
          {canReview && <Link className="ov-records" to="/dashboard/records">Review records</Link>}
        </div>
      </header>
      {period === 'custom' && !customReady && <p>Choose a start and end date.</p>}
      {overview.isPending && customReady && <Loading label="Loading the live overview" />}
      {overview.error && <ErrorAlert error={overview.error} onRetry={() => overview.refetch()} />}
      {missing && (
        <p role="status">
          That {zoneId ? 'zone' : 'department'} is not on this site.{' '}
          <Link to={withSearch('/dashboard', params)}>Back to the site</Link>
        </p>
      )}
      {data && !missing && (
        <>
          <ActualsStrip kicker={kicker} title={focus?.name || 'Site'} actuals={focus} />
          <div className="ov-fit-body" data-testid="overview-board">
            <div className="ov-fit-col">
              {!departmentId && !zoneId && (
                <DepartmentStrip
                  departments={data.departments || []}
                  hrefFor={(row) => withSearch(`/dashboard/departments/${entityKey(row)}`, params)}
                />
              )}
              {!zoneId && (
                <ZoneStrip
                  zones={zones}
                  departmentName={(row) => {
                    const match = (data.departments || []).find((item) => item.id && item.id === row.department_id)
                    if (match) return match.name
                    return row.department_id ? '' : 'Unassigned'
                  }}
                  hrefFor={(row) => withSearch(`/dashboard/zones/${entityKey(row)}`, params)}
                />
              )}
              <WorkstationStrip key={`${departmentId || 'site'}:${zoneId || 'all'}`} stations={stations} />
            </div>
            <div className="ov-fit-col">
              <OverviewCharts charts={data.charts} />
            </div>
          </div>
        </>
      )}
    </div>
  )
}
