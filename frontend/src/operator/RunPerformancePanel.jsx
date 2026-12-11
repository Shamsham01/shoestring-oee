import { useId } from 'react'
import { quantityWithUnit, runRateText } from '../lib/uom'
import { computeRaceMetrics, formatRacePct } from './runPerformanceRace'
import './RunPerformancePanel.css'

const REASONS = {
  no_planned_production_time: 'No shift calendar',
  calendar_conflict: 'Calendar conflict',
  no_approved_standard: 'No approved standard',
  learning: 'Learning',
  quality_invalid: 'Quality data is not valid',
  no_processed_quantity: 'No processed quantity',
  no_operating_time: 'No operating time',
  no_output: 'No output yet',
  no_productive_time: 'No productive time yet',
}

function reasonText(code) {
  return REASONS[code] || 'Not available'
}

function percent(factor) {
  if (!factor?.available) return null
  const { numerator, denominator } = factor
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator) || denominator === 0) {
    return null
  }
  const rounded = Math.round((numerator / denominator) * 1000) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

function countText(numerator, denominator, unit) {
  if (!Number.isInteger(numerator) || !Number.isInteger(denominator)) return ''
  const suffix = unit ? ` ${unit}` : ''
  return `${numerator} of ${denominator}${suffix}`
}

function finishText(iso) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat(undefined, {
    hour: '2-digit', minute: '2-digit', day: 'numeric', month: 'short',
  }).format(date)
}

function FactorCard({ title, factor, detail, testId, headingId }) {
  const shown = percent(factor)
  const missing = shown === null
  return (
    <article className="run-factor" data-state={missing ? 'missing' : 'ready'} data-testid={testId}>
      <h4 id={headingId}>{title}</h4>
      <p className="run-factor-value">{missing ? 'Not available' : shown}</p>
      {missing
        ? <p className="run-factor-note">{reasonText(factor?.reason)}</p>
        : detail && <p className="run-factor-note">{detail}</p>}
    </article>
  )
}

function StandardEta({ estimate }) {
  const learning = estimate?.reason === 'learning' || estimate?.reason === 'no_approved_standard'
  const shown = estimate?.available ? finishText(estimate.finish_at) : ''
  let state = 'missing'
  let value = 'Not available'
  let note = estimate ? reasonText(estimate.reason) : 'Not available'
  if (learning) {
    state = 'learning'
    value = 'Learning'
    note = ''
  } else if (shown) {
    state = 'ready'
    value = shown
    note = ''
  }
  return (
    <article className="run-eta" data-state={state} data-testid="eta-standard">
      <h4>ETA at standard</h4>
      <p className="run-factor-value">{value}</p>
      {note && <p className="run-factor-note">{note}</p>}
    </article>
  )
}

function PaceEta({ estimate }) {
  const shown = estimate?.available ? finishText(estimate.finish_at) : ''
  return (
    <article className="run-eta" data-state={shown ? 'ready' : 'missing'} data-testid="eta-pace">
      <h4>ETA at current pace</h4>
      <p className="run-factor-value">{shown || 'Not available'}</p>
      {!shown && <p className="run-factor-note">{reasonText(estimate?.reason)}</p>}
      <p className="run-factor-note">assumes no more downtime</p>
    </article>
  )
}

function RaceCarIcon({ color }) {
  return (
    <svg className="eta-race-car" viewBox="0 0 48 20" width="48" height="20" aria-hidden="true">
      <path
        fill={color}
        d="M6 12h2.2l1.4-2.2 3.4-.6 1.8-2.4h5.6l1.2 2h6.2l1 2.2H40l1.2 1.6v2.2H38l-.8-1.4H11.4l-.8 1.4H8.6V14L6 12zm4.4-1.2 1-.8h4.6l.8 1.2H10.4zm21.4-.6h4.2l.6 1.2h-3.4l-1.4-1.2zm-13.2.4h7.4l.6 1.2H18l-1.4-1.2z"
      />
      <circle cx="13" cy="14.6" r="2.4" fill="var(--eta-race-wheel, #1e293b)" />
      <circle cx="34" cy="14.6" r="2.4" fill="var(--eta-race-wheel, #1e293b)" />
      <circle cx="13" cy="14.6" r="1" fill="color-mix(in srgb, #fff 35%, transparent)" />
      <circle cx="34" cy="14.6" r="1" fill="color-mix(in srgb, #fff 35%, transparent)" />
    </svg>
  )
}

function CheckeredFlagIcon() {
  return (
    <svg className="eta-race-flag" viewBox="0 0 12 16" width="12" height="16" aria-hidden="true">
      <path fill="var(--ss-border)" d="M0 0v16l1.2-.9V1.2L0 0zm10.8 0L0 7.2v2.4l12-8.4V0z" opacity="0.45" />
      <path fill="var(--ss-text)" d="M0 0h6v2H2v2h4v2H2v2h4v2H0V0zm6 0h6l-6 4.2V0z" />
    </svg>
  )
}

function EtaRaceTrack({ result, liveRefreshing = false }) {
  const race = computeRaceMetrics(result)
  const {
    actualPct, standardPct, standardAvailable, learning, status, deltaLabel,
  } = race
  const stdEtaText = race.stdEta?.available ? finishText(race.stdEta.finish_at) : ''
  const paceEtaText = race.paceEta?.available ? finishText(race.paceEta.finish_at) : ''
  const actualStatus = status === 'behind' ? 'behind' : (status === 'ahead' || status === 'on-pace' ? status : 'neutral')
  const actualColor = actualStatus === 'behind' ? '#dc2626' : '#16a34a'
  const trackMuted = !standardAvailable || plannedZero(race.planned)
  const showActual = actualPct != null
  const pillTone = actualStatus === 'behind' ? 'behind' : 'ahead'

  return (
    <div
      className="eta-race"
      data-testid="eta-race-track"
      data-state={trackMuted ? 'muted' : 'ready'}
    >
      <div className="eta-race-header">
        <p className="eta-race-title">
          Standard vs actual
          {liveRefreshing && (
            <span className="eta-race-live" data-testid="performance-live">
              <span className="eta-race-live-dot" aria-hidden="true" />
              Live
            </span>
          )}
        </p>
        {deltaLabel && !trackMuted && (
          <span className={`eta-race-pill eta-race-pill-${pillTone}`}>{deltaLabel}</span>
        )}
      </div>
      <div className="eta-race-lanes" aria-hidden={!showActual}>
        <div className="eta-race-lane eta-race-lane-standard">
          <span className="eta-race-lane-label">Std</span>
          <div className={`eta-race-track${trackMuted ? ' eta-race-track-muted' : ''}`}>
            <span className="eta-race-tick" style={{ left: '25%' }} />
            <span className="eta-race-tick" style={{ left: '50%' }} />
            <span className="eta-race-tick" style={{ left: '75%' }} />
            {standardAvailable && standardPct != null && (
              <RaceCarMarker
                pct={standardPct}
                color="#2563eb"
                dataCar="standard"
                dataStatus="standard"
              />
            )}
          </div>
        </div>
        <div className="eta-race-lane eta-race-lane-actual">
          <span className="eta-race-lane-label">Act</span>
          <div className={`eta-race-track${trackMuted ? ' eta-race-track-muted' : ''}`}>
            <span className="eta-race-tick" style={{ left: '25%' }} />
            <span className="eta-race-tick" style={{ left: '50%' }} />
            <span className="eta-race-tick" style={{ left: '75%' }} />
            {showActual && (
              <RaceCarMarker
                pct={race.done > 0 ? actualPct : 0}
                color={actualColor}
                dataCar="actual"
                dataStatus={race.done > 0 && actualStatus !== 'neutral' ? actualStatus : undefined}
              />
            )}
          </div>
        </div>
        <div className="eta-race-finish">
          <CheckeredFlagIcon />
        </div>
      </div>
      <footer className="eta-race-legend">
        <span className="eta-race-legend-item">
          <span className="eta-race-swatch eta-race-swatch-standard" />
          Standard
          {' '}
          <span className="eta-race-legend-meta">
            {standardAvailable ? formatRacePct(standardPct) : '—'}
            {stdEtaText && ` · ${stdEtaText}`}
          </span>
        </span>
        <span className="eta-race-legend-item">
          <span
            className={`eta-race-swatch eta-race-swatch-actual eta-race-swatch-${actualStatus === 'behind' ? 'behind' : 'ahead'}`}
          />
          Actual
          {' '}
          <span className="eta-race-legend-meta">
            {showActual && race.done > 0 ? formatRacePct(actualPct) : '—'}
            {paceEtaText && ` · ${paceEtaText}`}
          </span>
        </span>
      </footer>
      {trackMuted && (
        <p className="eta-race-fallback">
          {learning
            ? 'Standard pace available once a standard is set'
            : plannedZero(race.planned)
              ? 'Set a planned quantity to compare progress'
              : 'Standard pace not available for this run'}
        </p>
      )}
    </div>
  )
}

function RaceCarMarker({ pct, color, dataCar, dataStatus }) {
  const safe = Number.isFinite(pct) ? Math.min(100, Math.max(0, pct)) : 0
  return (
    <span
      className="eta-race-car-wrap"
      style={{ left: `calc(${safe}% - 1.5rem)` }}
      data-car={dataCar}
      {...(dataStatus ? { 'data-status': dataStatus } : {})}
    >
      <RaceCarIcon color={color} />
    </span>
  )
}

function plannedZero(planned) {
  return !Number.isFinite(planned) || planned <= 0
}

function hourlyLabel(bucket) {
  const shown = percent(bucket.oee)
  if (shown) return shown
  const parts = [percent(bucket.availability), percent(bucket.performance), percent(bucket.quality)]
    .filter(Boolean)
  return parts.length ? parts.join(' · ') : '—'
}

function HourlyStrip({ hourly }) {
  if (!hourly?.length) return null
  return (
    <div className="run-hourly" data-testid="hourly-oee">
      <h4>Hourly OEE</h4>
      <div className="run-hourly-track" role="list">
        {hourly.map((bucket) => (
          <div className="run-hourly-pill" role="listitem" key={bucket.start}>
            <span className="run-hourly-time">{bucket.label}</span>
            <span className="run-hourly-value">{hourlyLabel(bucket)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function segmentWidth(value, total) {
  if (!Number.isFinite(value) || value <= 0 || !Number.isFinite(total) || total <= 0) return 0
  return Math.min(100, Math.round((value / total) * 1000) / 10)
}

function LossBars({ bars, view, unitOfMeasure }) {
  if (!bars) return null
  const downtime = bars.downtime || {}
  const quality = bars.quality || {}
  const operating = Number(downtime.operating_minutes)
  const verified = Number(downtime.verified_loss_minutes) || 0
  const unverified = Math.floor((Number(downtime.unverified_seconds) || 0) / 60)
  const productiveKnown = Number.isFinite(operating)
  const productive = productiveKnown ? operating : 0
  const downtimeTotal = productive + verified + unverified
  const processed = Number(quality.processed) || 0
  const good = Number(quality.good) || 0
  const rework = Number(quality.rework) || 0
  const scrap = Number(quality.scrap) || 0
  const qualityTotal = Math.max(processed, good + rework + scrap)
  return (
    <div className="run-bars" data-testid="loss-bars">
      <div className="run-bar-block" data-testid="downtime-bar">
        <p className="run-bar-title">
          Downtime
          {view === 'shift' && <span className="run-bar-scope"> · shift</span>}
        </p>
        {productiveKnown ? (
          <>
            <div className="run-bar-track" aria-hidden="true">
              <span
                className="run-bar-seg run-bar-productive"
                style={{ flexGrow: segmentWidth(productive, downtimeTotal) || 0 }}
              />
              <span
                className="run-bar-seg run-bar-verified"
                style={{ flexGrow: segmentWidth(verified, downtimeTotal) || 0 }}
              />
              <span
                className="run-bar-seg run-bar-unverified"
                style={{ flexGrow: segmentWidth(unverified, downtimeTotal) || 0 }}
              />
            </div>
            <p className="run-bar-legend">
              {productive} min productive · {verified} min verified loss
              {unverified > 0 && ` · ${unverified} min unverified`}
            </p>
          </>
        ) : (
          <p className="run-bar-legend">Not available</p>
        )}
      </div>
      <div className="run-bar-block" data-testid="quality-bar">
        <p className="run-bar-title">Scrap and quality</p>
        {qualityTotal > 0 ? (
          <>
            <div className="run-bar-track" aria-hidden="true">
              <span
                className="run-bar-seg run-bar-good"
                style={{ flexGrow: segmentWidth(good, qualityTotal) }}
              />
              <span
                className="run-bar-seg run-bar-rework"
                style={{ flexGrow: segmentWidth(rework, qualityTotal) }}
              />
              <span
                className="run-bar-seg run-bar-scrap"
                style={{ flexGrow: segmentWidth(scrap, qualityTotal) }}
              />
            </div>
            <p className="run-bar-legend">
              {quantityWithUnit(good, unitOfMeasure)} good
              {' · '}
              {quantityWithUnit(rework, unitOfMeasure)} rework
              {' · '}
              {quantityWithUnit(scrap, unitOfMeasure)} scrap
            </p>
          </>
        ) : (
          <p className="run-bar-legend">No quantity yet</p>
        )}
      </div>
    </div>
  )
}

function ScopeToggle({ scope, onScopeChange, shiftBlocked }) {
  return (
    <div className="run-scope" data-testid="performance-scope-toggle" role="tablist" aria-label="Performance scope">
      <button
        type="button"
        role="tab"
        aria-selected={scope === 'run'}
        className={scope === 'run' ? 'run-scope-active' : ''}
        onClick={() => onScopeChange('run')}
      >
        Current run
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={scope === 'shift'}
        className={scope === 'shift' ? 'run-scope-active' : ''}
        onClick={() => onScopeChange('shift')}
      >
        Shift
      </button>
      {shiftBlocked && scope === 'shift' && (
        <p className="run-scope-note">No shift window on the calendar.</p>
      )}
    </div>
  )
}

export default function RunPerformancePanel({
  panel,
  failed = false,
  scope = 'run',
  onScopeChange,
  unitOfMeasure = 'pcs',
  liveRefreshing = false,
}) {
  const progressId = useId()
  const result = panel?.performance
  if (!result) {
    if (!failed) return null
    return (
      <section className="run-performance" data-testid="run-performance-panel" aria-label="True OEE">
        {onScopeChange && (
          <ScopeToggle scope={scope} onScopeChange={onScopeChange} shiftBlocked={false} />
        )}
        <h3>True OEE</h3>
        <p>Not available</p>
      </section>
    )
  }
  const progress = result.progress || { done: 0, planned: 0, remaining: 0 }
  const planned = Math.max(0, Number(progress.planned) || 0)
  const done = Math.max(0, Number(progress.done) || 0)
  const progressMax = Math.max(planned, 1)
  const progressValue = Math.min(done, progressMax)
  const unverified = Number(result.unverified_downtime_seconds) || 0
  const shiftBlocked = scope === 'shift' && panel?.shift_window?.status !== 'ok'
  const uom = unitOfMeasure || panel?.performance?.unit_of_measure || 'pcs'
  const paceNote = runRateText({
    done: progress.done,
    operatingMinutes: result.performance?.operating_minutes,
    unit: uom,
  })
  return (
    <section className="run-performance" data-testid="run-performance-panel" aria-labelledby="run-oee-heading">
      {onScopeChange && (
        <ScopeToggle scope={scope} onScopeChange={onScopeChange} shiftBlocked={shiftBlocked} />
      )}
      <HourlyStrip hourly={panel.hourly} />
      <div className="run-factors">
        <FactorCard
          title="True OEE"
          factor={result.oee}
          testId="run-oee"
          headingId="run-oee-heading"
        />
        <FactorCard
          title="Availability"
          factor={result.availability}
          testId="run-availability"
          detail={countText(
            result.availability?.operating_minutes,
            result.availability?.planned_minutes,
            'min',
          )}
        />
        <FactorCard
          title="Performance"
          factor={result.performance}
          testId="run-performance"
          detail={countText(
            result.performance?.ideal_minutes,
            result.performance?.operating_minutes,
            'min',
          )}
        />
        <FactorCard
          title="Quality"
          factor={result.quality}
          testId="run-quality"
          detail={countText(
            result.quality?.numerator,
            result.quality?.denominator,
            uom,
          )}
        />
      </div>
      <LossBars bars={panel.bars} view={scope} unitOfMeasure={uom} />
      <EtaRaceTrack result={result} liveRefreshing={liveRefreshing} />
      <div className="run-etas">
        <StandardEta estimate={result.eta_at_standard} />
        <PaceEta estimate={result.eta_at_current_pace} />
      </div>
      <div className="run-progress">
        <p id={progressId}>
          Progress {quantityWithUnit(done, uom)} of {quantityWithUnit(planned, uom)}
          {paceNote ? ` · ${paceNote}` : ''}
        </p>
        <progress
          max={progressMax}
          value={progressValue}
          aria-labelledby={progressId}
        />
      </div>
      {unverified > 0 && (
        <p className="run-unverified" data-testid="unverified-downtime">
          Unverified downtime {Math.floor(unverified / 60)} min
        </p>
      )}
    </section>
  )
}