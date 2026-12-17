import { useCallback, useEffect, useState } from 'react'
import { coverageJobLabel, coverageJobReference, identityDetails, itemIdentity } from './jobIdentity'
import { Alert, Button } from 'react-bootstrap'
import StatusBadge from '../components/StatusBadge'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import {
  jobOrderGood,
  jobPlannedQuantity,
  jobProgressPercent,
  remainingGoodParts,
} from '../lib/jobProgress'
import { quantityWithUnit, runRateText, unitLabel } from '../lib/uom'
import { computeRaceMetrics, formatEtaFinish } from './runPerformanceRace'
import { groupParetoRows, barScale } from './operatorPareto'
import HourByHourBoard from './HourByHourBoard'
import TargetLearningCard from './TargetLearningCard'
import CockpitShiftToast from './CockpitShiftToast'
import RaceCarIcon from './RaceCarIcon'
import LocationChat from './LocationChat'
import { QualityHistory, QualitySummary } from './QualityPanel'
import {
  QUALITY_ACTIONS,
  describeEvent,
  compactDurationLabel,
  durationLabel,
  interruptionSeconds,
  liveAccount,
  progressText,
  statusLabel,
  goodByDefault,
  qualityAvailable,
  qualityUnitCaption,
} from './words'
import './operator-cockpit.css'

const REASONS = {
  no_planned_production_time: 'No shift calendar',
  no_approved_standard: 'No approved standard',
  learning: 'Learning',
  quality_invalid: 'Quality data is not valid',
  no_processed_quantity: 'No processed quantity',
  rework_outcome_pending: 'Rework outcome pending',
  no_operating_time: 'No operating time',
  no_output: 'No output yet',
}

function percent(factor) {
  if (!factor?.available) return null
  const { numerator, denominator } = factor
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator) || denominator === 0) return null
  const rounded = Math.round((numerator / denominator) * 1000) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

function countText(numerator, denominator, unit) {
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)) return ''
  const suffix = unit ? ` ${unit}` : ''
  return `${numerator} of ${denominator}${suffix}`
}


function reworkElapsed(learning, now) {
  if (!learning?.open_rework || !learning.rework_started_at) return 0
  const start = new Date(learning.rework_started_at).getTime()
  if (Number.isNaN(start)) return 0
  return Math.max(0, Math.floor((now - start) / 1000))
}

function statusTone(job, mode) {
  if (mode === 'paused') return 'warning'
  const label = statusLabel(job)
  if (label === 'Running') return 'good'
  if (label === 'Suspended') return 'warning'
  return 'idle'
}

function cockpitStatusLabel(job, mode, pauseSeconds) {
  if (mode === 'paused') {
    const mm = durationLabel(pauseSeconds).replace(/^0+:/, '') || '0:00'
    return `Down · ${mm}`
  }
  if (job.status === 'SUSPENDED') return 'Suspended'
  return statusLabel(job)
}

function ParetoChart({
  title, testId, rows, valueKey, countKey, formatValue, emptyText, headerPill, headerExtra,
  onRowClick, rowActionLabel,
}) {
  if (!rows.length) {
    return (
      <section className="op-cockpit-pareto-card" data-testid={testId}>
        <header className="op-cockpit-pareto-head">
          <h3>{title}</h3>
          {headerPill}
        </header>
        <p className="op-cockpit-pareto-empty">{emptyText}</p>
      </section>
    )
  }
  const scale = barScale(rows, valueKey)
  return (
    <section className="op-cockpit-pareto-card" data-testid={testId}>
      <header className="op-cockpit-pareto-head">
        <h3>{title}</h3>
        <div className="op-cockpit-pareto-pills">
          {headerPill}
          {headerExtra}
        </div>
      </header>
      <ul className="op-cockpit-pareto-list">
        {rows.map((row) => {
          const clickHandler = onRowClick?.(row)
          const clickable = typeof clickHandler === 'function'
          const body = (
            <>
              <span className="op-cockpit-pareto-label">
                {row.uncoded && <span className="op-cockpit-warn-icon" aria-hidden="true">!</span>}
                {row.name}
                {clickable && rowActionLabel && (
                  <span className="op-cockpit-pareto-action">{rowActionLabel(row)}</span>
                )}
              </span>
              <span className="op-cockpit-pareto-bar-wrap" aria-hidden="true">
                <span
                  className={`op-cockpit-pareto-bar${row.uncoded ? ' op-cockpit-pareto-bar-uncoded' : ''}`}
                  style={{ width: `${scale(row[valueKey])}%` }}
                />
              </span>
              <span className="op-cockpit-pareto-value tabular-nums">{formatValue(row)}</span>
            </>
          )
          return (
            <li
              key={row.id || row.name}
              className={`op-cockpit-pareto-row${row.uncoded ? ' op-cockpit-pareto-uncoded' : ''}${row.active ? ' op-cockpit-pareto-active' : ''}`}
              data-uncoded={row.uncoded ? 'true' : undefined}
            >
              {clickable ? (
                <button
                  type="button"
                  className="op-cockpit-pareto-row-clickable"
                  onClick={clickHandler}
                >
                  {body}
                </button>
              ) : body}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function stdLaneNote(stdEta) {
  if (stdEta?.available) return ''
  if (!stdEta?.reason || stdEta.reason === 'learning' || stdEta.reason === 'no_approved_standard') {
    return 'No approved standard'
  }
  return REASONS[stdEta.reason] || 'Standard pace unavailable'
}

function CockpitEtaTrack({ result, liveRefreshing, unit, learningCardActive = false }) {
  const race = computeRaceMetrics(result)
  const {
    actualPct, standardPct, standardAvailable, learning, status, deltaLabel, planned, done,
  } = race
  const perf = result?.performance
  const actualRate = runRateText({
    done,
    operatingMinutes: perf?.operating_minutes,
    unit,
  })
  const standardRate = standardAvailable && perf?.ideal_minutes != null
    ? runRateText({ done, operatingMinutes: perf.ideal_minutes, unit })
    : ''
  const stdEtaText = race.stdEta?.available ? formatEtaFinish(race.stdEta.finish_at) : ''
  const paceEtaText = race.paceEta?.available ? formatEtaFinish(race.paceEta.finish_at) : ''
  const actualStatus = status === 'behind' ? 'behind' : (status === 'ahead' || status === 'on-pace' ? status : 'neutral')
  const actualColor = actualStatus === 'behind' ? 'var(--op-scrap)' : 'var(--op-good)'
  const trackMuted = !standardAvailable || !Number.isFinite(planned) || planned <= 0
  const showActual = actualPct != null
  const pillTone = actualStatus === 'behind' ? 'behind' : 'ahead'
  const deltaDisplay = deltaLabel?.replace('ahead', 'ahead').replace('behind', 'behind')
  const stdNote = stdLaneNote(race.stdEta)

  return (
    <section className="op-cockpit-eta" data-testid="eta-race-track" data-state={trackMuted ? 'muted' : 'ready'}>
      <header className="op-cockpit-eta-head">
        <p>Pace · Standard vs Actual</p>
        {deltaDisplay && !trackMuted && (
          <span className={`op-cockpit-pace-pill op-cockpit-pace-pill-${pillTone}`} data-testid="pace-delta-pill">
            {deltaDisplay}
          </span>
        )}
        {liveRefreshing && (
          <span className="op-cockpit-live" data-testid="performance-live">
            <span aria-hidden="true" className="op-cockpit-live-dot" />
            Live
          </span>
        )}
      </header>
      <div className="op-cockpit-eta-lanes">
        <EtaLane
          label="Std"
          rateLabel={standardRate}
          pct={standardAvailable ? standardPct : 0}
          showCar={standardAvailable && standardPct != null}
          color="#2563EB"
          etaPrefix="Std ETA"
          etaText={stdEtaText}
          muted={trackMuted}
          inlineNote={stdNote}
          dataCar="standard"
        />
        <EtaLane
          label="Act"
          rateLabel={actualRate}
          pct={showActual && race.done > 0 ? actualPct : 0}
          showCar={showActual && race.done > 0}
          color={actualColor}
          etaPrefix="Act ETA"
          etaText={paceEtaText}
          muted={trackMuted}
          status={actualStatus}
          dataCar="actual"
        />
      </div>
      <footer className="op-cockpit-eta-ticks tabular-nums" aria-hidden="true">
        <span />
        <div className="op-cockpit-eta-ticks-rail">
          <span>0%</span><span>25%</span><span>50%</span><span>75%</span><span>100%</span>
        </div>
        <span />
      </footer>
    </section>
  )
}

function EtaLane({
  label, rateLabel, pct, showCar, color, etaPrefix, etaText, muted, status, inlineNote, dataCar,
}) {
  const safe = Number.isFinite(pct) ? Math.min(100, Math.max(0, pct)) : 0
  const carLeft = `clamp(4px, calc(${safe}% - 20px), calc(100% - 52px))`
  const etaInside = etaText ? `${etaPrefix} ${etaText}` : ''
  return (
    <div className={`op-cockpit-eta-lane${status ? ` op-cockpit-eta-lane-${status}` : ''}`}>
      <div className="op-cockpit-eta-lane-label-col">
        <span className="op-cockpit-eta-lane-label">{label}</span>
        {rateLabel && (
          <span className="op-cockpit-eta-rate tabular-nums" data-testid={`pace-rate-${label.toLowerCase()}`}>
            {rateLabel}
          </span>
        )}
      </div>
      <div className={`op-cockpit-eta-track${muted ? ' is-muted' : ''}`}>
        {inlineNote && !etaInside && (
          <span className="op-cockpit-eta-inline-note op-cockpit-eta-track-note" data-testid="std-lane-note">
            {inlineNote}
          </span>
        )}
        {showCar && (
          <span
            className="op-cockpit-eta-trail"
            style={{
              width: `${safe}%`,
              background: `color-mix(in srgb, ${color} 28%, transparent)`,
            }}
            aria-hidden="true"
          />
        )}
        {showCar && (
          <span
            className="op-cockpit-eta-car"
            style={{ left: carLeft }}
            data-car={dataCar}
            {...(status && status !== 'neutral' ? { 'data-status': status } : {})}
          >
            <RaceCarIcon color={color} />
          </span>
        )}
        <span className="op-cockpit-eta-finish" aria-hidden="true">
          <svg viewBox="0 0 12 16" width="10" height="14" aria-hidden="true">
            <path fill="var(--op-text-secondary)" d="M0 0h6v2H2v2h4v2H2v2h4v2H0V0zm6 0h6l-6 4.2V0z" opacity="0.85" />
          </svg>
        </span>
      </div>
      <span className="op-cockpit-eta-pin op-cockpit-eta-inline-eta ss-mono tabular-nums">
        {etaInside}
      </span>
    </div>
  )
}

function OeeCell({ title, factor, caption, emphasized, testId }) {
  const shown = percent(factor)
  const missing = shown === null
  return (
    <div className={`op-cockpit-oee-cell${emphasized ? ' is-oee' : ''}`} data-testid={testId}>
      <span className="op-cockpit-oee-label">{title}</span>
      <span className="op-cockpit-oee-value tabular-nums">{missing ? '—' : shown}</span>
      <span className="op-cockpit-oee-caption">{missing ? (REASONS[factor?.reason] || 'Not available') : caption}</span>
    </div>
  )
}

export default function OperatorCockpit({
  job, mode, blocked, startBlocked = false, onStart, canConfigure, stationName, stationCode, onChangeStation, tab, onTab, now,
  account, accountFetchedAt, interruptions, interruptionsFetchedAt, onBack, notice,
  onPause, onResume, onQuantity, onPlus, onComplete, onSuspend, onScrap, onRework,
  onReworkAccepted, onReworkScrap, onFirstPassAccepted, onSwitch, onReason, onRefresh,
  onCodeDowntime, onCorrectDowntime, onCorrectScrap, canCorrectLossReasons,
  history, historyError, historyLoading, quality, qualityReady, qualityEvents, qualityEventsError,
  qualityEventsLoading, learning, onReworkTime, performancePanel, performanceFailed,
  performanceLiveRefreshing, shiftProps, historyCount, workstationId,
  hideChat = false, showShiftPill = true,
}) {
  const uom = unitLabel(job)
  const sessionOpen = mode === 'active' || mode === 'paused'
  const latest = interruptions[0]
  const openRow = latest && !latest.ended_at ? latest : null
  const pauseSeconds = mode === 'paused'
    ? interruptionSeconds(openRow, { now, fetchedAt: interruptionsFetchedAt })
    : null
  const totals = liveAccount(account, {
    now, fetchedAt: accountFetchedAt, sessionOpen, paused: mode === 'paused',
  })
  const explicitPolicy = quality && !goodByDefault(quality)
  const showReworkOutcomes = Boolean(
    quality?.rework_unresolved > 0 && sessionOpen && job.status !== 'COMPLETED',
  )
  const reworkAction = QUALITY_ACTIONS[
    quality && goodByDefault(quality) ? 'rework_completed' : 'rework_required'
  ]
  const performance = performancePanel?.performance
  const bars = performancePanel?.bars
  const pareto = bars?.pareto
  const progress = performance?.progress
  const planned = jobPlannedQuantity(job, progress)
  const barPayload = bars?.quality ? { quality: bars.quality } : bars
  const goodQty = jobOrderGood(job, quality, barPayload, progress)
  const scrapQty = bars?.quality?.scrap ?? 0
  const reworkQty = bars?.quality?.rework ?? 0
  const remaining = remainingGoodParts(job, quality, barPayload, progress)
  const pctDone = jobProgressPercent(goodQty, planned)
  const reworkSeconds = reworkElapsed(learning, now)
  const targetLearningActive = Boolean(learning?.learning_mode !== false && learning)

  const downtimeRows = buildDowntimeRows(pareto, openRow, pauseSeconds)
  const scrapRows = groupParetoRows(pareto?.scrap_by_reason || [], { valueKey: 'quantity' })

  function downtimeStopsForRow(row) {
    const stops = pareto?.downtime_stops || pareto?.uncoded_pauses || []
    if (row?.uncoded) {
      return stops.filter((stop) => stop.uncoded)
    }
    if (!canCorrectLossReasons || row?.active) return []
    const reasonId = row?.reasonId || row?.id
    if (!reasonId) return []
    return stops.filter((stop) => stop.reason?.id === reasonId)
  }

  function scrapEventsForRow(row) {
    const events = pareto?.scrap_events || []
    if (row?.uncoded) return events.filter((event) => event.uncoded)
    if (!canCorrectLossReasons) return []
    const reasonId = row?.reasonId || row?.id
    if (!reasonId) return []
    return events.filter((event) => event.reason?.id === reasonId)
  }

  function handleDowntimeRow(row) {
    const stops = downtimeStopsForRow(row)
    if (!stops.length) return
    if (row.uncoded) onCodeDowntime?.(stops)
    else onCorrectDowntime?.(stops)
  }

  function handleScrapRow(row) {
    const events = scrapEventsForRow(row)
    if (!events.length) return
    if (row.uncoded) return
    onCorrectScrap?.(events)
  }

  const scrapEmpty = (pareto?.scrap_totals?.quantity || 0) === 0
    && (pareto?.rework_quantity || 0) === 0
    ? '0 scrap — 100% first-pass'
    : '0 scrap recorded'

  const [shiftToastDismissed, setShiftToastDismissed] = useState(false)
  const clearShiftNotice = useCallback(() => {
    setShiftToastDismissed(true)
    shiftProps?.onClearNotice?.()
  }, [shiftProps])
  const shiftNoticeMessage = shiftProps?.notice && !shiftToastDismissed ? shiftProps.notice : ''
  useEffect(() => {
    if (shiftProps?.notice) setShiftToastDismissed(false)
  }, [shiftProps?.notice])
  const runMinutes = totals ? Math.floor(totals.net / 60) : 0
  // Two different counts sit close together here. The Job progress card counts
  // parts toward the plan: scrap is deducted, but a part that needed rework is
  // not lost -- it counts once it is accepted, and under Good by Default it
  // counts until it is scrapped. The quality account's first-pass good leaves
  // every reworked part out, so first-pass good + scrap + rework reconciles with
  // processed. The audit line is that ledger, so it is labelled for what it
  // counts instead of repeating the card's word "good".
  const firstPassGood = Number.isInteger(quality?.first_pass_good) ? quality.first_pass_good : null
  const goodLogged = firstPassGood ?? goodQty
  const goodLoggedLabel = firstPassGood == null
    ? 'good'
    : (goodByDefault(quality) ? 'first-pass good' : 'first-pass accepted')
  const scrapLogged = (quality?.first_pass_scrap || 0) + (quality?.rework_scrap || 0)
  const reworkLogged = quality?.rework_required || pareto?.rework_quantity || 0

  if (tab === 'history') {
    return (
      <motion className="op-cockpit">
        <CommandBar
          job={job}
          mode={mode}
          pauseSeconds={pauseSeconds}
          history={history}
          stationName={stationName}
          stationCode={stationCode}
          canConfigure={canConfigure}
          onChangeStation={onChangeStation}
          onBack={onBack}
          learning={learning}
          blocked={blocked}
          reworkSeconds={reworkSeconds}
          hideLearningPill={targetLearningActive}
          onReworkTimeStart={() => onReworkTime('/learning/rework-time/start/')}
          onReworkTimeEnd={() => onReworkTime('/learning/rework-time/end/')}
          shiftProps={shiftProps}
          showShiftPill={showShiftPill}
          historyCount={historyCount}
          onHistory={() => onTab('work')}
          historyActive
          onRefresh={onRefresh}
        />
        <motion className="op-cockpit-history-panel">
          {historyLoading && <Loading label="Loading history" />}
          {historyError && <ErrorAlert error={historyError} />}
          {!historyLoading && !historyError && (
            <ol className="list-unstyled">
              {history.length ? history.map((event) => (
                <li key={event.id} className="mb-2">{describeEvent(event)}</li>
              )) : <li>Nothing has been recorded for this job yet.</li>}
            </ol>
          )}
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
        </motion>
      </motion>
    )
  }

  return (
    <motion className="op-cockpit" data-testid="operator-cockpit">
      <CommandBar
        job={job}
        mode={mode}
        pauseSeconds={pauseSeconds}
        history={history}
        stationName={stationName}
        stationCode={stationCode}
        canConfigure={canConfigure}
        onChangeStation={onChangeStation}
        onBack={onBack}
        learning={learning}
        blocked={blocked}
        reworkSeconds={reworkSeconds}
        hideLearningPill={targetLearningActive}
        onReworkTimeStart={() => onReworkTime('/learning/rework-time/start/')}
        onReworkTimeEnd={() => onReworkTime('/learning/rework-time/end/')}
        shiftProps={shiftProps}
        showShiftPill={showShiftPill}
        historyCount={historyCount}
        onHistory={() => onTab('history')}
        onRefresh={onRefresh}
      />
      <CockpitShiftToast message={shiftNoticeMessage} onDismiss={clearShiftNotice} />
      {mode === 'suspended' && (
        <p className="op-cockpit-alert op-cockpit-alert-suspended" role="status" data-testid="suspended-status">
          This job is suspended. Recorded time stays as it was until the job is started again. Start this job to resume it.
        </p>
      )}
      {shiftProps?.coverage?.unattended && job.status !== 'COMPLETED'
        && shiftProps.coverage.job?.status !== 'COMPLETED' && (
        <div className="op-cockpit-alert op-cockpit-alert-unattended" role="status">
          <span>
            Unattended production. No operator has joined
            {' '}
            {coverageJobLabel(shiftProps.coverage.job, job)}.
            {coverageJobReference(shiftProps.coverage.job, job) !== coverageJobLabel(shiftProps.coverage.job, job)
              && coverageJobReference(shiftProps.coverage.job, job) && (
                <small className="ms-2 text-body-secondary ss-mono">
                  {coverageJobReference(shiftProps.coverage.job, job)}
                </small>
              )}
          </span>
          {shiftProps.onJoinJob && (
            <Button
              type="button"
              size="sm"
              variant="outline-dark"
              className="op-cockpit-alert-join"
              disabled={shiftProps.busy}
              onClick={() => shiftProps.onJoinJob()}
              data-testid="join-shift-alert"
            >
              Join shift
            </Button>
          )}
        </div>
      )}
      {quality && job.processed_total > 0 && (
        <div className="visually-hidden" aria-hidden="true">
          <QualitySummary account={quality} compact />
        </div>
      )}
      {notice && <Alert variant="info">{notice}</Alert>}
      {mode === 'paused' && (
        <motion className="op-downtime" data-testid="downtime-status">
          <h3 className="visually-hidden">Downtime in progress</h3>
          <p className="mb-0">
            Reason: {job.open_pause?.reason_name || 'none recorded yet'}
          </p>
          {pauseSeconds !== null && (
            <p className="mb-0" data-testid="current-interruption">
              Current duration: {durationLabel(pauseSeconds)}
            </p>
          )}
        </motion>
      )}
      {mode === 'active' && latest?.ended_at && (
        <p className="visually-hidden" data-testid="last-interruption">
          Last recorded interruption: {durationLabel(latest.duration_seconds)}
          {latest.reason?.name ? `, ${latest.reason.name}` : ', no reason recorded'}
        </p>
      )}
      <motion className="op-cockpit-body">
        <section className="op-cockpit-left" aria-label="Live status and analytics">
          <div className="op-cockpit-row-a">
            <article className="op-cockpit-card op-cockpit-progress" data-testid="cockpit-progress">
              <p className="visually-hidden" data-testid="progress">
                {progressText(job, quality, barPayload, progress)}
              </p>
              <h3 className="op-cockpit-card-title">Job progress</h3>
              <div className="op-cockpit-progress-head">
                <p className="op-cockpit-progress-main tabular-nums">
                  {quantityWithUnit(goodQty, uom)}
                  {' / '}
                  {quantityWithUnit(planned, uom)}
                </p>
                <span className="op-cockpit-pct-pill tabular-nums">{pctDone}%</span>
              </div>
              <div className="op-cockpit-segment-bar" aria-hidden="true">
                <span className="op-cockpit-seg-good" style={{ width: `${segmentPct(goodQty, planned)}%` }} />
              </div>
              <p className="op-cockpit-progress-meta tabular-nums">
                Planned {planned} · Remaining {remaining}
                <span className="op-cockpit-legend">
                  <span
                    className="op-cockpit-legend-good"
                    title="Parts that count toward the plan. Scrap does not count. A part that needed rework counts once it is accepted (under Good by Default, until it is scrapped)."
                  >
                    {goodQty} good
                  </span>
                  <span className="op-cockpit-legend-scrap">{scrapQty} scrap</span>
                  {reworkQty > 0 && (
                    <span className="op-cockpit-legend-rework">{reworkQty} rework</span>
                  )}
                </span>
              </p>
            </article>
            {targetLearningActive ? (
              <div className="op-cockpit-row-a-side">
                <TargetLearningCard
                  learning={learning}
                  blocked={blocked}
                  reworkSeconds={reworkSeconds}
                  hideStartButton
                  onReworkTimeEnd={() => onReworkTime('/learning/rework-time/end/')}
                />
                <article
                  className="op-cockpit-card op-cockpit-quality-only"
                  data-testid="run-performance-panel"
                >
                  <OeeCell
                    title="Quality"
                    factor={performance?.quality}
                    caption={qualityUnitCaption(performance?.quality, bars?.quality, uom, quality) || 'good of processed'}
                    testId="run-quality"
                  />
                </article>
              </div>
            ) : (
              <article className="op-cockpit-card op-cockpit-oee" data-testid="run-performance-panel">
                <OeeCell
                  title="OEE"
                  factor={performance?.oee}
                  caption="A × P × Q"
                  emphasized
                  testId="run-oee"
                />
                <OeeCell
                  title="Availability"
                  factor={performance?.availability}
                  caption={countText(
                    performance?.availability?.operating_minutes,
                    performance?.availability?.planned_minutes,
                    'min run',
                  ) || 'run / planned mins'}
                  testId="run-availability"
                />
                <OeeCell
                  title="Performance"
                  factor={performance?.performance}
                  caption={countText(
                    performance?.performance?.ideal_minutes,
                    performance?.performance?.operating_minutes,
                    'min',
                  ) || 'vs standard rate'}
                  testId="run-performance"
                />
                <OeeCell
                  title="Quality"
                  factor={performance?.quality}
                  caption={qualityUnitCaption(performance?.quality, bars?.quality, uom, quality) || 'good of processed'}
                  testId="run-quality"
                />
                {performanceFailed && !performance && (
                  <p className="op-cockpit-oee-missing">Not available</p>
                )}
              </article>
            )}
          </div>
          <div className="op-cockpit-row-b">
            {performance ? (
              <CockpitEtaTrack
                result={performance}
                liveRefreshing={performanceLiveRefreshing}
                unit={uom}
                learningCardActive={targetLearningActive}
              />
            ) : (
              <section className="op-cockpit-eta is-empty"><p>ETA not available</p></section>
            )}
          </div>
          <motion className="op-cockpit-row-c">
            <ParetoChart
              title="Downtime by reason"
              testId="downtime-pareto"
              rows={downtimeRows}
              valueKey="minutes"
              countKey="count"
              formatValue={(row) => `${row.minutes}m (${row.count})`}
              emptyText="0m downtime — Running clean"
              onRowClick={(row) => (downtimeStopsForRow(row).length > 0 ? () => handleDowntimeRow(row) : null)}
              rowActionLabel={(row) => (row.uncoded ? 'Code' : (canCorrectLossReasons ? 'Edit' : null))}
              headerPill={(
                <span className="op-cockpit-pill tabular-nums">
                  {pareto?.downtime_totals?.minutes ?? 0}m · {pareto?.downtime_totals?.stops ?? 0} stops
                </span>
              )}
            />
            <ParetoChart
              title="Scrap by reason"
              testId="scrap-pareto"
              rows={scrapRows}
              valueKey="quantity"
              countKey="quantity"
              formatValue={(row) => `${row.quantity} ${uom} (${row.percent_of_processed ?? 0}%)`}
              emptyText={scrapEmpty}
              onRowClick={(row) => (scrapEventsForRow(row).length > 0 ? () => handleScrapRow(row) : null)}
              rowActionLabel={(row) => (row.uncoded ? null : (canCorrectLossReasons ? 'Edit' : null))}
              headerPill={(
                <span className="op-cockpit-pill tabular-nums">
                  {pareto?.scrap_totals?.quantity ?? 0} {uom} · {pareto?.scrap_totals?.percent_of_processed ?? 0}%
                </span>
              )}
              headerExtra={pareto?.rework_quantity > 0 && (
                <span className="op-cockpit-pill op-cockpit-pill-rework tabular-nums">
                  Rework: {pareto.rework_quantity} {uom}
                </span>
              )}
            />
          </motion>
        </section>
        <aside className="op-cockpit-right" aria-label="Shop floor actions">
          <div className="op-cockpit-actions">
            {mode === 'suspended' ? (
              <Button
                type="button"
                className="op-cockpit-btn-primary"
                onClick={onStart}
                disabled={blocked || startBlocked}
              >
                <span aria-hidden="true">▶ </span>
                Resume job
              </Button>
            ) : (
              <Button
                type="button"
                className="op-cockpit-btn-primary"
                aria-label="Record output"
                onClick={onQuantity}
                disabled={blocked || mode !== 'active'}
              >
                + Record output
              </Button>
            )}
            <div className="op-cockpit-action-grid">
              {mode === 'paused' ? (
                <Button type="button" className="op-cockpit-btn-downtime-live" onClick={onResume} disabled={blocked}>
                  End downtime · {compactDurationLabel(pauseSeconds)}
                </Button>
              ) : (
                <Button type="button" className="op-cockpit-btn-downtime" onClick={onPause} disabled={blocked || mode !== 'active'}>
                  Report downtime
                </Button>
              )}
              <Button type="button" className="op-cockpit-btn-scrap" onClick={onScrap} disabled={blocked || mode === 'suspended' || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.scrap) < 1}>
                Record scrap
              </Button>
              <Button type="button" className="op-cockpit-btn-rework" onClick={onRework} disabled={blocked || mode === 'suspended' || !qualityReady || qualityAvailable(quality, reworkAction) < 1}>
                Record rework
              </Button>
              {learning?.open_rework ? (
                <Button type="button" className="op-cockpit-btn-rework-time" onClick={() => onReworkTime('/learning/rework-time/end/')} disabled={blocked || mode === 'suspended'}>
                  End rework time
                </Button>
              ) : (
                <Button
                  type="button"
                  className="op-cockpit-btn-rework-time"
                  onClick={() => onReworkTime('/learning/rework-time/start/')}
                  disabled={blocked || mode !== 'active' || !learning || learning.learning_mode === false}
                >
                  Start rework time
                </Button>
              )}
            </div>
            {explicitPolicy && mode === 'active' && (
              <Button
                type="button"
                variant="outline-primary"
                className="op-cockpit-btn-secondary"
                onClick={onFirstPassAccepted}
                disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.first_pass_accepted) < 1}
              >
                First-pass accepted
              </Button>
            )}
            {showReworkOutcomes && (
              <div className="op-cockpit-quality-row">
                <Button type="button" variant="outline-primary" onClick={onReworkAccepted} disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.rework_accepted) < 1}>
                  Rework accepted
                </Button>
                <Button type="button" variant="outline-danger" onClick={onReworkScrap} disabled={blocked || !qualityReady || qualityAvailable(quality, QUALITY_ACTIONS.rework_scrap) < 1}>
                  Rework scrap
                </Button>
              </div>
            )}
            {mode === 'paused' && !job.open_pause?.reason && (
              <Button type="button" variant="outline-primary" className="op-cockpit-btn-secondary" onClick={onReason} disabled={blocked}>
                Choose a reason
              </Button>
            )}
            {job.quantity_mode === 'SINGLE_UNIT' && mode === 'active' && (
              <Button type="button" variant="outline-primary" className="op-cockpit-btn-secondary" onClick={onPlus} disabled={blocked}>+1</Button>
            )}
          </div>
          <div className="op-cockpit-hour-slot">
            <HourByHourBoard
              hours={performancePanel?.hour_by_hour}
              unit={uom}
              now={now}
            />
          </div>
          {!hideChat && (
            <LocationChat
              workstationId={workstationId}
              jobId={job.id}
              events={history || []}
              eventsLoading={historyLoading}
              onRefresh={onRefresh}
            />
          )}
          <footer className="op-cockpit-footer">
            <div className="op-cockpit-footer-actions" role="group" aria-label="Job actions">
              {mode !== 'suspended' && (
                <Button type="button" variant="outline-warning" aria-label="Suspend job" onClick={onSuspend} disabled={blocked}>Suspend</Button>
              )}
              <Button type="button" variant="outline-success" aria-label="Complete job" onClick={onComplete} disabled={blocked || mode === 'suspended'}>Complete</Button>
              <Button type="button" variant="outline-secondary" aria-label="Switch job" onClick={onSwitch} disabled={blocked}>Switch job</Button>
            </div>
            <p
              className="op-cockpit-audit tabular-nums"
              title="Quality ledger for this job: first-pass good, scrap and rework as recorded on the Quality tab. A part accepted after rework counts in Job progress, not in first-pass good."
            >
              Logged: {goodLogged} {goodLoggedLabel} · {scrapLogged} scrap · {reworkLogged} rework · {runMinutes}m run
            </p>
          </footer>
        </aside>
      </motion>
    </motion>
  )
}

function suspendReasonTag(job, history) {
  if (job?.suspend_reason_name) return job.suspend_reason_name
  const events = history || []
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index]
    if (event.event_type === 'JOB_SUSPENDED' || event.event_type === 'SESSION_SUSPENDED') {
      return event.reason_name || ''
    }
  }
  return ''
}

function CommandBar({
  job, mode, pauseSeconds, history, historyCount, onHistory, historyActive, onRefresh, onBack,
}) {
  const reason = mode === 'suspended' || job.status === 'SUSPENDED' ? suspendReasonTag(job, history) : ''
  const identity = itemIdentity(job, 'Production job')
  const details = identityDetails(job)
  return (
    <header className="op-cockpit-command" data-testid="cockpit-command-bar">
      <motion className="op-cockpit-command-left">
        {onBack && (
          <button type="button" className="btn btn-link op-back op-cockpit-back px-0" onClick={onBack}>
            All jobs
          </button>
        )}
        <div className="op-cockpit-job-identity">
          <h2 className="op-cockpit-job-id" title={identity}>{identity}</h2>
          {details && <span className="op-cockpit-job-ref ss-mono" data-testid="operator-job-reference" title={details}>{details}</span>}
        </div>
        <StatusBadge tone={statusTone(job, mode)}>
          {cockpitStatusLabel(job, mode, pauseSeconds)}
        </StatusBadge>
        {reason && <span className="op-cockpit-reason-tag">{reason}</span>}
      </motion>
      <motion className="op-cockpit-command-right">
        <Button
          type="button"
          variant="outline-secondary"
          className="op-cockpit-pill"
          onClick={onHistory}
          aria-label={historyActive ? 'Back to work' : 'History'}
        >
          {historyActive ? 'Back to work' : `History (${historyCount ?? 0})`}
        </Button>
        {onRefresh && (
          <Button type="button" variant="outline-secondary" className="op-cockpit-pill" onClick={onRefresh}>
            Refresh
          </Button>
        )}
      </motion>
    </header>
  )
}

function buildDowntimeRows(pareto, openRow, pauseSeconds) {
  if (!pareto) return []
  const base = groupParetoRows(pareto.downtime_by_reason || [], { valueKey: 'minutes' })
  const active = pareto.active_stop
  if (!active && !openRow) return base
  const activeRow = {
    id: '__active__',
    reasonId: active?.reason?.id || null,
    name: active?.reason?.name || 'Uncoded',
    minutes: Math.max(1, Math.floor((active?.seconds || pauseSeconds || 0) / 60)),
    count: 1,
    uncoded: active?.uncoded ?? !openRow?.reason,
    active: true,
    seconds: active?.seconds || pauseSeconds || 0,
  }
  const filtered = base.filter((row) => !row.active)
  return [activeRow, ...filtered]
}

function motion({ className, children, ...rest }) {
  return <div className={className} {...rest}>{children}</div>
}

function segmentPct(value, total) {
  if (!total || value <= 0) return 0
  return Math.min(100, Math.round((value / total) * 1000) / 10)
}