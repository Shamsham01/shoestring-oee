import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { Alert, Button, Form } from 'react-bootstrap'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { api, pageRows, request } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { hasAnyRole, ROLES } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import {
  SlideSwitcher, SlideTrack, WORKSTATION_LABELS, WORKSTATION_VIEWS, useSlideKeyboard,
} from '../components/operator/SlideViewport'
import WorkstationAnalytics from '../components/operator/WorkstationAnalytics'
import {
  IconBarcode, IconCheck, IconList,
  IconPause, IconPlay, IconSearch, IconSwap,
} from '../components/icons'
import Loading from '../components/Loading'
import StatusBadge from '../components/StatusBadge'
import { clock } from '../operator/clock'
import { identityDetails, itemIdentity, readableReference } from '../operator/jobIdentity'
import LearningStatus from '../operator/LearningStatus'
import LocationChat from '../operator/LocationChat'
import OperatorCockpit from '../operator/OperatorCockpit'
import CellLiveCockpit from '../operator/CellLiveCockpit'
import { BenchNavigation, CellPicker, directoryEntries, readBenchPin, writeBenchPin } from '../operator/CellNavigation'
import RunPerformancePanel from '../operator/RunPerformancePanel'
import { QualityDialog, QualityHistory, QualitySummary } from '../operator/QualityPanel'
import Modal from '../operator/Modal'
import LossReasonDialog from '../operator/LossReasonDialog'
import GapDialog from '../components/operator/GapDialog'
import { promptGap } from '../components/operator/shiftTimelineModel'
import ShiftPanel, { openIntervalFor } from '../operator/ShiftPanel'
import ScanDraft from '../operator/ScanFlow'
import SchedulePanel from '../operator/SchedulePanel'
import { LivePullStatus, PullQueuePanel, usePullQueue } from '../operator/PullQueue'
import { loadStation, saveStation } from '../operator/queue'
import { useMatchMedia } from '../shell/media'
import { useCommandQueue } from '../operator/useCommandQueue'
import {
  QUALITY_ACTIONS,
  completionPreview,
  describeEvent,
  durationLabel,
  interruptionSeconds,
  liveAccount,
  outputPreview,
  panelMode,
  progressText,
  goodByDefault,
  qualityAvailable,
  quantityProblem,
  remainingQuantity,
  sessionIdFor,
  statusLabel,
  wouldExceedPlan,
} from '../operator/words'
import { jobProgressPercent } from '../lib/jobProgress'
import { quantityWithUnit, unitLabel } from '../lib/uom'
import '../operator/operator.css'
import '../components/operator/workstation-shell.css'

const SUPERVISOR = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]
const OPERATOR_LIVE_MS = 12_000

function operatorLiveInterval(mode) {
  return mode === 'active' || mode === 'paused' ? OPERATOR_LIVE_MS : false
}

function applyResult(queryClient, station, result) {
  if (!result?.job) return
  queryClient.setQueryData(['job', result.job.id], result.job)
  if (station) {
    queryClient.setQueryData(['station', station.id], (current) => {
      if (!current) return current
      const session = result.session
      let currentSession = current.current_session
      if (session && session.station === station.id) {
        currentSession = session.state === 'ENDED' ? null : session
      }
      const unfinished = (current.unfinished_jobs ?? []).map((job) => (
        job.id === result.job.id ? result.job : job
      ))
      if (!unfinished.some((job) => job.id === result.job.id) && result.job.status !== 'COMPLETED') {
        unfinished.push(result.job)
      }
      return {
        ...current,
        current_session: currentSession,
        unfinished_jobs: unfinished.filter((job) => job.status !== 'COMPLETED'),
      }
    })
  }
  queryClient.invalidateQueries({ queryKey: ['station'] })
  queryClient.invalidateQueries({ queryKey: ['jobs'] })
  queryClient.invalidateQueries({ queryKey: ['events', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['job-time', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['interruptions', result.job.id] })
  if (result.quality) queryClient.setQueryData(['quality', result.job.id], result.quality)
  queryClient.invalidateQueries({ queryKey: ['quality', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['quality-events', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['learning', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['operator-panel', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['schedule'] })
  if (station?.id) queryClient.invalidateQueries({ queryKey: ['pull-queue', station.id] })
}

export default function Operator() {
  const { user } = useAuth()
  const canConfigure = hasAnyRole(user, SUPERVISOR)
  const [params, setParams] = useSearchParams()
  const [remembered, setRemembered] = useState(() => loadStation(localStorage))
  const [pin, setPin] = useState(() => readBenchPin(localStorage))
  const [pinError, setPinError] = useState(false)
  const [picking, setPicking] = useState(false)
  const directory = useQuery({
    queryKey: ['operator-cell-directory', user?.username],
    queryFn: ({ signal }) => api.operatorCellDirectory(signal),
    enabled: Boolean(user),
    staleTime: 60_000,
    retry: false,
  })
  const entries = directoryEntries(directory.data)
  const cellId = params.get('cell')
  const stationId = params.get('station') || params.get('workstation')
  const landing = !cellId && !stationId && !params.get('job')
  const pinnedCell = landing && entries.find((entry) => entry.id === pin?.cellId && !entry.standalone
    && entry.stations.some((row) => row.id === pin.stationId))
  const linkedCell = stationId && entries.find((entry) => !entry.standalone
    && entry.stations.some((row) => row.id === stationId))
  const rememberedCell = landing && entries.find((entry) => !entry.standalone
    && entry.stations.some((row) => row.id === remembered?.id))
  const cell = (cellId
    ? entries.find((entry) => !entry.standalone && entry.id === cellId)
    : pinnedCell || linkedCell || rememberedCell) || null
  const multi = Boolean(cell && cell.stations.length > 1)
  const benchId = stationId || (pinnedCell && pin.stationId) || (cell?.stations.length === 1 && cell.stations[0].id)
  const overview = multi && !benchId
  const initialStation = benchId
    ? (cell?.stations.find((row) => row.id === benchId) || entries.flatMap((entry) => entry.stations).find((row) => row.id === benchId))
    : remembered
  const isExplicit = Boolean(cellId || stationId)
  const showPicker = picking || (!cell && !benchId && !remembered && canConfigure)
  const canSwitch = canConfigure || Boolean(cell) || (Boolean(remembered) && entries.some((entry) => !entry.standalone))

  // Old workstation links deliberately selected the device. The new cell/bench
  // URLs never rewrite that fallback; a dedicated screen uses the explicit pin.
  const legacyStation = !params.has('station') && params.has('workstation') && !cell
    ? initialStation : null
  useEffect(() => {
    if (!legacyStation || remembered?.id === legacyStation.id) return
    saveStation(localStorage, legacyStation)
    setRemembered(legacyStation)
  }, [legacyStation, remembered?.id])

  function go(nextCell, nextStation, schedule = false) {
    const search = new URLSearchParams()
    if (nextCell) search.set('cell', nextCell)
    if (nextStation) search.set('station', nextStation)
    if (schedule) search.set('view', 'schedule')
    setPinError(false)
    setParams(search)
    setPicking(false)
  }

  function choose(entry) {
    if (entry.stations.length === 1) {
      const row = entry.stations[0]
      if (canConfigure) {
        saveStation(localStorage, row)
        setRemembered(row)
      }
      go(entry.standalone ? null : entry.id, entry.standalone ? row.id : null)
    } else {
      go(entry.id)
    }
  }

  function togglePin() {
    const next = pin?.cellId === cell?.id && pin?.stationId === benchId
      ? null : { cellId: cell.id, stationId: benchId }
    const saved = writeBenchPin(localStorage, next)
    setPinError(!saved)
    if (saved) setPin(next)
  }

  if (!user) return <Loading label="Checking your session" />
  if (directory.isPending && (isExplicit || remembered || pin)) {
    return <Loading label="Opening Operator" />
  }
  const invalid = Boolean(cellId && (!cell || (stationId && !initialStation)))
    || Boolean(cellId && stationId && cell && !cell.stations.some((row) => row.id === stationId))
  if (invalid && !picking) {
    return (
      <section className="operator op-screen">
        {directory.error
          ? <ErrorAlert error={directory.error} onRetry={() => directory.refetch()} />
          : <ErrorAlert error={{ message: 'This cell or workstation is not available.' }} />}
        <button type="button" className="btn btn-outline-secondary" onClick={() => setPicking(true)}>Choose a production cell</button>
      </section>
    )
  }

  if (showPicker) {
    return <CellPicker entries={entries} query={directory} onChoose={choose}
      onCancel={picking ? () => setPicking(false) : null} />
  }
  if (overview) {
    return <CellLiveCockpit key={cell.id} cell={cell} onSwitch={() => setPicking(true)}
      onBench={(id, schedule) => go(cell.id, id, schedule)} />
  }

  return <OperatorBench key={benchId || initialStation?.id || 'unconfigured'}
    initialStation={initialStation} requestedId={benchId || ''}
    onSwitch={canSwitch ? () => setPicking(true) : null}
    historyHref={benchId && (cell || remembered?.id !== benchId)
      ? `/operator/history?${new URLSearchParams({ station: benchId, ...(cell ? { cell: cell.id } : {}) })}`
      : '/operator/history'}
    benchNavigation={multi && (
      <>
        <BenchNavigation cell={cell} stationId={benchId}
          pinned={pin?.cellId === cell.id && pin?.stationId === benchId}
          onPin={canConfigure ? togglePin : null}
          onOverview={() => go(cell.id)} onStation={(id) => go(cell.id, id)} />
        {pinError && <ErrorAlert error={{ message: 'Could not save the pin on this screen.' }} />}
      </>
    )}
    openLive={multi && params.get('view') !== 'schedule'} />
}

function OperatorBench({ initialStation, requestedId, onSwitch, benchNavigation, historyHref, openLive }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const canConfigure = hasAnyRole(user, SUPERVISOR)
  const operatorOnly = hasAnyRole(user, [ROLES.OPERATOR]) && !canConfigure
  const [station, setStation] = useState(initialStation)
  const requestedStation = useQuery({
    queryKey: ['station', requestedId],
    queryFn: ({ signal }) => api.station(requestedId, signal),
    enabled: Boolean(requestedId) && !station,
  })
  const linkPending = Boolean(requestedId) && !station && requestedStation.isPending
  const [selectedId, setSelectedId] = useState(null)
  const [gapPrompt, setGapPrompt] = useState(null)
  const [performanceScope, setPerformanceScope] = useState('run')
  const [tab, setTab] = useState('work')
  const [panelIndex, setPanelIndex] = useState(openLive ? 1 : 0)
  const [railOpen, setRailOpen] = useState(false)
  const railWide = useMatchMedia('(min-width: 1280px)')
  useSlideKeyboard(
    Boolean(station?.id),
    panelIndex,
    WORKSTATION_VIEWS.length,
    setPanelIndex,
  )
  const [scan, setScan] = useState('')
  const [scanError, setScanError] = useState('')
  const [draft, setDraft] = useState(null)
  const [scanNotice, setScanNotice] = useState('')
  const [pendingCreate, setPendingCreate] = useState('')
  const [createError, setCreateError] = useState('')
  const [scheduleNotice, setScheduleNotice] = useState('')
  const [scheduleError, setScheduleError] = useState('')
  const [scheduleBusy, setScheduleBusy] = useState(false)
  const [search, setSearch] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [debounced, setDebounced] = useState('')
  const [listPage, setListPage] = useState({ active: 1, suspended: 1, completed: 1 })
  const [dialog, setDialog] = useState(null)
  const [workQuality, setWorkQuality] = useState(null)
  const [now, setNow] = useState(() => Date.now())
  const [shiftBusy, setShiftBusy] = useState(false)
  const [shiftNotice, setShiftNotice] = useState('')
  const [shiftError, setShiftError] = useState('')
  const [batchNotice, setBatchNotice] = useState(null)
  const stationRef = useRef(station)
  stationRef.current = station
  const scanSerial = useRef(0)
  const ignoreJobUrl = useRef(false)

  const commands = useCommandQueue({
    username: user?.username,
    onSessionEnd: () => queryClient.setQueryData(['auth', 'me'], null),
    onRefresh: () => {
      queryClient.invalidateQueries({ queryKey: ['station'] })
      queryClient.invalidateQueries({ queryKey: ['job'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
    onSuccess: (result) => {
      const currentStation = stationRef.current
      applyResult(queryClient, currentStation, result)
      if (currentStation?.id && result?.job?.status === 'SUSPENDED'
          && result.events?.some((event) => event.event_type === 'SESSION_SUSPENDED'
            && (event.batch_complete === true || event.payload?.batch_complete === true))
          && (result.session?.station || result.job.station) === currentStation.id) {
        queryClient.invalidateQueries({ queryKey: ['pull-queue', currentStation.id] })
        if (!selectedId || selectedId === result.job.id) {
          clearSelectedJob()
          setBatchNotice({ station: currentStation.id })
        }
      }
    },
  })

  useEffect(() => {
    const term = search.trim()
    if (!term) {
      setDebounced('')
      return undefined
    }
    const timer = setTimeout(() => setDebounced(term), 300)
    return () => clearTimeout(timer)
  }, [search])

  useEffect(() => {
    setListPage({ active: 1, suspended: 1, completed: 1 })
  }, [debounced, station?.id])

  useEffect(() => {
    setPerformanceScope('run')
  }, [selectedId])

  useEffect(() => {
    const row = requestedStation.data
    if (!station && requestedId && row?.id === requestedId) setStation(row)
  }, [requestedId, requestedStation.data, station])

  const jobFromUrl = searchParams.get('job')

  useEffect(() => {
    if (ignoreJobUrl.current) {
      ignoreJobUrl.current = false
      return
    }
    if (!jobFromUrl || !station?.id) return
    if (requestedId && station.id !== requestedId) return
    if (selectedId === jobFromUrl) return
    setSelectedId(jobFromUrl)
    setTab('work')
    setPanelIndex(1)
    setScanNotice('')
    setWorkQuality(null)
  }, [jobFromUrl, station?.id, selectedId, requestedId])

  const stationQuery = useQuery({
    queryKey: ['station', station?.id],
    queryFn: ({ signal }) => api.station(station.id, signal),
    enabled: Boolean(station?.id),
    refetchInterval: (q) => {
      const detailRow = q.state.data
      const session = detailRow?.current_session
      if (!session || session.job !== selectedId) return false
      const live = session.state === 'PAUSED' || session.state === 'ACTIVE'
      return live ? OPERATOR_LIVE_MS : false
    },
    refetchIntervalInBackground: false,
  })
  const detail = stationQuery.data
  const autoOpened = useRef(false)
  const observedJob = useRef(null)

  useEffect(() => {
    if (!openLive || autoOpened.current || !detail || jobFromUrl) return
    autoOpened.current = true
    const active = detail.current_session?.job
    if (active) {
      observedJob.current = active
      setSelectedId(active)
    }
  }, [detail, jobFromUrl, openLive])
  const pullCell = Boolean(detail?.production_cell)
    && (detail.production_cell.flow_mode ?? detail.flow_mode) === 'pull_cell'
  const pullQueue = usePullQueue(station?.id, pullCell
    && (!requestedId || requestedId === station?.id) && panelIndex < 2)
  const stepCount = pullQueue.data?.steps?.length
  const listCell = debounced ? '' : (stationQuery.data?.cell || '')
  const listStation = debounced || listCell ? '' : (station?.id || '')
  const downstreamPullStep = pullCell && Number(detail?.step_sequence) > 1
  const listsReady = !pullCell && Boolean(station?.id) && (Boolean(debounced) || Boolean(stationQuery.data))
  const activeQuery = useQuery({
    queryKey: ['jobs', 'active', debounced, listCell, listStation, listPage.active],
    queryFn: ({ signal }) => api.jobs({
      status: 'active', search: debounced, page: listPage.active, page_size: 50,
      cell: listCell, station: listStation,
    }, signal),
    enabled: listsReady,
  })
  const suspendedQuery = useQuery({
    queryKey: ['jobs', 'suspended', debounced, listCell, listStation, listPage.suspended],
    queryFn: ({ signal }) => api.jobs({
      status: 'suspended', search: debounced, page: listPage.suspended, page_size: 50,
      cell: listCell, station: listStation,
    }, signal),
    enabled: listsReady,
  })
  const completedQuery = useQuery({
    queryKey: ['jobs', 'completed', debounced, listCell, listStation, listPage.completed],
    queryFn: ({ signal }) => api.jobs({
      status: 'completed', search: debounced, page: listPage.completed, page_size: 50,
      cell: listCell, station: listStation,
    }, signal),
    enabled: listsReady,
  })
  const jobQuery = useQuery({
    queryKey: ['job', selectedId],
    queryFn: ({ signal }) => api.job(selectedId, signal),
    enabled: Boolean(selectedId),
    refetchInterval: (q) => {
      const j = q.state.data
      if (!j || !station?.id) return false
      return operatorLiveInterval(panelMode(j, stationQuery.data))
    },
    refetchIntervalInBackground: false,
  })
  const historyQuery = useQuery({
    queryKey: ['events', selectedId],
    queryFn: ({ signal }) => api.events(selectedId, signal),
    enabled: Boolean(selectedId)
      && Boolean(jobQuery.data)
      && jobQuery.data.status !== 'NOT_STARTED',
    refetchInterval: jobQuery.data && stationQuery.data
      ? operatorLiveInterval(panelMode(jobQuery.data, stationQuery.data)) || false
      : false,
    refetchIntervalInBackground: false,
  })
  const reasonsQuery = useQuery({
    queryKey: ['reasons', 'PAUSE'],
    queryFn: ({ signal }) => api.reasons(signal),
    enabled: dialog?.type === 'reason' || dialog?.type === 'loss-downtime',
  })
  const suspendReasonsQuery = useQuery({
    queryKey: ['reasons', 'SUSPEND'],
    queryFn: ({ signal }) => api.suspendReasons(signal),
    enabled: dialog?.type === 'suspend',
  })

  const job = jobQuery.data
  const liveJobId = detail?.current_session?.job
  const livePullJob = !liveJobId ? null : job?.id === liveJobId ? job
    : (detail.unfinished_jobs ?? []).find((row) => row.id === liveJobId) || { id: liveJobId }
  const mode = job ? panelMode(job, detail) : 'start'

  useLayoutEffect(() => {
    if (panelIndex !== 1 || selectedId != null) return
    const session = detail?.current_session
    if (!session || (session.state !== 'ACTIVE' && session.state !== 'PAUSED')) return
    if (!session.job) return
    setSelectedId(session.job)
    setTab('work')
  }, [panelIndex, selectedId, detail])

  useEffect(() => {
    const ticking = mode === 'active' || mode === 'paused'
    const timer = setInterval(() => setNow(Date.now()), ticking ? 1000 : 30000)
    return () => clearInterval(timer)
  }, [mode])

  const timeQuery = useQuery({
    queryKey: ['job-time', selectedId],
    queryFn: ({ signal }) => api.jobTime(selectedId, signal),
    enabled: Boolean(selectedId) && Boolean(job) && job.status !== 'NOT_STARTED',
    refetchInterval: operatorLiveInterval(mode) || false,
    refetchIntervalInBackground: false,
  })
  const interruptionsQuery = useQuery({
    queryKey: ['interruptions', selectedId],
    queryFn: ({ signal }) => api.interruptions({ job: selectedId, page_size: 5 }, signal),
    enabled: Boolean(selectedId) && Boolean(job) && job.status !== 'NOT_STARTED',
    refetchInterval: mode === 'paused' ? 5000 : false,
  })
  const qualityNeeded = Boolean(selectedId) && Boolean(job) && job.processed_total > 0
  const qualityQuery = useQuery({
    queryKey: ['quality', selectedId],
    queryFn: ({ signal }) => api.jobQuality(selectedId, signal),
    enabled: qualityNeeded,
  })
  const qualityEventsQuery = useQuery({
    queryKey: ['quality-events', selectedId],
    queryFn: ({ signal }) => api.qualityEvents(selectedId, signal),
    enabled: qualityNeeded,
  })
  const qualityReasonsQuery = useQuery({
    queryKey: ['quality-reasons'],
    queryFn: ({ signal }) => api.qualityReasons({}, signal),
    enabled: qualityNeeded,
  })
  const learningQuery = useQuery({
    queryKey: ['learning', selectedId],
    queryFn: ({ signal }) => api.learningJob(selectedId, signal),
    enabled: Boolean(selectedId) && Boolean(job),
    refetchInterval: operatorLiveInterval(mode),
    refetchIntervalInBackground: false,
  })
  const shiftReady = Boolean(station?.id)
  const suggestionQuery = useQuery({
    queryKey: ['participation', 'suggested', station?.id],
    queryFn: ({ signal }) => api.suggestedShift(station.id, signal),
    enabled: shiftReady,
  })
  const coverageQuery = useQuery({
    queryKey: ['participation', 'coverage', station?.id],
    queryFn: ({ signal }) => api.participationCoverage(station.id, signal),
    enabled: shiftReady,
  })
  const scheduleQuery = useQuery({
    queryKey: ['schedule', station?.id],
    queryFn: ({ signal }) => api.currentSchedule(station.id, signal),
    enabled: Boolean(detail) && !pullCell,
  })

  const performanceQuery = useQuery({
    queryKey: ['operator-panel', selectedId, station?.id, performanceScope],
    queryFn: ({ signal }) => api.operatorPanel(
      selectedId, station.id, performanceScope, signal,
    ),
    enabled: Boolean(selectedId) && Boolean(job) && Boolean(station?.id),
    refetchInterval: operatorLiveInterval(mode),
    refetchIntervalInBackground: false,
  })

  const performanceLiveRefreshing = (mode === 'active' || mode === 'paused')
    && performanceQuery.isFetching

  const blocked = commands.items.length > 0 || Boolean(commands.busyKey)
  const waiting = commands.items.length
  const onShiftHere = Boolean(openIntervalFor(coverageQuery.data, user?.username))
  const checkingShift = !onShiftHere && (
    (suggestionQuery.isPending && !suggestionQuery.data && !suggestionQuery.error)
    || (coverageQuery.isPending && coverageQuery.data === undefined && !coverageQuery.error)
  )
  const startBlocked = blocked || checkingShift || !onShiftHere
  const shiftClaimable = suggestionQuery.data?.status === 'ok' && Boolean(suggestionQuery.data?.shift?.id)
  const joinSerial = useRef(0)

  useEffect(() => {
    if (!selectedId || !station?.id || !user?.username || !job || job.id !== selectedId) return undefined
    if (job.status === 'COMPLETED' || observedJob.current === job.id) return undefined
    const mine = (coverageQuery.data?.intervals || []).filter(
      (row) => row.operator?.username === user.username && !row.ended_at,
    )
    if (!mine.length) return undefined
    const onThis = mine.some((row) => row.job?.id === job.id)
    const others = mine.filter((row) => row.job?.id && row.job.id !== job.id)
    if (onThis && others.length === 0) return undefined
    const serial = ++joinSerial.current
    let cancelled = false
    ;(async () => {
      try {
        if (!onThis) {
          try {
            await api.joinJob(job.id, station.id)
          } catch (error) {
            if (error.code !== 'already_joined') throw error
          }
        }
        if (cancelled || serial !== joinSerial.current) return
        for (const row of others) {
          await api.leaveJob(row.job.id)
        }
        if (cancelled || serial !== joinSerial.current) return
        setShiftError('')
        queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] })
        queryClient.invalidateQueries({ queryKey: ['learning', job.id] })
      } catch (error) {
        if (cancelled || serial !== joinSerial.current) return
        if (error.code === 'shift_not_open' || error.code === 'job_completed') return
        setShiftError(error.message || 'The job was not joined.')
      }
    })()
    return () => { cancelled = true }
  }, [selectedId, station?.id, user?.username, job, coverageQuery.data, queryClient])

  function closeSearch() {
    setSearchOpen(false)
    setSearch('')
  }

  function selectJob(next, notice = '') {
    observedJob.current = null
    queryClient.setQueryData(['job', next.id], next)
    setSelectedId(next.id)
    setTab('work')
    setPanelIndex(1)
    setScanError('')
    setDraft(null)
    setScanNotice(notice)
    setWorkQuality(null)
  }

  function clearSelectedJob() {
    ignoreJobUrl.current = true
    setSelectedId(null)
    setPanelIndex(0)
    setWorkQuality(null)
    setScanNotice('')
    ignoreJobUrl.current = true
    setSearchParams((current) => {
      const params = new URLSearchParams(current)
      params.delete('job')
      return params
    }, { replace: true })
  }

  async function onScan(event) {
    event.preventDefault()
    const code = scan.trim()
    if (!station?.id) return
    if (!code) {
      setScanError('Scan or type a job number first.')
      return
    }
    const serial = ++scanSerial.current
    setScanError('')
    setCreateError('')
    try {
      const found = await api.scan(code, station.id)
      if (serial !== scanSerial.current) return
      if (found.outcome === 'job' || found.outcome === 'already_open') {
        selectJob(found.job, found.outcome === 'already_open' ? found.message : '')
        setScan('')
        return
      }
      setDraft(found)
      setScanNotice('')
      setScan('')
    } catch (error) {
      if (serial !== scanSerial.current) return
      setDraft(null)
      setScanError(error.message || 'That scan could not be read.')
    }
  }

  async function createFromScan(body) {
    if (pendingCreate || !onShiftHere) return
    setPendingCreate('start')
    setCreateError('')
    try {
      const result = await api.createFromScan({ ...body, station: station.id })
      applyResult(queryClient, stationRef.current, result)
      if (result.started && result.job) {
        await ensureParticipationForJob(result.job)
        askAboutGap()
      }
      selectJob(result.job, result.outcome === 'already_open' ? result.message : '')
    } catch (error) {
      setCreateError(error.message || 'The job was not created.')
    } finally {
      setPendingCreate('')
    }
  }

  function storeSchedule(result) {
    const next = result?.schedule || result
    if (next?.entries && station?.id) {
      queryClient.setQueryData(['schedule', station.id], next)
    }
  }

  async function addListed(jobRow) {
    if (scheduleBusy || !station?.id || !jobRow?.id) return
    setScheduleBusy(true)
    setScheduleError('')
    try {
      const result = await api.addScheduleEntry(station.id, jobRow.id)
      storeSchedule(result)
      const scheduled = result.schedule?.entries?.find((entry) => entry.job?.id === jobRow.id)?.job
      const number = readableReference(scheduled?.job_number) || itemIdentity(jobRow, 'Job')
      const message = result.added
        ? `${number} added to your schedule.`
        : `${number} is already on your schedule.`
      setScheduleNotice(message)
      setScanNotice(message)
    } catch (error) {
      setScheduleError(error.message || 'The job was not added.')
    } finally {
      setScheduleBusy(false)
    }
  }

  async function addFromScan() {
    const code = scan.trim()
    if (!station?.id || scheduleBusy) return
    if (!code) {
      setScanError('Scan or type a job number first.')
      return
    }
    const serial = ++scanSerial.current
    setScanError('')
    setCreateError('')
    setScheduleError('')
    try {
      const found = await api.scan(code, station.id)
      if (serial !== scanSerial.current) return
      if (found.outcome === 'job' || found.outcome === 'already_open') {
        if (found.job?.status === 'COMPLETED') {
          setScanError(`${itemIdentity(found.job, 'This job')} is finished. It was not added.`)
          return
        }
        setScan('')
        await addListed(found.job)
        return
      }
      setDraft(found)
      setScheduleNotice('')
      setScan('')
    } catch (error) {
      if (serial !== scanSerial.current) return
      setDraft(null)
      setScanError(error.message || 'That scan could not be read.')
    }
  }

  async function createAndAdd(body) {
    if (pendingCreate) return
    setPendingCreate('add')
    setCreateError('')
    setScheduleError('')
    try {
      const result = await api.scheduleFromScan({ ...body, station: station.id })
      storeSchedule(result)
      if (result.job) queryClient.setQueryData(['job', result.job.id], result.job)
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      setDraft(null)
      setScheduleNotice(`${itemIdentity(result.job, 'Job')} added to your schedule.`)
    } catch (error) {
      setCreateError(error.message || 'The job was not added.')
    } finally {
      setPendingCreate('')
    }
  }

  async function moveSchedule(entry, direction) {
    const open = (scheduleQuery.data?.entries || []).filter(
      (row) => !row.done && row.job?.status !== 'COMPLETED',
    )
    const index = open.findIndex((row) => row.id === entry.id)
    const target = index + direction
    if (scheduleBusy || index < 0 || target < 0 || target >= open.length) return
    const ids = open.map((row) => row.id)
    const [moved] = ids.splice(index, 1)
    ids.splice(target, 0, moved)
    setScheduleBusy(true)
    setScheduleError('')
    try {
      storeSchedule(await api.reorderSchedule(station.id, ids))
    } catch (error) {
      setScheduleError(error.message || 'The order was not saved.')
    } finally {
      setScheduleBusy(false)
    }
  }

  async function removeScheduled(entry) {
    if (scheduleBusy) return
    setScheduleBusy(true)
    setScheduleError('')
    try {
      storeSchedule(await api.removeScheduleEntry(entry.id))
    } catch (error) {
      setScheduleError(error.message || 'The job was not removed.')
    } finally {
      setScheduleBusy(false)
    }
  }

  async function ensureParticipationForJob(target) {
    if (!station?.id || !user?.username) return
    const coverage = coverageQuery.data ?? await api.participationCoverage(station.id).catch(() => null)
    if (!openIntervalFor(coverage, user.username)) return
    if (openIntervalFor(coverage, user.username, target.id)) return
    try {
      await api.joinJob(target.id, station.id)
      setShiftError('')
      await queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] })
      await queryClient.invalidateQueries({ queryKey: ['learning', target.id] })
    } catch (error) {
      if (error.code === 'already_joined' || error.code === 'shift_not_open') return
      setShiftError(error.message || 'The job was not joined.')
    }
  }

  async function startJob(target, openAfter = false) {
    const current = detail?.current_session
    if (current && current.job !== target.id && (current.state === 'ACTIVE' || current.state === 'PAUSED')) {
      const other = (detail.unfinished_jobs ?? []).find((item) => item.id === current.job)
      setDialog({ type: 'switch', job: target, otherNumber: readableReference(other?.job_number) || itemIdentity(other, 'the current job') })
      return
    }
    const outcome = await commands.perform('/production/start/', {
      station: station.id, job: target.id, trigger: 'MANUAL',
    })
    if (outcome.ok) {
      setDialog(null)
      await ensureParticipationForJob(target)
      askAboutGap()
      if (openAfter && outcome.result?.job) selectJob(outcome.result.job)
    }
  }

  // After a start, ask what happened in an unexplained idle gap that has just ended.
  // "Declare later" leaves it unexplained for the supervisor.
  async function askAboutGap() {
    if (!station?.id) return
    try {
      const body = await api.workstationTimeline(station.id)
      const gap = promptGap(body, clock.now().getTime())
      if (gap) setGapPrompt(gap)
    } catch (error) {
      // The prompt is optional. A failed read must not block production, but it
      // must be visible.
      console.warn('The idle gap prompt could not read the timeline.', error)
    }
  }

  async function runSession(path) {
    const session = sessionIdFor(job, detail)
    if (!session) return null
    return commands.perform(path, { session })
  }

  const jobLists = [
    { key: 'active', title: 'Active', query: activeQuery, page: listPage.active },
    { key: 'suspended', title: 'Suspended', query: suspendedQuery, page: listPage.suspended },
    { key: 'completed', title: 'Completed', query: completedQuery, page: listPage.completed },
  ]

  async function confirmShift() {
    const shiftId = suggestionQuery.data?.shift?.id
    if (!station?.id || !shiftId || shiftBusy) return
    setShiftBusy(true)
    setShiftError('')
    setShiftNotice('')
    try {
      const result = await api.startShift(station.id, shiftId)
      const previous = result?.transferred_from
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] }),
        ...(previous?.id ? [
          queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', previous.id] }),
        ] : []),
      ])
      const describe = (row) => [row.production_cell?.name || row.production_cell?.code,
        row.name || row.code].filter(Boolean).join(' · ')
      setShiftNotice(previous
        ? `Moved your shift from ${describe(previous)} to ${describe(detail || station)}.`
        : 'Shift started.')
    } catch (error) {
      setShiftError(error.message || 'The shift was not started.')
    } finally {
      setShiftBusy(false)
    }
  }

  async function handover() {
    if (shiftBusy) return
    setShiftBusy(true)
    setShiftError('')
    setShiftNotice('')
    try {
      await api.endShift()
      await queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] })
      if (selectedId) queryClient.invalidateQueries({ queryKey: ['learning', selectedId] })
      setShiftNotice('Handed over. The job stays open.')
    } catch (error) {
      setShiftError(error.message || 'The shift was not ended.')
    } finally {
      setShiftBusy(false)
    }
  }

  async function reconcileParticipation({ interval_id, ended_at }) {
    if (shiftBusy || !station?.id) return
    setShiftBusy(true)
    try {
      await api.reconcileParticipationInterval({ interval_id, ended_at })
      await queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] })
      setShiftNotice('Participation reconciled.')
      setShiftError('')
    } catch (error) {
      throw error
    } finally {
      setShiftBusy(false)
    }
  }

  if (!user) return <Loading label="Checking your session" />

  const stationName = detail?.name || station?.name
  const stationCode = detail?.code || station?.code
  const suspendedCockpit = Boolean(
    selectedId && job && job.status === 'SUSPENDED' && mode !== 'elsewhere' && mode !== 'done',
  )
  const cockpitActive = Boolean(
    selectedId && job && (mode === 'active' || mode === 'paused' || suspendedCockpit),
  )
  const recentJobs = []
  const seenJobs = new Set()
  const rememberJob = (row) => {
    if (!row?.id || seenJobs.has(row.id)) return
    seenJobs.add(row.id)
    recentJobs.push(row)
  }
  for (const entry of scheduleQuery.data?.entries || []) rememberJob(entry.job)
  for (const entry of scheduleQuery.data?.completed_entries || []) rememberJob(entry.job)
  for (const row of detail?.unfinished_jobs || []) rememberJob(row)
  for (const row of pageRows(completedQuery.data)) rememberJob(row)

  return (
    <div className={`operator${station ? ' operator-anchored' : ''}${cockpitActive ? ' operator-cockpit-mode' : ''}`}>
      {commands.warning && <Alert variant="warning">{commands.warning}</Alert>}
      {waiting > 0 && (
        <Alert variant="warning" role="status">
          Waiting to send {waiting} {waiting === 1 ? 'action' : 'actions'}.
          <div className="mt-2">
            <Button type="button" variant="warning" onClick={() => commands.retryAll()} disabled={Boolean(commands.busyKey)}>
              Try again
            </Button>
          </div>
        </Alert>
      )}
      {commands.notice && (
        <ErrorAlert error={{ message: commands.notice.message }} title="Not saved" />
      )}
      {linkPending && <Loading label="Opening workstation" />}
      {requestedStation.error && (
        <ErrorAlert error={requestedStation.error} onRetry={() => requestedStation.refetch()} />
      )}
      {!station && !canConfigure && !linkPending && (
        <Alert variant="info">
          Ask a supervisor to choose the workstation on this device.
        </Alert>
      )}

      {station && (!requestedId || station.id === requestedId) && (
        <div className="op-anchored-body">
          {benchNavigation}
          {!cockpitActive && !checkingShift && !onShiftHere && detail && (
            <ShiftGatePrompt
              shiftReady={shiftClaimable}
              shiftName={suggestionQuery.data?.shift?.name || ''}
              suggestion={suggestionQuery.data}
              busy={shiftBusy}
              onStart={confirmShift}
            />
          )}
          <header className="op-ws-header">
            <section className="op-ws-identity" aria-label="Current workstation">
              {pullCell ? (
                <p className="op-ws-cell-badge" data-testid="pull-workstation-badge">
                  <span>{detail.production_cell.name || detail.production_cell.code}</span>
                  <span>Step {detail.step_sequence ?? pullQueue.data?.station?.step_sequence}
                    {stepCount ? ` of ${stepCount}` : ''}</span>
                  <strong>{stationName}</strong>
                </p>
              ) : (
                <p className="op-ws-name">
                  {stationName}{' '}
                  <span className="op-ws-code ss-mono">({stationCode})</span>
                </p>
              )}
            </section>
            {onSwitch && (
              <button type="button" className="btn btn-outline-secondary op-ws-change" aria-label="Change production cell" onClick={onSwitch}>
                <IconSwap />
                Switch
              </button>
            )}
            <ShiftPanel
              displayName={user.display_name}
              username={user.username}
              canReconcile={canConfigure}
              suggestion={suggestionQuery.data}
              suggestionLoading={suggestionQuery.isPending}
              suggestionError={suggestionQuery.error}
              coverage={coverageQuery.data}
              coverageLoading={coverageQuery.isPending}
              coverageError={coverageQuery.error}
              busy={shiftBusy}
              notice={cockpitActive ? '' : shiftNotice}
              error={shiftError}
              onStart={confirmShift}
              onHandover={handover}
              onReconcile={reconcileParticipation}
              onRetrySuggestion={() => suggestionQuery.refetch()}
              onRetryCoverage={() => coverageQuery.refetch()}
              suppressUnattended={cockpitActive}
            />
            <SlideSwitcher
              index={panelIndex}
              count={WORKSTATION_VIEWS.length}
              labels={WORKSTATION_LABELS}
              onIndexChange={setPanelIndex}
            />
            {!benchNavigation && !railWide && panelIndex === 1 && (
              <button
                type="button"
                className="btn btn-outline-secondary op-rail-toggle"
                aria-expanded={railOpen}
                aria-controls="operator-rail"
                onClick={() => setRailOpen((current) => !current)}
              >
                {railOpen ? 'Hide events' : 'Events'}
              </button>
            )}
          </header>
          {panelIndex === 0 && batchNotice?.station === station.id && (
            <Alert variant="success" role="status" className="mb-0">
              Batch complete. This workstation session ended. Pull this step again when more units are ready.
            </Alert>
          )}
          <div className={`op-ws-stage${benchNavigation ? ' op-ws-stage-cell-bench' : ''}${panelIndex === 0 ? ' op-ws-stage-jobs' : ''}${panelIndex === 2 ? ' op-ws-stage-analytics' : ''}`}>
            <SlideTrack
              index={panelIndex}
              onIndexChange={setPanelIndex}
              label="Workstation views"
              labels={WORKSTATION_LABELS}
            >
              <div className="op-slide-fill">
                {stationQuery.isPending && !detail && <Loading label="Loading workstation" />}
                {stationQuery.error && <ErrorAlert error={stationQuery.error} onRetry={() => stationQuery.refetch()} />}
                {detail && (
                  pullCell ? (
                    <PullQueuePanel
                      query={pullQueue}
                      key={station.id}
                      stationId={station.id}
                      canSchedule={canConfigure}
                      blocked={startBlocked}
                      stationBusy={['ACTIVE', 'PAUSED'].includes(detail.current_session?.state)}
                      onOpenCurrent={() => setPanelIndex(1)}
                      onPulled={(jobId) => {
                        setBatchNotice(null)
                        if (jobFromUrl && jobFromUrl !== jobId) {
                          ignoreJobUrl.current = true
                          setSearchParams((current) => {
                            const params = new URLSearchParams(current)
                            params.delete('job')
                            return params
                          }, { replace: true })
                        }
                        setSelectedId(jobId)
                        setTab('work')
                        setPanelIndex(1)
                        setWorkQuality(null)
                        queryClient.invalidateQueries({ queryKey: ['job', jobId] })
                        queryClient.invalidateQueries({ queryKey: ['station'] })
                        queryClient.invalidateQueries({ queryKey: ['jobs'] })
                        queryClient.invalidateQueries({ queryKey: ['participation', 'coverage', station.id] })
                      }}
                    />
                  ) : searchOpen && !selectedId ? (
              <JobSearch
                search={search}
                onSearch={setSearch}
                searching={Boolean(debounced)}
                lists={jobLists}
                onPage={(key, page) => setListPage((current) => ({ ...current, [key]: page }))}
                onSelect={selectJob}
                onAddJob={addListed}
                notice={scheduleNotice}
                error={scheduleError}
                onClose={closeSearch}
              />
            ) : (
              <OperatorHome
                scan={scan}
                onScanChange={setScan}
                onScan={onScan}
                onAddScan={addFromScan}
                scanError={scanError}
                scheduleError={scheduleError}
                historyHref={historyHref}
                schedule={scheduleQuery.data}
                scheduleLoading={scheduleQuery.isPending}
                scheduleFailed={scheduleQuery.error}
                onRetrySchedule={() => scheduleQuery.refetch()}
                scheduleBusy={scheduleBusy || blocked}
                startNextBlocked={startBlocked}
                detail={detail}
                onOpenScheduled={(entry) => selectJob(entry.job)}
                onStartNext={(entry) => startJob(entry.job, true)}
                onMoveSchedule={moveSchedule}
                onRemoveScheduled={removeScheduled}
                lists={jobLists.filter((list) => list.key !== 'completed')}
                onPage={(key, page) => setListPage((current) => ({ ...current, [key]: page }))}
                onSelect={selectJob}
                onAddJob={addListed}
                onOpenSearch={() => setSearchOpen(true)}
              />
                  )
                )}
              </div>
              <div className="op-slide-fill">
          {pullCell && panelIndex === 1 && (
            <LivePullStatus query={pullQueue} stationId={station.id}
              job={livePullJob} />
          )}
          {selectedId && job && (
            <JobPanel
              job={job}
              mode={mode}
              blocked={blocked}
              startBlocked={startBlocked}
              canConfigure={canConfigure}
              stationLabel={stationName && stationCode ? `${stationName} (${stationCode})` : ''}
              onChangeStation={onSwitch}
              tab={tab}
              onTab={setTab}
              now={now}
              account={timeQuery.data}
              accountFetchedAt={timeQuery.dataUpdatedAt}
              interruptions={pageRows(interruptionsQuery.data)}
              interruptionsFetchedAt={interruptionsQuery.dataUpdatedAt}
              onBack={clearSelectedJob}
              notice={scanNotice}
              onStart={() => startJob(job)}
              onAddSchedule={() => addListed(job)}
              onPause={async () => {
                const outcome = await runSession('/production/pause/')
                const pause = outcome?.result?.job?.open_pause
                if (outcome?.ok && pause && !pause.reason) {
                  setDialog({
                    type: 'reason',
                    session: outcome.result.session?.id || sessionIdFor(outcome.result.job, detail),
                    pauseEvent: pause.pause_event,
                  })
                }
              }}
              onResume={async () => {
                const outcome = await runSession('/production/resume/')
                if (outcome?.ok) await ensureParticipationForJob(job)
              }}
              onQuantity={() => setDialog({
                type: 'quantity', method: 'ADDITIONAL', digits: '', error: '', confirm: false, occurredAt: null,
              })}
              onPlus={async () => {
                const occurredAt = clock.now().toISOString()
                if (wouldExceedPlan({
                  method: 'ADDITIONAL', value: 1, processed: job.processed_total, planned: job.planned_quantity,
                })) {
                  setDialog({
                    type: 'quantity', method: 'ADDITIONAL', digits: '1', error: '', confirm: true, occurredAt,
                  })
                  return
                }
                await commands.perform('/production/quantity/', {
                  session: sessionIdFor(job, detail),
                  method: 'ADDITIONAL',
                  value: 1,
                  context: 'DURING_JOB',
                  confirm_over_production: false,
                }, occurredAt)
              }}
              onComplete={() => setDialog({
                type: 'complete', method: 'ADDITIONAL', digits: '', reason: '', error: '', confirm: false,
                occurredAt: null,
              })}
              onSuspend={() => setDialog({
                type: 'suspend', reasonId: '', reasonText: '', error: '', occurredAt: clock.now().toISOString(),
              })}
              onScrap={() => setWorkQuality('scrap')}
              onRework={() => {
                const account = qualityQuery.data
                setWorkQuality(account && goodByDefault(account) ? 'rework_completed' : 'rework_required')
              }}
              onReworkAccepted={() => setWorkQuality('rework_accepted')}
              onReworkScrap={() => setWorkQuality('rework_scrap')}
              onFirstPassAccepted={() => setWorkQuality('first_pass_accepted')}
              onSwitch={clearSelectedJob}
              onReason={() => setDialog({
                type: 'reason',
                session: sessionIdFor(job, detail),
                pauseEvent: job.open_pause?.pause_event,
              })}
              canCorrectLossReasons={canConfigure}
              onCodeDowntime={(stops) => setDialog({
                type: 'loss-downtime',
                kind: 'downtime',
                mode: 'code',
                stops,
              })}
              onCorrectDowntime={(stops) => setDialog({
                type: 'loss-downtime',
                kind: 'downtime',
                mode: 'correct',
                stops,
              })}
              onCorrectScrap={(events) => setDialog({
                type: 'loss-scrap',
                kind: 'scrap',
                mode: 'correct',
                events,
                disposition: events[0]?.quantity_category,
              })}
              learning={learningQuery.data}
              performancePanel={performanceQuery.data}
              performanceFailed={performanceQuery.isError}
              performanceLiveRefreshing={performanceLiveRefreshing}
              performanceScope={performanceScope}
              onPerformanceScope={setPerformanceScope}
              onReworkTime={async (path) => {
                const outcome = await commands.perform(path, {
                  session: sessionIdFor(job, detail),
                })
                if (outcome?.ok) {
                  queryClient.invalidateQueries({ queryKey: ['learning', job.id] })
                }
              }}
              onRefresh={() => {
                jobQuery.refetch()
                stationQuery.refetch()
                learningQuery.refetch()
                suggestionQuery.refetch()
                coverageQuery.refetch()
                performanceQuery.refetch()
                qualityQuery.refetch()
                qualityEventsQuery.refetch()
                historyQuery.refetch()
                queryClient.invalidateQueries({ queryKey: ['location-chat', station.id] })
              }}
              onRecordQuality={(path, fields, occurredAt) => commands.perform(path, {
                workstation: station.id,
                job: job.id,
                ...fields,
              }, occurredAt)}
              history={pageRows(historyQuery.data)}
              historyError={historyQuery.error}
              historyLoading={historyQuery.isPending}
              quality={qualityQuery.data}
              qualityReady={qualityNeeded}
              qualityError={qualityQuery.error}
              qualityLoading={qualityQuery.isPending || qualityEventsQuery.isPending || qualityReasonsQuery.isPending}
              qualityEvents={pageRows(qualityEventsQuery.data)}
              qualityEventsError={qualityEventsQuery.error}
              qualityEventsLoading={qualityEventsQuery.isPending}
              qualityReasons={reasonsByDisposition(pageRows(qualityReasonsQuery.data))}
              qualityReasonsError={qualityReasonsQuery.error}
              stationName={stationName}
              stationCode={stationCode}
              historyCount={historyQuery.data?.count ?? pageRows(historyQuery.data).length}
              workstationId={station.id}
              shiftProps={{
                displayName: user.display_name,
                username: user.username,
                canReconcile: canConfigure,
                suggestion: suggestionQuery.data,
                suggestionLoading: suggestionQuery.isPending,
                suggestionError: suggestionQuery.error,
                coverage: coverageQuery.data,
                coverageLoading: coverageQuery.isPending,
                coverageError: coverageQuery.error,
                busy: shiftBusy,
                notice: shiftNotice,
                error: shiftError,
                onStart: confirmShift,
                onHandover: handover,
                onReconcile: reconcileParticipation,
                onRetrySuggestion: () => suggestionQuery.refetch(),
                onRetryCoverage: () => coverageQuery.refetch(),
                onJoinJob: job ? () => ensureParticipationForJob(job) : undefined,
                onClearNotice: () => setShiftNotice(''),
              }}
            />
          )}
          {selectedId && jobQuery.isPending && !job && <Loading label="Loading job" />}
          {selectedId && jobQuery.error && <ErrorAlert error={jobQuery.error} onRetry={() => jobQuery.refetch()} />}
          {!selectedId && (
            <div className="op-cockpit-empty">
              <section className="op-panel op-cockpit-empty-card">
                <h2>No job open</h2>
                <p>Open a job from the schedule or the jobs board to run it here.</p>
                <button type="button" className="btn btn-primary" onClick={() => setPanelIndex(0)}>
                  Browse Jobs &amp; Schedule
                </button>
              </section>
            </div>
          )}
              </div>
              <div className="op-slide-fill">
                {panelIndex === 2 && (
                  <WorkstationAnalytics
                    workstationId={station.id}
                    stationName={stationName}
                    stationCode={stationCode}
                    historyHref={historyHref}
                    canReview={canConfigure}
                    jobId={selectedId || detail?.current_session?.job || recentJobs[0]?.id || null}
                  />
                )}
              </div>
            </SlideTrack>
            {!benchNavigation && <aside
              id="operator-rail"
              className={`op-ws-rail${panelIndex === 1 && (railWide || railOpen) ? '' : ' is-collapsed'}`}
              aria-label="Location chat and shift events"
              hidden={panelIndex !== 1 || (!railWide && !railOpen)}
            >
              <h2 className="visually-hidden">Shift and latest events</h2>
              <LocationChat
                workstationId={station.id}
                jobId={job?.id}
                events={tab === 'history' ? [] : pageRows(historyQuery.data)}
                eventsLoading={historyQuery.isPending}
                onCodeEvent={(event) => setDialog({
                  type: 'loss-downtime',
                  kind: 'downtime',
                  mode: 'code',
                  stops: [{
                    pause_event_id: event.id,
                    session_id: event.session_id,
                    started_at: event.occurred_at,
                    ended_at: null,
                    seconds: 0,
                    minutes: 0,
                    uncoded: true,
                    open: true,
                  }],
                })}
                onRefresh={() => {
                  queryClient.invalidateQueries({ queryKey: ['location-chat', station.id] })
                  if (selectedId) historyQuery.refetch()
                }}
              />
            </aside>}
          </div>

          {draft && (
            <Modal
              open
              className="op-dialog op-dialog-draft"
              ariaLabel="Scan order and quantity"
              onDismiss={() => { setDraft(null); setCreateError('') }}
            >
              <ScanDraft
                asModal
                draft={draft}
                creating={pendingCreate === 'start'}
                adding={pendingCreate === 'add'}
                canStartProduction={onShiftHere}
                error={createError}
                runningNumber={detail?.current_session?.job
                  ? (detail.unfinished_jobs ?? []).find((item) => item.id === detail.current_session.job)?.job_number
                  : ''}
                onDismiss={() => { setDraft(null); setCreateError('') }}
                onCreate={createFromScan}
                onAdd={createAndAdd}
              />
            </Modal>
          )}
        </div>
      )}

          <QuantityDialog
        dialog={dialog}
        job={job}
        sessionId={job ? sessionIdFor(job, detail) : null}
        busy={blocked}
        onDismiss={() => setDialog(null)}
        onChange={setDialog}
        onSubmit={async (fields, occurredAt) => {
          const outcome = await commands.perform('/production/quantity/', fields, occurredAt)
          if (outcome.kind === 'confirm') {
            setDialog((current) => current && ({
              ...current, confirm: true, occurredAt: outcome.command.occurred_at,
            }))
          } else {
            setDialog(null)
          }
        }}
      />
      <CompleteDialog
        dialog={dialog}
        job={job}
        pullStep={downstreamPullStep ? detail.step_sequence : null}
        sessionId={job ? sessionIdFor(job, detail) : null}
        busy={blocked}
        onDismiss={() => setDialog(null)}
        onChange={setDialog}
        onSubmit={async (fields, occurredAt) => {
          const outcome = await commands.perform('/production/complete/', fields, occurredAt)
          if (outcome.kind === 'confirm') setDialog((current) => current && ({ ...current, confirm: true }))
          else if (outcome.kind === 'short_close') {
            setDialog((current) => current && ({
              ...current, error: downstreamPullStep
                ? (outcome.message || 'The workstation session could not be closed.')
                : 'A reason is required to finish below the plan.',
            }))
          } else {
            setDialog(null)
          }
        }}
      />
      <SuspendDialog
        dialog={dialog?.type === 'suspend' ? dialog : null}
        job={job}
        station={detail}
        reasons={pageRows(suspendReasonsQuery.data).filter(
          (reason) => !operatorOnly || reason.operator_selectable,
        )}
        loading={suspendReasonsQuery.isPending}
        error={suspendReasonsQuery.error}
        busy={blocked}
        onDismiss={() => setDialog(null)}
        onChange={setDialog}
        onSubmit={async (fields, occurredAt) => {
          await commands.perform('/production/suspend/', fields, occurredAt)
          setDialog(null)
        }}
      />
      <ReasonDialog
        open={dialog?.type === 'reason'}
        reasons={pageRows(reasonsQuery.data).filter((reason) => reason.operator_selectable)}
        loading={reasonsQuery.isPending}
        error={reasonsQuery.error}
        busy={blocked}
        onSkip={() => setDialog(null)}
        onChoose={async (reasonId) => {
          const outcome = await commands.perform('/production/pause-reason/', {
            session: dialog.session,
            pause_event: dialog.pauseEvent,
            reason: reasonId,
          })
          if (outcome.ok) setDialog(null)
        }}
      />
      <GapDialog
        gap={gapPrompt}
        workstationId={station?.id}
        operatorOnly={operatorOnly}
        onDefer={() => {
          // Tell the area's supervisors now. Alerts are optional and never block production.
          if (station?.id) api.deferIdleGap(station.id).catch(() => {})
        }}
        onClose={() => setGapPrompt(null)}
      />
      <LossReasonDialog
        dialog={dialog?.type === 'loss-downtime' || dialog?.type === 'loss-scrap' ? dialog : null}
        reasons={
          dialog?.type === 'loss-scrap'
            ? (reasonsByDisposition(pageRows(qualityReasonsQuery.data)))[dialog.disposition] || []
            : pageRows(reasonsQuery.data).filter(
              (reason) => !operatorOnly || reason.operator_selectable,
            )
        }
        reasonsLoading={
          dialog?.type === 'loss-scrap'
            ? qualityReasonsQuery.isPending
            : reasonsQuery.isPending
        }
        reasonsError={
          dialog?.type === 'loss-scrap' ? qualityReasonsQuery.error : reasonsQuery.error
        }
        busy={blocked}
        uom={unitLabel(job)}
        onDismiss={() => setDialog(null)}
        onSavePause={async (fields) => {
          const outcome = await commands.perform('/production/pause-reason/', fields)
          if (outcome.ok && job) applyResult(queryClient, station, outcome.result)
          return outcome
        }}
        onSaveScrap={async ({ eventId, reason }) => {
          if (!job) return { ok: false, message: 'No active job.' }
          try {
            await request(`/jobs/${job.id}/scrap/${eventId}/reason/`, {
              method: 'PATCH',
              body: { reason },
              headers: { 'Idempotency-Key': clock.key() },
            })
            queryClient.invalidateQueries({ queryKey: ['operator-panel', job.id] })
            queryClient.invalidateQueries({ queryKey: ['quality', job.id] })
            queryClient.invalidateQueries({ queryKey: ['quality-events', job.id] })
            queryClient.invalidateQueries({ queryKey: ['events', job.id] })
            return { ok: true }
          } catch (error) {
            return { ok: false, message: error.message || 'Could not save the reason.' }
          }
        }}
      />
      <SwitchDialog
        dialog={dialog?.type === 'switch' ? dialog : null}
        busy={blocked}
        onDismiss={() => setDialog(null)}
        onConfirm={async () => {
          const outcome = await commands.perform('/production/start/', {
            station: station.id, job: dialog.job.id, trigger: 'MANUAL',
          })
          if (outcome.ok) {
            setDialog(null)
            selectJob(outcome.result.job)
          }
        }}
      />
      {workQuality && job && qualityQuery.data && (
        <QualityDialog
          action={QUALITY_ACTIONS[workQuality]}
          available={qualityAvailable(qualityQuery.data, QUALITY_ACTIONS[workQuality])}
          reasons={(reasonsByDisposition(pageRows(qualityReasonsQuery.data)))[QUALITY_ACTIONS[workQuality].disposition] || []}
          onClose={() => setWorkQuality(null)}
          onSave={(path, fields, occurredAt) => {
            setWorkQuality(null)
            return commands.perform(path, {
              workstation: station.id,
              job: job.id,
              ...fields,
            }, occurredAt)
          }}
        />
      )}
    </div>
  )
}

const SHIFT_GATE_NOTE = {
  missing: 'This workstation has no shift calendar — assign a shift in Administration → Calendar before starting a job.',
  conflict: 'Two shifts overlap at this workstation right now — fix the overlap in Administration → Calendar before starting a job.',
}

function shiftGateNote(suggestion) {
  if (suggestion?.planned_without_shift) {
    return 'Overtime is planned right now but no shift is attached to it — attach a shift in Administration → Calendar before starting a job.'
  }
  return SHIFT_GATE_NOTE[suggestion?.status]
    || 'No shift is scheduled right now — configure a shift in Administration → Calendar before starting a job.'
}

function ShiftGatePrompt({ shiftReady, shiftName, suggestion, busy, onStart }) {
  return (
    <Alert variant="info" className="op-shift-gate" role="status">
      {shiftReady ? (
        <div className="op-shift-gate-body">
          <p className="mb-0">Claim this workstation and start your shift to begin production.</p>
          <Button
            type="button"
            variant="primary"
            className="op-shift-gate-start"
            onClick={onStart}
            disabled={busy}
          >
            {shiftName ? `Start shift (${shiftName})` : 'Start shift'}
          </Button>
        </div>
      ) : (
        <p className="mb-0">{shiftGateNote(suggestion)}</p>
      )}
    </Alert>
  )
}

function OperatorHome({
  scan, onScanChange, onScan, onAddScan, scanError, lists, onPage, onSelect, onAddJob, onOpenSearch,
  scheduleError, schedule, scheduleLoading, scheduleFailed, onRetrySchedule, historyHref,
  scheduleBusy, startNextBlocked, detail, onOpenScheduled, onStartNext, onMoveSchedule, onRemoveScheduled,
}) {
  return (
    <div className="op-home op-jobs-fit">
      <div className="op-home-top">
        <section className="op-panel op-scan op-scan-strip" aria-labelledby="scan-heading">
          <div className="op-scan-head">
            <span className="op-scan-badge" aria-hidden="true"><IconBarcode /></span>
            <h2 id="scan-heading" className="op-scan-title">Job Scanner</h2>
          </div>
          <Form onSubmit={onScan} aria-labelledby="scan-heading">
            <div className="op-scan-row">
              <div className="op-scan-field">
                <label className="visually-hidden" htmlFor="scan-job">Scan barcode or enter job</label>
                <input
                  id="scan-job"
                  className="op-scan-input"
                  value={scan}
                  autoFocus
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  enterKeyHint="go"
                  placeholder="Scan barcode or enter job"
                  onChange={(event) => onScanChange(event.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-primary op-find">
                <IconSearch />
                Find job
              </button>
              <button type="button" className="btn btn-outline-primary op-add-scan" onClick={onAddScan}>
                Add to schedule
              </button>
              <button type="button" className="btn btn-outline-secondary op-search-btn" onClick={onOpenSearch}>
                <IconList />
                Search jobs
              </button>
            </div>
          </Form>
          <p className="op-scan-note">
            Scanning a job selects it. Start begins it.
          </p>
          {scanError && <Alert variant="danger" className="mb-0 mt-3">{scanError}</Alert>}
        </section>
      </div>
      {scheduleError && <Alert variant="danger" className="mb-0">{scheduleError}</Alert>}
      <div className="op-jobs-main">
      <SchedulePanel
        historyHref={historyHref}
        schedule={schedule}
        loading={scheduleLoading}
        error={scheduleFailed}
        onRetry={onRetrySchedule}
        busy={scheduleBusy}
        station={detail}
        onOpen={onOpenScheduled}
        onStartNext={onStartNext}
        startNextBlocked={startNextBlocked}
        onMove={onMoveSchedule}
        onRemove={onRemoveScheduled}
      />
      <JobBoard
        lists={lists}
        searching={false}
        onPage={onPage}
        onSelect={onSelect}
        onAdd={onAddJob}
      />
      </div>
    </div>
  )
}

function JobSearch({ search, onSearch, searching, lists, onPage, onSelect, onAddJob, notice, error, onClose }) {
  return (
    <section className="op-screen">
      <div className="op-panel op-search-panel">
        <button type="button" className="btn btn-link op-back px-0" onClick={onClose}>Back to jobs</button>
        <h2>Search jobs</h2>
        <p>Search includes suspended and completed jobs. Each group shows 50 jobs at a time.</p>
        {notice && <p className="op-scan-note" role="status">{notice}</p>}
        {error && <Alert variant="danger" className="mb-0">{error}</Alert>}
        <Form.Group className="op-field" controlId="job-search">
          <Form.Label className="visually-hidden">Search jobs</Form.Label>
          <Form.Control
            type="search"
            value={search}
            autoFocus
            autoComplete="off"
            placeholder="Job number, product, or operation"
            onChange={(event) => onSearch(event.target.value)}
          />
        </Form.Group>
      </div>
      <JobBoard lists={lists} searching={searching} onPage={onPage} onSelect={onSelect} onAdd={onAddJob} />
    </section>
  )
}

function JobBoard({ lists, searching, onPage, onSelect, onAdd }) {
  return (
    <div className="op-board">
      {lists.map((list) => (
        <JobGroup
          key={list.key}
          title={list.title}
          statusKey={list.key}
          query={list.query}
          page={list.page}
          searching={searching}
          onPage={(page) => onPage(list.key, page)}
          onSelect={onSelect}
          onAdd={onAdd}
        />
      ))}
    </div>
  )
}

function JobGroup({ title, statusKey, query, page, searching, onPage, onSelect, onAdd }) {
  const jobs = pageRows(query.data)
  const count = query.data?.count
  return (
    <section className={`op-column op-column-${statusKey}`} aria-labelledby={`jobs-${statusKey}`}>
      <div className="op-column-head">
        <h2 id={`jobs-${statusKey}`}>
          <span className={`op-column-mark op-column-mark-${statusKey}`} aria-hidden="true" />
          {title}
        </h2>
        {Number.isInteger(count) && (
          <span className="op-count" data-testid={`count-${statusKey}`}>{count}</span>
        )}
      </div>
      {query.isPending && <Loading label={`Loading ${title.toLowerCase()} jobs`} />}
      {query.error && <ErrorAlert error={query.error} onRetry={() => query.refetch()} />}
      {!query.isPending && !query.error && (
        <JobButtons
          jobs={jobs}
          onSelect={onSelect}
          onAdd={statusKey === 'completed' ? null : onAdd}
          statusKey={statusKey}
          searching={searching}
        />
      )}
      <JobPager label={title.toLowerCase()} data={query.data} page={page} onPage={onPage} />
    </section>
  )
}

function JobPager({ label, data, page, onPage }) {
  if (!data?.next && !data?.previous) return null
  return (
    <div className="d-flex flex-wrap gap-2 mt-2">
      <Button
        type="button"
        variant="outline-secondary"
        disabled={!data.previous}
        onClick={() => onPage(page - 1)}
      >
        Previous {label}
      </Button>
      <Button
        type="button"
        variant="outline-secondary"
        disabled={!data.next}
        onClick={() => onPage(page + 1)}
      >
        Next {label}
      </Button>
    </div>
  )
}

const EMPTY_COPY = {
  active: {
    icon: <IconPlay />,
    title: 'No active jobs',
    text: 'Scan a job, an item, or an order above.',
  },
  suspended: {
    icon: <IconPause />,
    title: 'No suspended jobs',
    text: 'Paused jobs will be listed here.',
  },
  completed: {
    icon: <IconCheck />,
    title: 'No completed jobs',
    text: 'Finished jobs will be listed here.',
  },
}

function statusTone(job) {
  const label = statusLabel(job)
  if (label === 'Running' || label === 'Completed') return 'good'
  if (label === 'Downtime in progress' || label === 'Suspended' || label === 'Completed short' || label === 'Completed over plan') {
    return 'warning'
  }
  if (label === 'In progress') return 'info'
  return 'idle'
}

function EmptyColumn({ icon, title, text }) {
  return (
    <div className="op-empty">
      <span className="op-empty-icon" aria-hidden="true">{icon}</span>
      <p className="op-empty-title">{title}</p>
      {text ? <p className="op-empty-text">{text}</p> : null}
    </div>
  )
}

function JobButtons({ jobs, onSelect, onAdd, statusKey, searching }) {
  if (!jobs.length) {
    const copy = searching
      ? {
        icon: EMPTY_COPY[statusKey].icon,
        title: `No ${statusKey === 'active' ? 'active' : statusKey} jobs match that search.`,
        text: 'Try another job number, product, or operation.',
      }
      : EMPTY_COPY[statusKey]
    return <EmptyColumn icon={copy.icon} title={copy.title} text={copy.text} />
  }
  return (
    <div className="op-job-list">
      {jobs.map((job) => {
        const good = job.good_total ?? job.processed_total ?? 0
        const planned = job.planned_quantity ?? 0
        const pct = jobProgressPercent(good, planned)
        const openLabel = job.status === 'SUSPENDED' ? 'Resume' : 'Open'
        return (
          <div key={job.id} className="op-job-row">
            <div className="op-job-surface">
              <button type="button" className="op-job" onClick={() => onSelect(job)}>
                <span className="op-job-top">
                  <span className="op-job-number ss-mono" title={job.job_number}>{job.job_number}</span>
                  <StatusBadge tone={statusTone(job)}>{statusLabel(job)}</StatusBadge>
                </span>
                <span className="op-job-product">
                  {job.product_name}
                  {job.operation_name ? ` · ${job.operation_name}` : ''}
                </span>
                <span className="op-job-foot">
                  <span className="op-job-meta tabular-nums">
                    {quantityWithUnit(good, unitLabel(job))}
                    {' / '}
                    {quantityWithUnit(planned, unitLabel(job))}
                  </span>
                  <span className="visually-hidden">
                    {job.station_name || 'No workstation'}
                    {' Planned '}{quantityWithUnit(planned, unitLabel(job))}
                    {' Processed '}{quantityWithUnit(job.processed_total, unitLabel(job))}
                    {' Remaining '}{quantityWithUnit(remainingQuantity(job), unitLabel(job))}
                  </span>
                </span>
                {planned > 0 && (
                  <div
                    className="op-job-progress"
                    role="progressbar"
                    aria-valuenow={pct}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label={`${pct}% of plan recorded`}
                  >
                    <span className="op-job-progress-bar" style={{ width: `${Math.min(100, pct)}%` }} />
                  </div>
                )}
                <span className="visually-hidden">View</span>
              </button>
              <div className="op-job-actions">
                <button type="button" className="btn btn-primary op-job-open" onClick={() => onSelect(job)}>
                  {openLabel}
                  <span className="visually-hidden"> {job.job_number}</span>
                </button>
                {onAdd && job.status !== 'COMPLETED' && (
                  <button type="button" className="btn btn-outline-primary op-add-job" onClick={() => onAdd(job)}>
                    Add <span className="visually-hidden">{job.job_number} to my schedule</span>
                  </button>
                )}
              </div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function reasonsByDisposition(rows) {
  const grouped = {
    FIRST_PASS_GOOD: [], REWORK_REQUIRED: [], REWORK_ACCEPTED: [],
    FIRST_PASS_SCRAP: [], REWORK_SCRAP: [],
  }
  for (const row of rows) {
    for (const category of row.applies_to || []) {
      if (grouped[category]) grouped[category].push(row)
    }
  }
  return grouped
}

function JobPanel({
  job, mode, blocked, startBlocked, canConfigure, stationLabel, stationName, stationCode, workstationId,
  onChangeStation, tab, onTab, now,
  account, accountFetchedAt, interruptions, interruptionsFetchedAt,
  onBack, notice, onStart, onAddSchedule, onPause, onResume, onQuantity, onPlus, onComplete, onSuspend,
  onScrap, onRework, onReworkAccepted, onReworkScrap, onFirstPassAccepted,
  onSwitch, onReason, onRefresh, canCorrectLossReasons,
  onCodeDowntime, onCorrectDowntime, onCorrectScrap,
  onRecordQuality, history, historyError, historyLoading, historyCount,
  quality, qualityReady, qualityError, qualityLoading, qualityEvents, qualityEventsError,
  qualityEventsLoading,
  qualityReasons, qualityReasonsError, learning, onReworkTime,
  performancePanel, performanceFailed, performanceLiveRefreshing, performanceScope, onPerformanceScope,
  shiftProps,
}) {
  const reworkAction = QUALITY_ACTIONS[
    quality && goodByDefault(quality) ? 'rework_completed' : 'rework_required'
  ]
  const explicitPolicy = quality && !goodByDefault(quality)
  const showReworkOutcomes = Boolean(
    quality?.rework_unresolved > 0
    && (mode === 'active' || mode === 'paused')
    && job.status !== 'COMPLETED',
  )
  const sessionOpen = mode === 'active' || mode === 'paused'
  const suspendedView = job.status === 'SUSPENDED' && mode !== 'elsewhere' && mode !== 'done'
  const totals = liveAccount(account, {
    now, fetchedAt: accountFetchedAt, sessionOpen, paused: mode === 'paused',
  })
  const latest = interruptions[0]
  const openRow = latest && !latest.ended_at ? latest : null
  const currentSeconds = mode === 'paused'
    ? interruptionSeconds(openRow, { now, fetchedAt: interruptionsFetchedAt })
    : null
  const workRef = useRef(null)
  useEffect(() => {
    workRef.current?.scrollTo?.({ top: 0 })
  }, [tab])
  if (sessionOpen || suspendedView) {
    return (
      <OperatorCockpit
        job={job}
        mode={sessionOpen ? mode : 'suspended'}
        blocked={blocked}
        startBlocked={startBlocked}
        onStart={onStart}
        canConfigure={canConfigure}
        stationName={stationName || job.station_name}
        stationCode={stationCode || job.station_code}
        onChangeStation={onChangeStation}
        tab={tab}
        onTab={onTab}
        now={now}
        account={account}
        accountFetchedAt={accountFetchedAt}
        interruptions={interruptions}
        interruptionsFetchedAt={interruptionsFetchedAt}
        onBack={onBack}
        notice={notice}
        onPause={onPause}
        onResume={onResume}
        onQuantity={onQuantity}
        onPlus={onPlus}
        onComplete={onComplete}
        onSuspend={onSuspend}
        onScrap={onScrap}
        onRework={onRework}
        onReworkAccepted={onReworkAccepted}
        onReworkScrap={onReworkScrap}
        onFirstPassAccepted={onFirstPassAccepted}
        onSwitch={onSwitch}
        onReason={onReason}
        onRefresh={onRefresh}
        canCorrectLossReasons={canCorrectLossReasons}
        onCodeDowntime={onCodeDowntime}
        onCorrectDowntime={onCorrectDowntime}
        onCorrectScrap={onCorrectScrap}
        history={history}
        historyError={historyError}
        historyLoading={historyLoading}
        historyCount={historyCount}
        quality={quality}
        qualityReady={qualityReady}
        qualityEvents={qualityEvents}
        qualityEventsError={qualityEventsError}
        qualityEventsLoading={qualityEventsLoading}
        learning={learning}
        onReworkTime={onReworkTime}
        performancePanel={performancePanel}
        performanceFailed={performanceFailed}
        performanceLiveRefreshing={performanceLiveRefreshing}
        shiftProps={shiftProps}
        workstationId={workstationId}
        hideChat
        showShiftPill={false}
      />
    )
  }
  return (
    <section className="op-work" ref={workRef}>
      <div className="op-work-toolbar">
        <button type="button" className="btn btn-link op-back px-0" onClick={onBack}>All jobs</button>
        {stationLabel && <p className="op-work-station">{stationLabel}</p>}
      </div>
      <div className="op-panel op-work-card">
        <div className="op-work-head">
          <h2>{itemIdentity(job, 'Production job')}</h2>
          <StatusBadge tone={statusTone(job)}>{statusLabel(job)}</StatusBadge>
        </div>
        {identityDetails(job) && <p className="op-work-product ss-mono" data-testid="operator-job-reference">{identityDetails(job)}</p>}
        {job.operation_name && <p className="op-work-product">{job.operation_name}</p>}
        <p className="op-work-where">{job.station_name || 'No workstation'}</p>
        <p className="op-progress" data-testid="progress">{progressText(job)}</p>
        {notice && <Alert variant="info">{notice}</Alert>}
        <dl className="op-figures op-figures-3">
          <div><dt>Planned</dt><dd>{quantityWithUnit(job.planned_quantity, unitLabel(job))}</dd></div>
          <div><dt>Processed</dt><dd>{quantityWithUnit(job.processed_total, unitLabel(job))}</dd></div>
          <div><dt>Remaining</dt><dd>{quantityWithUnit(remainingQuantity(job), unitLabel(job))}</dd></div>
        </dl>
        <LearningStatus learning={learning} />
        <RunPerformancePanel
          panel={performancePanel}
          failed={performanceFailed}
          liveRefreshing={performanceLiveRefreshing}
          scope={performanceScope}
          onScopeChange={onPerformanceScope}
          unitOfMeasure={unitLabel(job)}
        />
      </div>
      {job.status === 'SUSPENDED' && (
        <p className="op-note-block">This job is suspended. Recorded time stays as it was until the job is started again. Start this job to resume it. The quantity already recorded stays with it.</p>
      )}
      {mode === 'elsewhere' && (
        <Alert variant="warning">This job is already running at another workstation.</Alert>
      )}
      {mode === 'paused' && (
        <div className="op-downtime" data-testid="downtime-status">
          <h3 className="h4">Downtime in progress</h3>
          <p className="mb-1">
            Reason: {job.open_pause?.reason_name || 'none recorded yet'}
          </p>
          {currentSeconds !== null && (
            <p className="mb-1" data-testid="current-interruption">
              Current duration: {durationLabel(currentSeconds)}
            </p>
          )}
          <p className="small mb-0">
            {job.open_pause?.reason
              ? (job.open_pause.classification === 'PLANNED_NON_PRODUCTION'
                ? 'A planned reason does not reduce availability until the calendar confirms it.'
                : 'This coded downtime counts against availability and True OEE.')
              : 'Record a reason so downtime counts against availability. Until then it stays unclassified.'}
          </p>
        </div>
      )}
      {mode === 'active' && latest?.ended_at && (
        <p data-testid="last-interruption">
          Last recorded interruption: {durationLabel(latest.duration_seconds)}
          {latest.reason?.name ? `, ${latest.reason.name}` : ', no reason recorded'}
        </p>
      )}
      {mode === 'done' && (
        <>
          <p role="status" data-testid="job-finished-banner">
            This job is finished. It cannot be changed here.
          </p>
          {job.processed_total < 1 && (
            <p className="op-note-block">Quality is recorded after units are processed.</p>
          )}
          {job.processed_total > 0 && (
            <>
              {qualityLoading && <Loading label="Loading quality" />}
              {qualityError && <ErrorAlert error={qualityError} onRetry={onRefresh} />}
              {qualityReasonsError && <ErrorAlert error={qualityReasonsError} onRetry={onRefresh} />}
              {!qualityLoading && quality && (
                <QualitySummary account={quality} compact />
              )}
            </>
          )}
        </>
      )}
      <div className="op-tabs">
        <div className="op-tablist" role="group" aria-label="Job sections">
          <Button type="button" variant={tab === 'work' ? 'primary' : 'outline-primary'} aria-current={tab === 'work' ? 'true' : undefined} onClick={() => onTab('work')}>Work</Button>
          <Button type="button" variant={tab === 'history' ? 'primary' : 'outline-primary'} aria-current={tab === 'history' ? 'true' : undefined} onClick={() => onTab('history')}>History</Button>
        </div>
        <Button type="button" variant="outline-secondary" onClick={onRefresh}>Refresh</Button>
      </div>
      {tab === 'work' && (
        <>
          {mode === 'start' && (
            <div className="op-actions op-primary">
              <Button type="button" variant="success" className="op-start" onClick={onStart} disabled={startBlocked}>Start</Button>
              <Button type="button" variant="outline-primary" onClick={onAddSchedule} disabled={blocked}>
                Add to my schedule <span className="visually-hidden">{job.job_number}</span>
              </Button>
            </div>
          )}
          {(mode === 'active' || mode === 'paused') && (
            <>
              <div className="op-actions op-actions-row op-primary" role="group" aria-label="Production actions">
                {mode === 'active' && (
                  <>
                    <Button type="button" variant="primary" onClick={onQuantity} disabled={blocked}>Record output</Button>
                    <Button type="button" variant="warning" onClick={onPause} disabled={blocked}>Report downtime</Button>
                    {job.quantity_mode === 'SINGLE_UNIT' && (
                      <Button type="button" variant="outline-primary" onClick={onPlus} disabled={blocked}>+1</Button>
                    )}
                  </>
                )}
                {mode === 'paused' && (
                  <Button type="button" variant="success" onClick={onResume} disabled={startBlocked}>Resume production</Button>
                )}
                {explicitPolicy && (
                  <Button
                    type="button"
                    variant="outline-primary"
                    onClick={onFirstPassAccepted}
                    disabled={blocked || !qualityReady
                      || qualityAvailable(quality, QUALITY_ACTIONS.first_pass_accepted) < 1}
                  >
                    First-pass accepted
                  </Button>
                )}
                <Button
                  type="button"
                  variant="outline-danger"
                  onClick={onScrap}
                  disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.scrap) < 1}
                >
                  Record scrap
                </Button>
                <Button
                  type="button"
                  variant="outline-primary"
                  onClick={onRework}
                  disabled={blocked || !qualityReady || qualityAvailable(quality, reworkAction) < 1}
                >
                  Record rework
                </Button>
                {showReworkOutcomes && (
                  <>
                    <Button
                      type="button"
                      variant="outline-primary"
                      onClick={onReworkAccepted}
                      disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.rework_accepted) < 1}
                    >
                      Rework accepted
                    </Button>
                    <Button
                      type="button"
                      variant="outline-danger"
                      onClick={onReworkScrap}
                      disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.rework_scrap) < 1}
                    >
                      Rework scrap
                    </Button>
                  </>
                )}
                {mode === 'active' && learning && !learning.open_rework && (
                  <Button type="button" variant="outline-primary" onClick={() => onReworkTime('/learning/rework-time/start/')} disabled={blocked}>
                    Start rework time
                  </Button>
                )}
                {sessionOpen && learning?.open_rework && (
                  <Button type="button" variant="outline-primary" onClick={() => onReworkTime('/learning/rework-time/end/')} disabled={blocked}>
                    End rework time
                  </Button>
                )}
                {mode === 'paused' && !job.open_pause?.reason && (
                  <Button type="button" variant="outline-primary" onClick={onReason} disabled={blocked}>Choose a reason</Button>
                )}
              </div>
              <div className="op-actions op-actions-row op-secondary" role="group" aria-label="Job actions">
                <Button type="button" variant="outline-secondary" onClick={onSuspend} disabled={blocked}>Suspend job</Button>
                <Button type="button" variant="outline-secondary" onClick={onComplete} disabled={blocked}>Complete job</Button>
                <Button type="button" variant="outline-secondary" onClick={onSwitch} disabled={blocked}>Switch job</Button>
              </div>
            </>
          )}
          {mode !== 'done' && job.processed_total < 1 && (
            <p className="op-note-block">Quality is recorded after units are processed.</p>
          )}
          {mode !== 'done' && job.processed_total > 0 && (
            <>
              {qualityLoading && <Loading label="Loading quality" />}
              {qualityError && <ErrorAlert error={qualityError} onRetry={onRefresh} />}
              {qualityReasonsError && <ErrorAlert error={qualityReasonsError} onRetry={onRefresh} />}
              {!qualityLoading && quality && (
                <QualitySummary account={quality} compact />
              )}
            </>
          )}
        </>
      )}
      {totals && (
        <section className="op-panel op-time" aria-labelledby="recorded-time-heading">
          <h3 id="recorded-time-heading">Recorded time</h3>
          <dl className="op-figures op-figures-3">
            <div>
              <dt>Session elapsed</dt>
              <dd data-testid="recorded-elapsed">{durationLabel(totals.elapsed)}</dd>
            </div>
            <div>
              <dt>Recorded interruption</dt>
              <dd data-testid="recorded-interruption">{durationLabel(totals.interruption)}</dd>
            </div>
            <div>
              <dt>Net productive</dt>
              <dd data-testid="recorded-net">{durationLabel(totals.net)}</dd>
            </div>
          </dl>
          <p className="small text-body-secondary mb-0">
            Taken from the production events. Suspended and inactive periods are not included.
            Coded unplanned downtime counts against availability. Planned and uncoded pauses do not until confirmed.
          </p>
        </section>
      )}
      {tab === 'history' && (
        <>
          <History events={history} loading={historyLoading} error={historyError} />
          {job.processed_total > 0 && (
            <>
              <h3 className="h5 mt-4">Quality history</h3>
              {qualityEventsError && <ErrorAlert error={qualityEventsError} onRetry={onRefresh} />}
              {qualityEventsLoading && <Loading label="Loading quality history" />}
              {!qualityEventsLoading && (
                <QualityHistory
                  events={qualityEvents}
                  goodByDefaultPolicy={quality ? goodByDefault(quality) : false}
                />
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}

function History({ events, loading, error }) {
  if (loading) return <Loading label="Loading history" />
  if (error) return <ErrorAlert error={error} />
  if (!events.length) return <p>Nothing has been recorded for this job yet.</p>
  return (
    <ol className="list-unstyled">
      {events.map((event) => <li key={event.id} className="mb-2">{describeEvent(event)}</li>)}
    </ol>
  )
}

function QuantityDialog({ dialog, job, sessionId, busy, onDismiss, onChange, onSubmit }) {
  const titleId = useId()
  const sending = useRef(false)
  const open = dialog?.type === 'quantity'
  if (!open || !job) return null
  const value = dialog.digits === '' ? null : Number(dialog.digits)
  const preview = outputPreview({
    method: dialog.method,
    digits: dialog.digits,
    processed: job.processed_total,
    planned: job.planned_quantity,
  })
  function press(key) {
    onChange((current) => {
      if (key === 'clear') return { ...current, digits: '', error: '', confirm: false }
      if (key === 'back') return { ...current, digits: current.digits.slice(0, -1), error: '', confirm: false }
      if (current.digits.length >= 7) return current
      return { ...current, digits: `${current.digits}${key}`, error: '', confirm: false }
    })
  }
  async function submit(confirmed) {
    if (sending.current || busy) return
    const problem = quantityProblem({ method: dialog.method, value, processed: job.processed_total })
    if (problem) {
      onChange((current) => ({ ...current, error: problem }))
      return
    }
    const occurredAt = dialog.occurredAt || clock.now().toISOString()
    const over = wouldExceedPlan({
      method: dialog.method, value, processed: job.processed_total, planned: job.planned_quantity,
    })
    if (over && !confirmed) {
      onChange((current) => ({ ...current, confirm: true, occurredAt, error: '' }))
      return
    }
    if (!sessionId) return
    sending.current = true
    try {
      await onSubmit({
        session: sessionId,
        method: dialog.method,
        value,
        context: 'DURING_JOB',
        confirm_over_production: Boolean(confirmed),
      }, occurredAt)
    } finally {
      sending.current = false
    }
  }
  return (
    <Modal open={open} className="op-dialog op-dialog-compact" labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">Record output</h1>
      <div role="tablist" aria-label="Quantity entry" className="d-flex gap-2 mb-2 op-dialog-tabs">
        <Button type="button" role="tab" aria-selected={dialog.method === 'ADDITIONAL'} variant={dialog.method === 'ADDITIONAL' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'ADDITIONAL', error: '', confirm: false }))}>
          Add units
        </Button>
        <Button type="button" role="tab" aria-selected={dialog.method === 'CUMULATIVE'} variant={dialog.method === 'CUMULATIVE' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'CUMULATIVE', error: '', confirm: false }))}>
          Total so far
        </Button>
      </div>
      <dl className="op-figures op-figures-4 op-dialog-stats">
        <div><dt>Planned</dt><dd>{preview.planned}</dd></div>
        <div><dt>Already recorded</dt><dd>{preview.recorded}</dd></div>
        <div><dt>Quantity entered</dt><dd data-testid="quantity-entry">{dialog.digits || '0'}</dd></div>
        <div><dt>Expected new total</dt><dd data-testid="expected-total">{preview.expected ?? '—'}</dd></div>
      </dl>
      <div className="op-pad op-pad-compact">
        {['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'back'].map((key) => (
          <Button key={key} type="button" variant="outline-secondary" className="op-pad-key" onClick={() => press(key)}>
            {key === 'clear' ? 'Clear' : key === 'back' ? 'Delete' : key}
          </Button>
        ))}
      </div>
      {dialog.error && <Alert variant="danger">{dialog.error}</Alert>}
      {dialog.confirm && (
        <Alert variant="warning">
          This would go above the plan of {quantityWithUnit(job.planned_quantity, unitLabel(job))}.
          Confirm only if that quantity is right.
        </Alert>
      )}
      <div className="op-dialog-actions">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus>Cancel</Button>
        {dialog.confirm ? (
          <Button type="button" variant="warning" disabled={busy} onClick={() => submit(true)}>Confirm quantity</Button>
        ) : (
          <Button type="button" variant="primary" disabled={busy} onClick={() => submit(false)}>Save quantity</Button>
        )}
      </div>
    </Modal>
  )
}

function CompleteDialog({ dialog, job, pullStep, sessionId, busy, onDismiss, onChange, onSubmit }) {
  const titleId = useId()
  const sending = useRef(false)
  const open = dialog?.type === 'complete'
  if (!open || !job) return null
  const preview = completionPreview({
    processed: job.processed_total,
    planned: job.planned_quantity,
    finalMethod: dialog.method,
    finalValue: dialog.digits,
  })
  const additional = dialog.digits === '' ? null : (
    dialog.method === 'CUMULATIVE' ? preview.total - job.processed_total : Number(dialog.digits)
  )
  async function submit(confirmed) {
    if (sending.current || busy) return
    if (preview.error) {
      onChange((current) => ({ ...current, error: preview.error }))
      return
    }
    if (preview.empty && !pullStep) {
      onChange((current) => ({ ...current, error: 'Record a quantity before completing, or enter a final quantity.' }))
      return
    }
    if (!pullStep && preview.short && !dialog.reason.trim()) {
      onChange((current) => ({ ...current, error: 'Enter a reason to finish below the plan.' }))
      return
    }
    const occurredAt = dialog.occurredAt || clock.now().toISOString()
    if (preview.over && !confirmed) {
      onChange((current) => ({ ...current, confirm: true, error: '', occurredAt }))
      return
    }
    if (!sessionId) return
    const fields = {
      session: sessionId,
      confirm_over_production: Boolean(confirmed || preview.over),
    }
    if (dialog.digits !== '') fields.final_quantity = { method: dialog.method, value: Number(dialog.digits) }
    if (!pullStep && dialog.reason.trim()) fields.short_close_reason = dialog.reason.trim()
    sending.current = true
    try {
      await onSubmit(fields, occurredAt)
    } finally {
      sending.current = false
    }
  }
  return (
    <Modal open={open} labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">{pullStep ? `Complete Step ${pullStep}` : 'Complete job'}</h1>
      {pullStep && <p>This ends this workstation session. If more units remain for this step, you can pull it again when work is ready.</p>}
      <dl className="op-figures">
        <div><dt>Planned</dt><dd>{quantityWithUnit(job.planned_quantity, unitLabel(job))}</dd></div>
        <div><dt>Already processed</dt><dd>{quantityWithUnit(job.processed_total, unitLabel(job))}</dd></div>
        <div><dt>Additional quantity</dt><dd data-testid="complete-additional">{additional ?? 'None'}</dd></div>
        <div><dt>Expected final processed quantity</dt><dd data-testid="expected-final">{preview.error ? '—' : preview.total}</dd></div>
      </dl>
      <p>
        Leaving the additional quantity blank keeps the {quantityWithUnit(job.processed_total, unitLabel(job))} already recorded. It does not remove output.
      </p>
      <div role="tablist" aria-label="Final quantity" className="d-flex gap-2 mb-2">
        <Button type="button" role="tab" aria-selected={dialog.method === 'ADDITIONAL'} variant={dialog.method === 'ADDITIONAL' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'ADDITIONAL' }))}>Add units</Button>
        <Button type="button" role="tab" aria-selected={dialog.method === 'CUMULATIVE'} variant={dialog.method === 'CUMULATIVE' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'CUMULATIVE' }))}>Total so far</Button>
      </div>
      <Form.Group className="mb-3" controlId="final-quantity">
        <Form.Label>Final quantity, if you have one</Form.Label>
        <Form.Control inputMode="numeric" value={dialog.digits} onChange={(event) => {
          const digits = event.target.value.replace(/\D/g, '').slice(0, 7)
          onChange((current) => ({ ...current, digits, error: '', confirm: false }))
        }} />
      </Form.Group>
      {!pullStep && preview.short && (
        <Form.Group className="mb-3" controlId="short-reason">
          <Form.Label>Reason for finishing below the plan</Form.Label>
          <Form.Control value={dialog.reason} maxLength={200} onChange={(event) => onChange((current) => ({
            ...current, reason: event.target.value, error: '',
          }))} />
        </Form.Group>
      )}
      {dialog.error && <Alert variant="danger">{dialog.error}</Alert>}
      {dialog.confirm && (
        <Alert variant="warning">
          Finishing would go above the plan of {quantityWithUnit(job.planned_quantity, unitLabel(job))}.
          Confirm only if that is right.
        </Alert>
      )}
      <div className="op-dialog-actions">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus>Cancel</Button>
        {dialog.confirm ? (
          <Button type="button" variant="warning" disabled={busy} onClick={() => submit(true)}>Confirm and complete</Button>
        ) : (
          <Button type="button" variant="success" disabled={busy} onClick={() => submit(false)}>{pullStep ? 'Complete step' : 'Complete'}</Button>
        )}
      </div>
    </Modal>
  )
}

function SuspendDialog({ dialog, job, station, reasons, loading, error, busy, onDismiss, onChange, onSubmit }) {
  const titleId = useId()
  const sending = useRef(false)
  if (!dialog || !job) return null
  const other = reasons.find((reason) => reason.code === 'S-OTH')
  const freeTextOnly = !loading && !reasons.length
  const otherChosen = Boolean(other && dialog.reasonId === other.id)
  const showText = freeTextOnly || otherChosen
  async function submit() {
    if (sending.current || busy) return
    const sessionId = sessionIdFor(job, station)
      || (typeof job.current_session === 'object' ? job.current_session?.id : job.current_session)
    if (!sessionId) return
    const text = (dialog.reasonText || '').trim()
    if (freeTextOnly) {
      if (!text) {
        onChange((current) => current && ({ ...current, error: 'Enter a reason.' }))
        return
      }
      sending.current = true
      try {
        await onSubmit({ session: sessionId, reason_text: text }, dialog.occurredAt)
      } finally {
        sending.current = false
      }
      return
    }
    if (!dialog.reasonId) {
      onChange((current) => current && ({ ...current, error: 'Choose a reason.' }))
      return
    }
    if (otherChosen && !text) {
      onChange((current) => current && ({ ...current, error: 'Enter a short reason.' }))
      return
    }
    sending.current = true
    try {
      const body = { session: sessionId, reason: dialog.reasonId }
      if (otherChosen) body.reason_text = text
      await onSubmit(body, dialog.occurredAt)
    } finally {
      sending.current = false
    }
  }
  return (
    <Modal open labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">Suspend job</h1>
      <p>This job can be resumed later. Suspending it does not finish the job, and it does not remove the quantity already recorded.</p>
      <dl className="op-figures">
        {readableReference(job.job_number) && <div><dt>Job number</dt><dd>{readableReference(job.job_number)}</dd></div>}
        <div>
          <dt>Processed quantity</dt>
          <dd data-testid="suspend-processed">{quantityWithUnit(job.processed_total, unitLabel(job))}</dd>
        </div>
      </dl>
      {loading && <Loading label="Loading reasons" />}
      {error && <ErrorAlert error={error} />}
      {freeTextOnly && (
        <p>Type why this job is stopping. Standard reasons will appear once a supervisor configures them.</p>
      )}
      {!freeTextOnly && (
        <Form.Group className="mb-3" controlId="suspend-reason">
          <Form.Label>Reason</Form.Label>
          <Form.Select
            value={dialog.reasonId}
            onChange={(event) => onChange((current) => current && ({
              ...current, reasonId: event.target.value, error: '',
            }))}
          >
            <option value="">Choose a reason</option>
            {reasons.map((reason) => (
              <option key={reason.id} value={reason.id}>{reason.name}</option>
            ))}
          </Form.Select>
        </Form.Group>
      )}
      {showText && (
        <Form.Group className="mb-3" controlId="suspend-reason-text">
          <Form.Label>{freeTextOnly ? 'Reason' : 'Details'}</Form.Label>
          <Form.Control
            value={dialog.reasonText || ''}
            onChange={(event) => onChange((current) => current && ({
              ...current, reasonText: event.target.value, error: '',
            }))}
            autoFocus={freeTextOnly}
          />
        </Form.Group>
      )}
      {dialog.error && <Alert variant="danger">{dialog.error}</Alert>}
      <div className="op-dialog-actions">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus={!freeTextOnly}>Cancel</Button>
        <Button type="button" variant="primary" disabled={busy} onClick={submit}>Confirm suspend</Button>
      </div>
    </Modal>
  )
}

function ReasonDialog({ open, reasons, loading, error, busy, onSkip, onChoose }) {
  const titleId = useId()
  if (!open) return null
  return (
    <Modal open={open} labelledBy={titleId} onDismiss={onSkip}>
      <h1 id={titleId} className="h4">Report downtime</h1>
      <p>Choose why production stopped. You can skip and assign a reason later from the Downtime by reason card. Supervisors can correct a saved reason if it was wrong.</p>
      {loading && <Loading label="Loading reasons" />}
      {error && <ErrorAlert error={error} />}
      {!loading && !reasons.length && <p>No reasons are available yet. A supervisor can allow them.</p>}
      <div className="op-actions mb-3">
        {reasons.map((reason) => (
          <Button key={reason.id} type="button" variant="outline-primary" disabled={busy} onClick={() => onChoose(reason.id)}>
            {reason.name}
          </Button>
        ))}
      </div>
      <Button type="button" variant="outline-secondary" onClick={onSkip} autoFocus>Skip for now</Button>
    </Modal>
  )
}

function SwitchDialog({ dialog, busy, onDismiss, onConfirm }) {
  const titleId = useId()
  if (!dialog) return null
  return (
    <Modal open labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">Switch job</h1>
      <p>{dialog.otherNumber} will be suspended. Start {readableReference(dialog.job.job_number) || itemIdentity(dialog.job)}?</p>
      <div className="op-dialog-actions">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus>Cancel</Button>
        <Button type="button" variant="primary" disabled={busy} onClick={onConfirm}>Start {readableReference(dialog.job.job_number) || itemIdentity(dialog.job)}</Button>
      </div>
    </Modal>
  )
}
