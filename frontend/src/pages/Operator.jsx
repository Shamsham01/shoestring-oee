import { useEffect, useId, useRef, useState } from 'react'
import { Alert, Button, Form } from 'react-bootstrap'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, pageRows } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { hasAnyRole, ROLES } from '../auth/roles'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { clock } from '../operator/clock'
import QualityPanel from '../operator/QualityPanel'
import { loadStation, saveStation } from '../operator/queue'
import { useCommandQueue } from '../operator/useCommandQueue'
import {
  completionPreview,
  describeEvent,
  durationLabel,
  interruptionSeconds,
  liveAccount,
  orderJobs,
  panelMode,
  progressText,
  quantityProblem,
  sessionIdFor,
  statusLabel,
  wouldExceedPlan,
} from '../operator/words'
import '../operator/operator.css'

const SUPERVISOR = [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR]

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
  queryClient.invalidateQueries({ queryKey: ['events', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['job-time', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['interruptions', result.job.id] })
  if (result.quality) queryClient.setQueryData(['quality', result.job.id], result.quality)
  queryClient.invalidateQueries({ queryKey: ['quality', result.job.id] })
  queryClient.invalidateQueries({ queryKey: ['quality-events', result.job.id] })
}

function Modal({ open, labelledBy, children, onDismiss }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return undefined
    if (open && !dialog.open) dialog.showModal()
    else if (!open && dialog.open) dialog.close()
    return undefined
  }, [open])
  return (
    <dialog ref={ref} aria-labelledby={labelledBy} onClose={onDismiss}>
      {children}
    </dialog>
  )
}

export default function Operator() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const canConfigure = hasAnyRole(user, SUPERVISOR)
  const [station, setStation] = useState(() => loadStation(localStorage))
  const [picking, setPicking] = useState(false)
  const showPicker = picking || (canConfigure && !station)
  const [selectedId, setSelectedId] = useState(null)
  const [tab, setTab] = useState('work')
  const [scan, setScan] = useState('')
  const [scanError, setScanError] = useState('')
  const [search, setSearch] = useState('')
  const [debounced, setDebounced] = useState('')
  const [stationSearch, setStationSearch] = useState('')
  const [dialog, setDialog] = useState(null)
  const [now, setNow] = useState(() => Date.now())
  const stationRef = useRef(station)
  stationRef.current = station

  const commands = useCommandQueue({
    username: user?.username,
    onSessionEnd: () => queryClient.setQueryData(['auth', 'me'], null),
    onRefresh: () => {
      queryClient.invalidateQueries({ queryKey: ['station'] })
      queryClient.invalidateQueries({ queryKey: ['job'] })
    },
    onSuccess: (result) => applyResult(queryClient, stationRef.current, result),
  })

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search.trim()), 300)
    return () => clearTimeout(timer)
  }, [search])

  const stationQuery = useQuery({
    queryKey: ['station', station?.id],
    queryFn: ({ signal }) => api.station(station.id, signal),
    enabled: Boolean(station?.id) && !showPicker,
  })
  const cellQuery = useQuery({
    queryKey: ['jobs', 'cell', stationQuery.data?.cell],
    queryFn: ({ signal }) => api.jobs({
      status: 'open', cell: stationQuery.data.cell, page_size: 50,
    }, signal),
    enabled: Boolean(stationQuery.data?.cell) && !debounced && !showPicker,
  })
  const searchQuery = useQuery({
    queryKey: ['jobs', 'search', debounced],
    queryFn: ({ signal }) => api.jobs({ status: 'open', search: debounced, page_size: 50 }, signal),
    enabled: Boolean(debounced) && !showPicker,
  })
  const jobQuery = useQuery({
    queryKey: ['job', selectedId],
    queryFn: ({ signal }) => api.job(selectedId, signal),
    enabled: Boolean(selectedId),
  })
  const historyQuery = useQuery({
    queryKey: ['events', selectedId],
    queryFn: ({ signal }) => api.events(selectedId, signal),
    enabled: Boolean(selectedId) && tab === 'history',
  })
  const stationList = useQuery({
    queryKey: ['stations', stationSearch],
    queryFn: ({ signal }) => api.stations({ search: stationSearch, page_size: 100 }, signal),
    enabled: showPicker && canConfigure,
  })
  const reasonsQuery = useQuery({
    queryKey: ['reasons', 'PAUSE'],
    queryFn: ({ signal }) => api.reasons(signal),
    enabled: dialog?.type === 'reason',
  })

  const detail = stationQuery.data
  const job = jobQuery.data
  const mode = job ? panelMode(job, detail) : 'start'

  useEffect(() => {
    const ticking = mode === 'active' || mode === 'paused'
    const timer = setInterval(() => setNow(Date.now()), ticking ? 1000 : 30000)
    return () => clearInterval(timer)
  }, [mode])

  const timeQuery = useQuery({
    queryKey: ['job-time', selectedId],
    queryFn: ({ signal }) => api.jobTime(selectedId, signal),
    enabled: Boolean(selectedId) && Boolean(job) && job.status !== 'NOT_STARTED',
    refetchInterval: mode === 'active' || mode === 'paused' ? 5000 : false,
  })
  const interruptionsQuery = useQuery({
    queryKey: ['interruptions', selectedId],
    queryFn: ({ signal }) => api.interruptions({ job: selectedId, page_size: 5 }, signal),
    enabled: Boolean(selectedId) && Boolean(job) && job.status !== 'NOT_STARTED',
    refetchInterval: mode === 'paused' ? 5000 : false,
  })
  const qualityReady = Boolean(selectedId) && Boolean(job) && job.processed_total > 0 && tab === 'quality'
  const qualityQuery = useQuery({
    queryKey: ['quality', selectedId],
    queryFn: ({ signal }) => api.jobQuality(selectedId, signal),
    enabled: qualityReady,
  })
  const qualityEventsQuery = useQuery({
    queryKey: ['quality-events', selectedId],
    queryFn: ({ signal }) => api.qualityEvents(selectedId, signal),
    enabled: qualityReady,
  })
  const qualityReasonsQuery = useQuery({
    queryKey: ['quality-reasons'],
    queryFn: ({ signal }) => api.qualityReasons({}, signal),
    enabled: qualityReady,
  })

  const blocked = commands.items.length > 0 || Boolean(commands.busyKey)
  const waiting = commands.items.length

  function chooseStation(next) {
    saveStation(localStorage, next)
    setStation({ id: next.id, code: next.code, name: next.name, cell: next.cell ?? null })
    setPicking(false)
    setSelectedId(null)
  }

  function selectJob(next) {
    queryClient.setQueryData(['job', next.id], next)
    setSelectedId(next.id)
    setTab('work')
    setScanError('')
  }

  async function onScan(event) {
    event.preventDefault()
    const code = scan.trim()
    if (!code) return
    try {
      selectJob(await api.jobByCode(code))
      setScan('')
    } catch (error) {
      setScanError(error.message || 'That job was not found.')
    }
  }

  async function startJob(target) {
    const current = detail?.current_session
    if (current && current.job !== target.id && (current.state === 'ACTIVE' || current.state === 'PAUSED')) {
      const other = (detail.unfinished_jobs ?? []).find((item) => item.id === current.job)
      setDialog({ type: 'switch', job: target, otherNumber: other?.job_number || 'the current job' })
      return
    }
    const outcome = await commands.perform('/production/start/', {
      station: station.id, job: target.id, trigger: 'MANUAL',
    })
    if (outcome.ok) setDialog(null)
  }

  async function runSession(path) {
    const session = sessionIdFor(job, detail)
    if (!session) return null
    return commands.perform(path, { session })
  }

  const groups = orderJobs(detail?.unfinished_jobs ?? [], pageRows(cellQuery.data), station?.id)
  const searchRows = pageRows(searchQuery.data)

  if (!user) return <Loading label="Checking your session" />

  return (
    <div className="operator">
      <h1>Operator</h1>
      <p className="mb-2">Signed in as {user.display_name}.</p>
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

      {showPicker && canConfigure && (
        <WorkstationPicker
          search={stationSearch}
          onSearch={setStationSearch}
          rows={pageRows(stationList.data)}
          loading={stationList.isPending}
          error={stationList.error}
          onChoose={chooseStation}
          onCancel={station ? () => setPicking(false) : null}
        />
      )}

      {!station && !canConfigure && (
        <Alert variant="info">
          Ask a supervisor to choose the workstation on this device.
        </Alert>
      )}

      {station && !showPicker && (
        <>
          <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
            <p className="mb-0">
              Workstation {detail?.name || station.name} ({detail?.code || station.code})
            </p>
            {canConfigure && (
              <Button type="button" variant="outline-secondary" onClick={() => setPicking(true)}>
                Change workstation
              </Button>
            )}
          </div>
          {stationQuery.isPending && <Loading label="Loading workstation" />}
          {stationQuery.error && <ErrorAlert error={stationQuery.error} onRetry={() => stationQuery.refetch()} />}

          {!selectedId && detail && (
            <JobList
              scan={scan}
              onScanChange={setScan}
              onScan={onScan}
              scanError={scanError}
              search={search}
              onSearch={setSearch}
              searching={Boolean(debounced)}
              searchRows={searchRows}
              searchError={searchQuery.error}
              groups={groups}
              onSelect={selectJob}
            />
          )}

          {selectedId && job && (
            <JobPanel
              job={job}
              mode={mode}
              blocked={blocked}
              tab={tab}
              onTab={setTab}
              now={now}
              account={timeQuery.data}
              accountFetchedAt={timeQuery.dataUpdatedAt}
              interruptions={pageRows(interruptionsQuery.data)}
              interruptionsFetchedAt={interruptionsQuery.dataUpdatedAt}
              onBack={() => setSelectedId(null)}
              onStart={() => startJob(job)}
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
              onResume={() => runSession('/production/resume/')}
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
              })}
              onSwitch={() => setSelectedId(null)}
              onReason={() => setDialog({
                type: 'reason',
                session: sessionIdFor(job, detail),
                pauseEvent: job.open_pause?.pause_event,
              })}
              onRefresh={() => {
                jobQuery.refetch()
                stationQuery.refetch()
                if (tab === 'quality') {
                  qualityQuery.refetch()
                  qualityEventsQuery.refetch()
                }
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
              qualityError={qualityQuery.error}
              qualityLoading={qualityQuery.isPending || qualityEventsQuery.isPending || qualityReasonsQuery.isPending}
              qualityEvents={pageRows(qualityEventsQuery.data)}
              qualityEventsError={qualityEventsQuery.error}
              qualityReasons={reasonsByDisposition(pageRows(qualityReasonsQuery.data))}
              qualityReasonsError={qualityReasonsQuery.error}
            />
          )}
          {selectedId && jobQuery.isPending && !job && <Loading label="Loading job" />}
          {selectedId && jobQuery.error && <ErrorAlert error={jobQuery.error} onRetry={() => jobQuery.refetch()} />}
        </>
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
        sessionId={job ? sessionIdFor(job, detail) : null}
        busy={blocked}
        onDismiss={() => setDialog(null)}
        onChange={setDialog}
        onSubmit={async (fields, occurredAt) => {
          const outcome = await commands.perform('/production/complete/', fields, occurredAt)
          if (outcome.kind === 'confirm') setDialog((current) => current && ({ ...current, confirm: true }))
          else if (outcome.kind === 'short_close') {
            setDialog((current) => current && ({
              ...current, error: 'A reason is required to finish below the plan.',
            }))
          } else {
            setDialog(null)
          }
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
    </div>
  )
}

function WorkstationPicker({ search, onSearch, rows, loading, error, onChoose, onCancel }) {
  return (
    <section>
      <h2 className="h4">Choose a workstation</h2>
      <p>This choice stays on this device. The server checks it on every action.</p>
      <Form.Group className="mb-3" controlId="station-search">
        <Form.Label>Search workstations</Form.Label>
        <Form.Control value={search} onChange={(event) => onSearch(event.target.value)} />
      </Form.Group>
      {loading && <Loading label="Loading workstations" />}
      {error && <ErrorAlert error={error} />}
      <div className="op-actions">
        {rows.map((row) => (
          <Button key={row.id} type="button" variant="outline-primary" className="op-job" onClick={() => onChoose(row)}>
            {row.name} ({row.code})
          </Button>
        ))}
      </div>
      {onCancel && (
        <Button type="button" variant="link" className="mt-3" onClick={onCancel}>Keep the current workstation</Button>
      )}
    </section>
  )
}

function JobList({
  scan, onScanChange, onScan, scanError, search, onSearch, searching, searchRows, searchError, groups, onSelect,
}) {
  return (
    <section>
      <Form onSubmit={onScan} className="mb-3">
        <Form.Group controlId="scan-job">
          <Form.Label>Job number or scan</Form.Label>
          <Form.Control
            value={scan}
            autoFocus
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="go"
            onChange={(event) => onScanChange(event.target.value)}
          />
        </Form.Group>
        <p className="small text-body-secondary mb-2">Finding a job selects it. It does not start the job.</p>
        <Button type="submit">Find job</Button>
      </Form>
      {scanError && <Alert variant="danger">{scanError}</Alert>}
      <Form.Group className="mb-3" controlId="job-search">
        <Form.Label>Search jobs</Form.Label>
        <Form.Control type="search" value={search} onChange={(event) => onSearch(event.target.value)} />
      </Form.Group>
      {searching ? (
        <>
          {searchError && <ErrorAlert error={searchError} />}
          <JobButtons jobs={searchRows} onSelect={onSelect} empty="No open jobs match that search." />
          {searchRows.length === 50 && <p>Showing the first 50 matches. Type more of the job number.</p>}
        </>
      ) : (
        <>
          <h2 className="h5">At this workstation</h2>
          <JobButtons jobs={groups.assigned} onSelect={onSelect} empty="No open jobs are assigned here." />
          {groups.worked.length > 0 && (
            <>
              <h2 className="h5 mt-3">Also worked here</h2>
              <JobButtons jobs={groups.worked} onSelect={onSelect} />
            </>
          )}
          {groups.cell.length > 0 && (
            <>
              <h2 className="h5 mt-3">Other jobs in this cell</h2>
              <JobButtons jobs={groups.cell} onSelect={onSelect} />
            </>
          )}
        </>
      )}
    </section>
  )
}

function JobButtons({ jobs, onSelect, empty }) {
  if (!jobs.length) return empty ? <p>{empty}</p> : null
  return (
    <div className="op-actions">
      {jobs.map((job) => (
        <Button key={job.id} type="button" variant="outline-primary" className="op-job text-start" onClick={() => onSelect(job)}>
          <span className="d-block fw-semibold">{job.job_number}</span>
          <span className="d-block small">{job.product_name} · {job.operation_name}</span>
          <span className="d-block small">{statusLabel(job)} · {progressText(job)}</span>
        </Button>
      ))}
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
  job, mode, blocked, tab, onTab, now, account, accountFetchedAt, interruptions, interruptionsFetchedAt,
  onBack, onStart, onPause, onResume, onQuantity, onPlus, onComplete, onSwitch, onReason, onRefresh,
  onRecordQuality, history, historyError, historyLoading,
  quality, qualityError, qualityLoading, qualityEvents, qualityEventsError, qualityReasons, qualityReasonsError,
}) {
  const sessionOpen = mode === 'active' || mode === 'paused'
  const totals = liveAccount(account, {
    now, fetchedAt: accountFetchedAt, sessionOpen, paused: mode === 'paused',
  })
  const latest = interruptions[0]
  const openRow = latest && !latest.ended_at ? latest : null
  const currentSeconds = mode === 'paused'
    ? interruptionSeconds(openRow, { now, fetchedAt: interruptionsFetchedAt })
    : null
  return (
    <section>
      <Button type="button" variant="link" className="px-0" onClick={onBack}>All jobs</Button>
      <h2 className="h3">{job.job_number}</h2>
      <p className="mb-1">{job.product_name} · {job.operation_name}</p>
      <p className="op-progress mb-1" data-testid="progress">{progressText(job)}</p>
      <p>{statusLabel(job)}</p>
      {job.status === 'SUSPENDED' && (
        <p>This job is suspended. Recorded time stays as it was until the job is started again.</p>
      )}
      {totals && (
        <section aria-labelledby="recorded-time-heading">
          <h3 id="recorded-time-heading" className="h5">Recorded time</h3>
          <p className="mb-1" data-testid="recorded-elapsed">
            Session elapsed: {durationLabel(totals.elapsed)}
          </p>
          <p className="mb-1" data-testid="recorded-interruption">
            Recorded interruption: {durationLabel(totals.interruption)}
          </p>
          <p className="mb-1" data-testid="recorded-net">
            Net productive: {durationLabel(totals.net)}
          </p>
          <p className="small text-body-secondary">
            Taken from the production events. Suspended and inactive periods are not included.
            A recorded interruption is not a confirmed availability loss. Its classification stays unverified.
          </p>
        </section>
      )}
      {mode === 'elsewhere' && (
        <Alert variant="warning">This job is already running at another workstation.</Alert>
      )}
      {mode === 'paused' && (
        <div data-testid="pause-status">
          <p className="mb-1">Paused{job.open_pause?.reason_name ? `: ${job.open_pause.reason_name}` : ': no reason recorded yet'}</p>
          {currentSeconds !== null && (
            <p className="mb-1" data-testid="current-interruption">
              This interruption: {durationLabel(currentSeconds)}
            </p>
          )}
          <p className="small text-body-secondary">Classification is unverified.</p>
        </div>
      )}
      {mode === 'active' && latest?.ended_at && (
        <p data-testid="last-interruption">
          Last recorded interruption: {durationLabel(latest.duration_seconds)}
          {latest.reason?.name ? `, ${latest.reason.name}` : ', no reason recorded'}
        </p>
      )}
      <div className="mb-3 d-flex gap-2">
        <Button type="button" variant={tab === 'work' ? 'primary' : 'outline-primary'} onClick={() => onTab('work')}>Work</Button>
        <Button type="button" variant={tab === 'quality' ? 'primary' : 'outline-primary'} onClick={() => onTab('quality')}>Quality</Button>
        <Button type="button" variant={tab === 'history' ? 'primary' : 'outline-primary'} onClick={() => onTab('history')}>History</Button>
        <Button type="button" variant="outline-secondary" onClick={onRefresh}>Refresh</Button>
      </div>
      {tab === 'work' && (
        <div className="op-actions op-actions-row">
          {mode === 'start' && (
            <Button type="button" variant="success" onClick={onStart} disabled={blocked}>Start</Button>
          )}
          {mode === 'active' && (
            <>
              <Button type="button" variant="warning" onClick={onPause} disabled={blocked}>Pause</Button>
              <Button type="button" variant="primary" onClick={onQuantity} disabled={blocked}>Record quantity</Button>
              {job.quantity_mode === 'SINGLE_UNIT' && (
                <Button type="button" variant="primary" onClick={onPlus} disabled={blocked}>+1</Button>
              )}
              <Button type="button" variant="success" onClick={onComplete} disabled={blocked}>Complete</Button>
              <Button type="button" variant="outline-secondary" onClick={onSwitch} disabled={blocked}>Switch job</Button>
            </>
          )}
          {mode === 'paused' && (
            <>
              <Button type="button" variant="success" onClick={onResume} disabled={blocked}>Resume</Button>
              {!job.open_pause?.reason && (
                <Button type="button" variant="outline-primary" onClick={onReason} disabled={blocked}>Choose a reason</Button>
              )}
              <Button type="button" variant="outline-secondary" onClick={onSwitch} disabled={blocked}>Switch job</Button>
            </>
          )}
          {mode === 'done' && (
            <>
              <p>This job is finished. It cannot be changed here.</p>
              <p>Quality can still be recorded for the units already processed.</p>
            </>
          )}
        </div>
      )}
      {tab === 'quality' && job.processed_total < 1 && (
        <p>Quality is recorded after units are processed. Nothing here is counted as good.</p>
      )}
      {tab === 'quality' && job.processed_total > 0 && (
        <>
          {qualityLoading && <Loading label="Loading quality" />}
          {qualityError && <ErrorAlert error={qualityError} onRetry={onRefresh} />}
          {qualityEventsError && <ErrorAlert error={qualityEventsError} onRetry={onRefresh} />}
          {qualityReasonsError && <ErrorAlert error={qualityReasonsError} onRetry={onRefresh} />}
          {!qualityLoading && quality && (
            <QualityPanel
              account={quality}
              events={qualityEvents}
              blocked={blocked}
              reasonsByDisposition={qualityReasons}
              onRecord={onRecordQuality}
            />
          )}
        </>
      )}
      {tab === 'history' && (
        <History events={history} loading={historyLoading} error={historyError} />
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
  const open = dialog?.type === 'quantity'
  if (!open || !job) return null
  const value = dialog.digits === '' ? null : Number(dialog.digits)
  function press(key) {
    onChange((current) => {
      if (key === 'clear') return { ...current, digits: '', error: '', confirm: false }
      if (key === 'back') return { ...current, digits: current.digits.slice(0, -1), error: '', confirm: false }
      if (current.digits.length >= 7) return current
      return { ...current, digits: `${current.digits}${key}`, error: '', confirm: false }
    })
  }
  async function submit(confirmed) {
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
    await onSubmit({
      session: sessionId,
      method: dialog.method,
      value,
      context: 'DURING_JOB',
      confirm_over_production: Boolean(confirmed),
    }, occurredAt)
  }
  return (
    <Modal open={open} labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">Record quantity</h1>
      <div role="tablist" aria-label="Quantity entry" className="d-flex gap-2 mb-3">
        <Button type="button" role="tab" aria-selected={dialog.method === 'ADDITIONAL'} variant={dialog.method === 'ADDITIONAL' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'ADDITIONAL', error: '', confirm: false }))}>
          Add units
        </Button>
        <Button type="button" role="tab" aria-selected={dialog.method === 'CUMULATIVE'} variant={dialog.method === 'CUMULATIVE' ? 'primary' : 'outline-primary'}
          onClick={() => onChange((current) => ({ ...current, method: 'CUMULATIVE', error: '', confirm: false }))}>
          Total so far
        </Button>
      </div>
      <p className="op-qty" data-testid="quantity-entry">{dialog.digits || '0'}</p>
      <p className="text-center">Recorded so far: {job.processed_total}. Plan: {job.planned_quantity}.</p>
      <div className="op-pad mb-3">
        {['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'back'].map((key) => (
          <Button key={key} type="button" variant="outline-secondary" onClick={() => press(key)}>
            {key === 'clear' ? 'Clear' : key === 'back' ? 'Delete' : key}
          </Button>
        ))}
      </div>
      {dialog.error && <Alert variant="danger">{dialog.error}</Alert>}
      {dialog.confirm && (
        <Alert variant="warning">
          This would go above the plan of {job.planned_quantity}. Confirm only if that quantity is right.
        </Alert>
      )}
      <div className="d-flex gap-2">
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

function CompleteDialog({ dialog, job, sessionId, busy, onDismiss, onChange, onSubmit }) {
  const titleId = useId()
  const open = dialog?.type === 'complete'
  if (!open || !job) return null
  const preview = completionPreview({
    processed: job.processed_total,
    planned: job.planned_quantity,
    finalMethod: dialog.method,
    finalValue: dialog.digits,
  })
  async function submit(confirmed) {
    if (preview.error) {
      onChange((current) => ({ ...current, error: preview.error }))
      return
    }
    if (preview.empty) {
      onChange((current) => ({ ...current, error: 'Record a quantity before completing, or enter a final quantity.' }))
      return
    }
    if (preview.short && !dialog.reason.trim()) {
      onChange((current) => ({ ...current, error: 'Enter a reason to finish below the plan.' }))
      return
    }
    if (preview.over && !confirmed) {
      onChange((current) => ({ ...current, confirm: true, error: '' }))
      return
    }
    if (!sessionId) return
    const fields = {
      session: sessionId,
      confirm_over_production: Boolean(confirmed || preview.over),
    }
    if (dialog.digits !== '') fields.final_quantity = { method: dialog.method, value: Number(dialog.digits) }
    if (dialog.reason.trim()) fields.short_close_reason = dialog.reason.trim()
    await onSubmit(fields, clock.now().toISOString())
  }
  return (
    <Modal open={open} labelledBy={titleId} onDismiss={onDismiss}>
      <h1 id={titleId} className="h4">Complete job</h1>
      <p>Recorded so far: {job.processed_total} of {job.planned_quantity}.</p>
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
      {preview.short && (
        <Form.Group className="mb-3" controlId="short-reason">
          <Form.Label>Reason for finishing below the plan</Form.Label>
          <Form.Control value={dialog.reason} maxLength={200} onChange={(event) => onChange((current) => ({
            ...current, reason: event.target.value, error: '',
          }))} />
        </Form.Group>
      )}
      {dialog.error && <Alert variant="danger">{dialog.error}</Alert>}
      {dialog.confirm && (
        <Alert variant="warning">Finishing would go above the plan of {job.planned_quantity}. Confirm only if that is right.</Alert>
      )}
      <div className="d-flex gap-2">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus>Cancel</Button>
        {dialog.confirm ? (
          <Button type="button" variant="warning" disabled={busy} onClick={() => submit(true)}>Confirm and complete</Button>
        ) : (
          <Button type="button" variant="success" disabled={busy} onClick={() => submit(false)}>Complete</Button>
        )}
      </div>
    </Modal>
  )
}

function ReasonDialog({ open, reasons, loading, error, busy, onSkip, onChoose }) {
  const titleId = useId()
  if (!open) return null
  return (
    <Modal open={open} labelledBy={titleId} onDismiss={onSkip}>
      <h1 id={titleId} className="h4">Why is the job paused?</h1>
      <p>You can skip this and choose once later. The reason cannot be changed after it is saved.</p>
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
      <p>{dialog.otherNumber} will be suspended. Start {dialog.job.job_number}?</p>
      <div className="d-flex gap-2">
        <Button type="button" variant="outline-secondary" onClick={onDismiss} autoFocus>Cancel</Button>
        <Button type="button" variant="primary" disabled={busy} onClick={onConfirm}>Start {dialog.job.job_number}</Button>
      </div>
    </Modal>
  )
}
