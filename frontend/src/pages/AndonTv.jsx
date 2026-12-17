import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { FocusCarousel, GridOnly, SummaryAndGrid } from '../andon/AndonLayouts'
import { DemoPages, LossTicker } from '../andon/AndonDemo'
import ViewBuilder from '../andon/ViewBuilder'
import { andonViewPath } from '../andon/paths'
import ManningLiveBoard, { ManningCarouselSettings } from '../andon/ManningLiveBoard'
import { manningAreas, scopeValues } from '../manning/board'
import '../andon/andon.css'
import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { AREA_ROLES, hasAnyRole } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import Wordmark from '../components/Wordmark'

const QUICK_ID = '__quick__'
const MANNING_ID = '__manning__'

export function scopeSubtitle(view, live) {
  if (live?.view?.scope_label) return live.view.scope_label
  if (!view) return 'Whole site'
  if (view.scope_type === 'DEPARTMENT' && view.department) {
    return 'Department: ' + view.department.name
  }
  if (view.scope_type === 'ZONE' && view.zone) return 'Zone: ' + view.zone.name
  if (view.scope_type === 'WORKSTATIONS') return 'Selected workstations'
  if (view.scope_type === 'SELECTION') {
    const parts = []
    const departments = view.scope_departments || []
    const zones = view.scope_zones || []
    if (departments.length) {
      parts.push((departments.length === 1 ? 'Department: ' : 'Departments: ')
        + departments.map((row) => row.name).join(', '))
    }
    if (zones.length) {
      parts.push((zones.length === 1 ? 'Zone: ' : 'Zones: ')
        + zones.map((row) => row.name).join(', '))
    }
    return parts.join(' · ') || 'Departments and zones'
  }
  return 'Whole site'
}

function formatClock(now, zone) {
  try {
    return new Intl.DateTimeFormat(undefined, {
      hour: 'numeric', minute: '2-digit', second: '2-digit',
      timeZone: zone || undefined,
    }).format(now)
  } catch {
    return now.toLocaleTimeString()
  }
}

export default function AndonTv({ manning = false }) {
  const { user } = useAuth()
  const { slug } = useParams()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const canWrite = hasAnyRole(user, AREA_ROLES.production)
  const kioskParam = params.get('kiosk') === '1'
  const [kiosk, setKiosk] = useState(kioskParam)
  const [toolbarVisible, setToolbarVisible] = useState(true)
  const [builderOpen, setBuilderOpen] = useState(false)
  const [editView, setEditView] = useState(null)
  const [viewsOpen, setViewsOpen] = useState(false)
  const [clockNow, setClockNow] = useState(() => new Date())
  const hideTimer = useRef(null)
  useEffect(() => {
    setKiosk(kioskParam)
  }, [kioskParam])
  useEffect(() => {
    const id = window.setInterval(() => setClockNow(new Date()), 1000)
    return () => window.clearInterval(id)
  }, [])
  const showToolbar = useCallback(() => {
    setToolbarVisible(true)
    if (hideTimer.current) window.clearTimeout(hideTimer.current)
    if (kiosk) {
      hideTimer.current = window.setTimeout(() => setToolbarVisible(false), 4000)
    }
  }, [kiosk])
  useEffect(() => {
    if (!kiosk) {
      setToolbarVisible(true)
      return undefined
    }
    showToolbar()
    function onMove() { showToolbar() }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('touchstart', onMove)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('touchstart', onMove)
      if (hideTimer.current) window.clearTimeout(hideTimer.current)
    }
  }, [kiosk, showToolbar])
  const views = useQuery({
    queryKey: ['andon-views'],
    queryFn: ({ signal }) => api.andonViews(signal),
    enabled: Boolean(user),
  })
  const selectedMeta = useMemo(() => {
    if (!slug) return { kind: 'quick' }
    return views.data?.find((row) => row.slug === slug) || { kind: 'slug', slug }
  }, [slug, views.data])
  const refreshSeconds = selectedMeta?.refresh_seconds
    || selectedMeta?.view?.refresh_seconds
    || 10
  const live = useQuery({
    queryKey: ['andon-live', slug || 'quick'],
    queryFn: ({ signal }) => {
      if (!slug) return api.andonLive(signal)
      return api.andonLiveSlug(slug, signal)
    },
    enabled: Boolean(user) && !manning,
    placeholderData: keepPreviousData,
    refetchInterval: () => (document.visibilityState === 'visible'
      ? Math.max(5, Number(refreshSeconds) || 10) * 1000
      : false),
  })
  const manningScope = scopeValues(params)
  const areaSelection = (params.get('areas') || '').split(',').filter(Boolean)
  const rotationParam = Number(params.get('rotate'))
  const manningRotate = Number.isFinite(rotationParam) && rotationParam >= 5
    ? Math.min(120, Math.round(rotationParam)) : 0
  function saveManningCarousel(selected, seconds, boardTheme) {
    const search = new URLSearchParams(params)
    if (seconds > 0) search.set('rotate', String(seconds))
    else search.delete('rotate')
    if (selected.length) search.set('areas', selected.join(','))
    else search.delete('areas')
    if (boardTheme === 'light') search.set('theme', 'light')
    else search.delete('theme')
    setParams(search, { replace: true })
  }
  const board = useQuery({
    queryKey: ['manning', 'live', manningScope],
    queryFn: ({ signal }) => api.manningLive(manningScope, signal),
    enabled: Boolean(user) && manning,
    refetchInterval: () => (document.visibilityState === 'visible' ? 10_000 : false),
  })
  const viewRecord = views.data?.find((row) => row.slug === slug)
  // Ignore a kept-previous payload that belongs to another view while switching.
  const liveView = live.data && (live.data.view?.slug || null) === (slug || null) ? live.data : null
  const layoutMode = viewRecord?.layout_mode
    || live.data?.view?.layout_mode
    || 'SUMMARY_AND_GRID'
  const displayOptions = viewRecord?.display_options
    || live.data?.view?.display_options
    || {}
  const theme = (manning ? (params.get('theme') === 'light' ? 'light' : 'dark')
    : viewRecord?.theme || live.data?.view?.theme) || 'dark'
  const rotateSeconds = viewRecord?.rotate_seconds ?? live.data?.view?.rotate_seconds ?? 15
  const activeQuery = manning ? board : live
  const secondsAgo = Math.max(0, Math.round((clockNow.getTime() - activeQuery.dataUpdatedAt) / 1000))
  function switchView(value) {
    const path = value === QUICK_ID ? '/tv' : value === MANNING_ID ? '/tv/manning' : andonViewPath(value)
    navigate(path + (kiosk ? '?kiosk=1' : ''))
  }
  function toggleKiosk() {
    const next = !kiosk
    setKiosk(next)
    const search = new URLSearchParams(params)
    if (next) search.set('kiosk', '1')
    else search.delete('kiosk')
    setParams(search, { replace: true })
  }
  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen?.().catch(() => {})
    } else {
      document.exitFullscreen?.().catch(() => {})
    }
  }
  const remove = useMutation({
    mutationFn: (id) => api.deleteAndonView(id),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['andon-views'] })
      navigate('/tv')
    },
  })
  if (!user) return <Loading label="Checking your session" />
  const screen = slug ? liveView : live.data
  const stationTiles = new Map((screen?.tiles || []).map((tile) => [tile.workstation.id, tile]))
  const tiles = screen?.locations?.map((location) => {
    if (location.kind === 'workstation') return stationTiles.get(location.id)
    if (!location.partial && location.total_workstations === 1) {
      const bench = stationTiles.get(location.benches[0]?.workstation.id)
      if (bench) return { ...bench, cellName: location.name, cellCode: location.code }
    }
    return location
  }).filter(Boolean) || screen?.tiles || []
  const summary = slug ? liveView?.summary : live.data?.summary
  const zone = manning ? board.data?.site?.time_zone : live.data?.shift?.time_zone
  const layoutProps = {
    tiles,
    summary,
    options: displayOptions,
    kiosk,
    rotateSeconds,
  }
  let body = null
  const noMatches = Boolean(liveView) && tiles.length === 0 && Boolean(slug)
  if (manning) {
    body = board.data ? <ManningLiveBoard board={board.data} clockNow={clockNow}
      key={`${JSON.stringify(manningScope)}:${areaSelection.join(',')}:${manningRotate}`}
      selection={areaSelection} rotate={manningRotate} kiosk={kiosk} /> : null
  } else if (noMatches) {
    body = (
      <div className="andon-empty" data-testid="andon-empty">
        <p>No active workstations in this view&apos;s scope.</p>
        <p className="andon-hint">Check the departments and zones chosen in Manage views.</p>
      </div>
    )
  } else if (displayOptions.rotate_tv_pages === true && liveView) {
    body = <DemoPages key={slug} {...layoutProps} live={liveView} />
  } else if (layoutMode === 'GRID') body = <GridOnly {...layoutProps} />
  else if (layoutMode === 'FOCUS_CAROUSEL') body = <FocusCarousel {...layoutProps} />
  else body = <SummaryAndGrid {...layoutProps} />
  const scopedBoard = Boolean(manningScope.department || manningScope.area || manningScope.workstation)
  const manningScopeText = scopedBoard ? board.data?.scope_label || 'Selected scope' : 'Whole site'
  const scopeText = manning
    ? [board.data?.site?.name, manningScopeText].filter(Boolean).join(' · ')
    : scopeSubtitle(viewRecord, liveView)
  const viewTitle = manning ? 'Manning board' : viewRecord?.name || liveView?.view?.name || 'All site (quick)'
  const shiftName = manning ? (board.data?.shift?.name || 'Whole day') : 'Shift live'
  const locations = manning ? (board.data?.stations?.length || 0) : tiles.length
  return (
    <div className={`andon-shell theme-${theme}${kiosk ? ' is-kiosk' : ''}`} data-testid="andon-tv">
      <header
        className={`andon-toolbar${toolbarVisible ? '' : ' is-hidden'}`}
        data-testid="andon-toolbar"
      >
        <div className="andon-toolbar-lead">
          {!kiosk && <Wordmark />}
          <label className="andon-switcher">
            <span className="visually-hidden">View</span>
            <select
              data-testid="andon-view-switcher"
              value={manning ? MANNING_ID : slug || QUICK_ID}
              onChange={(e) => switchView(e.target.value)}
            >
              <option value={QUICK_ID}>All site (quick)</option>
              <option value={MANNING_ID}>Manning board</option>
              {(views.data || []).map((row) => (
                <option key={row.id} value={row.slug}>{row.name}</option>
              ))}
            </select>
          </label>
          {!kiosk && <p className="andon-scope" data-testid="andon-scope">{scopeText}</p>}
        </div>
        <div className="andon-toolbar-meta">
          <span className="andon-shift-pill">{shiftName}</span>
          {!manning && displayOptions.show_kiosk_clock !== false && (
            <span className="andon-clock ss-mono" data-testid="andon-clock">
              {formatClock(clockNow, zone)}
            </span>
          )}
          <span className="andon-live-dot" data-testid="andon-connection">
            {activeQuery.isError ? '● Connection interrupted'
              : activeQuery.dataUpdatedAt ? `● Live · ${secondsAgo}s ago` : 'Connecting…'}
          </span>
          {manning && board.data && <ManningCarouselSettings
            areas={manningAreas(board.data.stations || [])} selection={areaSelection}
            rotate={manningRotate} theme={theme} onSave={saveManningCarousel} />}
          <button type="button" onClick={toggleFullscreen}>Fullscreen</button>
          <button type="button" onClick={toggleKiosk}>
            {kiosk ? 'Exit kiosk' : 'Kiosk'}
          </button>
          {canWrite && <Link to="/admin/manning" className="andon-toolbar-link">Edit manning plan</Link>}
          {canWrite && !manning && (
            <button
              type="button"
              data-testid="andon-customize"
              onClick={() => setViewsOpen(true)}
            >
              Manage views
            </button>
          )}
        </div>
      </header>
      <div className="andon-screen-head" data-testid="andon-screen-head">
        <h1 className="andon-screen-title">{viewTitle}</h1>
        <p className="andon-screen-scope" data-testid="andon-screen-scope">{scopeText}</p>
        <span className="andon-screen-count">
          {manning && <><strong>{shiftName}</strong> · </>}
          {locations} location{locations === 1 ? '' : 's'}
        </span>
        {manning && <span className="manning-screen-clock" data-testid="andon-clock">
          {formatClock(clockNow, zone)}
        </span>}
      </div>
      <main className="andon-main">
        {activeQuery.error && <ErrorAlert error={activeQuery.error} />}
        {activeQuery.isLoading && !activeQuery.data && <Loading label={manning ? 'Loading manning board' : 'Loading live Andon data'} />}
        {body}
      </main>
      {!manning && displayOptions.show_loss_ticker === true && liveView?.loss_ticker && (
        <LossTicker losses={liveView.loss_ticker} />
      )}
      {viewsOpen && (
        <div className="andon-drawer-backdrop" role="presentation" onClick={() => setViewsOpen(false)}>
          <div
            className="andon-drawer"
            role="dialog"
            aria-labelledby="andon-views-title"
            onClick={(event) => event.stopPropagation()}
          >
            <header className="andon-drawer-head">
              <h2 id="andon-views-title">Manage views</h2>
              <button type="button" className="andon-drawer-close" onClick={() => setViewsOpen(false)}>
                Close
              </button>
            </header>
            <p className="andon-hint">
              Each saved view has its own kiosk URL, so a shop-floor screen can show one
              department or zone permanently.
            </p>
            <button
              type="button"
              className="andon-primary"
              data-testid="andon-new-view"
              onClick={() => {
                setEditView(null)
                setViewsOpen(false)
                setBuilderOpen(true)
              }}
            >
              + New view
            </button>
            <ul className="andon-views-list" data-testid="andon-views-list">
              {(views.data || []).map((row) => (
                <li key={row.id}>
                  <div>
                    <strong>{row.name}</strong>
                    <span className="andon-hint">{scopeSubtitle(row, null)}</span>
                    <code className="andon-hint">{andonViewPath(row.slug)}?kiosk=1</code>
                  </div>
                  <div className="andon-views-actions">
                    <button
                      type="button"
                      onClick={() => {
                        setViewsOpen(false)
                        navigate(andonViewPath(row.slug) + (kiosk ? '?kiosk=1' : ''))
                      }}
                    >
                      Open
                    </button>
                    <button
                      type="button"
                      data-testid={'andon-edit-' + row.slug}
                      onClick={() => {
                        setEditView(row)
                        setViewsOpen(false)
                        setBuilderOpen(true)
                      }}
                    >
                      Edit
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      <ViewBuilder
        open={builderOpen}
        initial={editView}
        canWrite={canWrite}
        onClose={() => {
          setBuilderOpen(false)
          setEditView(null)
        }}
      />
      {!manning && canWrite && viewRecord && (
        <div className="andon-admin-actions">
          <button type="button" onClick={() => remove.mutate(viewRecord.id)}>Delete this view</button>
        </div>
      )}
    </div>
  )
}