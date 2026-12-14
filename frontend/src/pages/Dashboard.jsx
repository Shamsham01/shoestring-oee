import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { ROLES, hasAnyRole } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import ActualsStrip from '../dashboard/ActualsStrip'
import FilterBar from '../dashboard/FilterBar'
import { DepartmentStrip, ZoneStrip } from '../dashboard/HierarchyCards'
import OverviewCharts from '../dashboard/OverviewCharts'
import WorkstationStrip from '../dashboard/WorkstationStrip'
import { PERIODS, entityKey, sameEntity } from '../dashboard/metrics'
import { formatWhen } from '../operator/words'
import '../dashboard/overview.css'

const REVIEWERS = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]

const FILTER_KEYS = [
  'period', 'start', 'end', 'product_id', 'product_family_id', 'operation_id', 'zones',
]

function parseZoneTokens(value) {
  if (!value) return []
  const seen = new Set()
  const tokens = []
  for (const part of value.split(',')) {
    const token = part.trim()
    if (!token || seen.has(token)) continue
    seen.add(token)
    tokens.push(token)
  }
  return tokens
}

function matchesZone(row, tokens) {
  if (!tokens.length) return true
  if (row.unassigned || !row.id) return tokens.includes('none')
  return tokens.includes(String(row.id))
}

function stationMatchesZone(row, tokens) {
  if (!tokens.length) return true
  if (!row.area_id) return tokens.includes('none')
  return tokens.includes(String(row.area_id))
}

function keptSearch(params) {
  const next = new URLSearchParams()
  for (const key of FILTER_KEYS) {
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
  const start = params.get('start') || ''
  const end = params.get('end') || ''
  const asked = params.get('period')
  const period = asked === 'custom' || start || end
    ? 'custom'
    : (PERIODS.some(([key]) => key === asked) ? asked : 'current_shift')
  const familyId = params.get('product_family_id') || ''
  const productId = params.get('product_id') || ''
  const operationId = params.get('operation_id') || ''
  const zoneTokens = parseZoneTokens(params.get('zones'))
  const zonesQuery = zoneTokens.join(',')
  const [filtersOpen, setFiltersOpen] = useState(true)
  const customReady = period !== 'custom' || (Boolean(start) && Boolean(end))
  const canReview = hasAnyRole(user, REVIEWERS)

  const overview = useQuery({
    queryKey: [
      'dashboard-overview', period, start, end, departmentId || '', zoneId || '',
      familyId, productId, operationId, zonesQuery,
    ],
    queryFn: ({ signal }) => api.dashboardOverview({
      period,
      start: period === 'custom' ? start : '',
      end: period === 'custom' ? end : '',
      product_id: productId,
      product_family_id: familyId,
      operation_id: operationId,
      department: zoneId ? '' : (departmentId || ''),
      area: zoneId || '',
      zones: zonesQuery,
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

  function applyFilters(updates) {
    const search = new URLSearchParams(params)
    for (const [key, value] of Object.entries(updates)) {
      if (value) search.set(key, value)
      else search.delete(key)
    }
    setParams(search)
  }

  function clearFilter(key) {
    const search = new URLSearchParams(params)
    if (key === 'period') {
      search.delete('period')
      search.delete('start')
      search.delete('end')
    } else {
      search.delete(key)
      if ((key === 'start' || key === 'end') && !search.get('start') && !search.get('end')) {
        search.delete('period')
      }
    }
    setParams(search)
  }

  function resetFilters() {
    setParams(new URLSearchParams())
  }

  function setZones(tokens) {
    const search = new URLSearchParams(params)
    const unique = []
    const seen = new Set()
    for (const token of tokens) {
      if (!token || seen.has(token)) continue
      seen.add(token)
      unique.push(token)
    }
    unique.sort()
    if (unique.length) search.set('zones', unique.join(','))
    else search.delete('zones')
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
    if (!matchesZone(row, zoneTokens)) return false
    if (!departmentId || zoneId) return true
    if (departmentId === 'none') return row.department_id == null
    return row.department_id === departmentId
  })
  const stations = (data?.workstations || []).filter((row) => {
    if (!stationMatchesZone(row, zoneTokens)) return false
    if (zoneId) return zoneId === 'none' ? !row.area_id : row.area_id === zoneId
    if (departmentId) {
      return departmentId === 'none' ? !row.department_id : row.department_id === departmentId
    }
    return true
  })
  const zoneChoices = (data?.zone_choices || []).filter((choice) => {
    if (!departmentId || zoneId) return true
    if (choice.unassigned) return departmentId === 'none'
    if (departmentId === 'none') return choice.department_id == null
    return String(choice.department_id) === String(departmentId)
  })
  const departments = (data?.departments || []).filter((row) => {
    if (!zoneTokens.length) return true
    return stations.some((station) => (
      row.unassigned ? !station.department_id : station.department_id === row.id
    ))
  })
  const missing = data && ((departmentId && !department) || (zoneId && !zone))

  return (
    <div className="ov-page screen-fit" data-testid="screen-fit">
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
      <header className="ss-page-head">
        <div className="ss-page-head-title">
          <h1>Live overview</h1>
          <p className="ss-page-live">
            <span className="ov-live-dot" aria-hidden="true" />
            <span>Live</span>
            <time dateTime={data?.as_of || undefined}>
              {data?.as_of ? `· Updated ${formatWhen(data.as_of)}` : '· Waiting for the latest figures'}
            </time>
          </p>
        </div>
        <div className="ss-page-head-actions">
          <button
            type="button"
            aria-expanded={filtersOpen}
            aria-controls="overview-filters"
            aria-label={filtersOpen ? 'Hide filters' : 'Show filters'}
            onClick={() => setFiltersOpen((current) => !current)}
          >
            Filters
            <span aria-hidden="true">{filtersOpen ? ' ▴' : ' ▾'}</span>
          </button>
          <button type="button" aria-label="Reset filters" onClick={resetFilters}>Reset</button>
          <a href={api.exportPath('home', {
            period,
            start: period === 'custom' ? start : '',
            end: period === 'custom' ? end : '',
            product_id: productId,
            product_family_id: familyId,
            operation_id: operationId,
            zones: zonesQuery,
          })} download>
            Download CSV
          </a>
          <button type="button" onClick={() => overview.refetch()}>Refresh</button>
          {canReview && <Link to="/dashboard/records">Review records</Link>}
        </div>
      </header>
      <FilterBar
        idPrefix="overview"
        periodName="overview-period"
        periods={PERIODS}
        period={period}
        defaultPeriod="current_shift"
        start={start}
        end={end}
        familyId={familyId}
        productId={productId}
        operationId={operationId}
        onPeriod={setPeriod}
        onDate={setDate}
        onChange={applyFilters}
        onReset={resetFilters}
        onClear={clearFilter}
        open={filtersOpen}
        onOpenChange={setFiltersOpen}
        showTools={false}
      />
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
                  departments={departments}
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
              <WorkstationStrip
                key={`${departmentId || 'site'}:${zoneId || 'all'}`}
                stations={stations}
                zones={zoneTokens}
                zoneChoices={zoneChoices}
                onZones={setZones}
              />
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
