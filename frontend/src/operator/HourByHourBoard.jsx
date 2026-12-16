import { useId, useLayoutEffect, useMemo, useRef } from 'react'

/** Same 24-hour clock as the Events list beside the board. */
export function formatHourLabel(iso) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  })
}

function whole(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return 0
  return Math.max(0, Math.round(number))
}

function targetOf(value) {
  if (value == null || value === '') return null
  const number = Number(value)
  if (!Number.isFinite(number)) return null
  return Math.max(0, Math.round(number))
}

export function hourPace(good, target) {
  if (target == null) return 'learning'
  if (!(target > 0)) return 'neutral'
  const ratio = good / target
  if (ratio >= 1) return 'met'
  if (ratio >= 0.8) return 'close'
  return 'behind'
}

function placeholderHour(now) {
  const date = new Date(now)
  date.setMinutes(0, 0, 0)
  return {
    hour_start: date.toISOString(),
    hour_end: new Date(date.getTime() + 60 * 60 * 1000).toISOString(),
    good_qty: 0,
    scrap_qty: 0,
    downtime_minutes: 0,
    target_qty: null,
    is_current: true,
  }
}

function prepareHours(hours, now) {
  const source = hours?.length ? hours : [placeholderHour(now)]
  return source
    .map((hour) => {
      const good = whole(hour.good_qty)
      const target = targetOf(hour.target_qty)
      const scrap = whole(hour.scrap_qty)
      const downtime = whole(hour.downtime_minutes)
      return {
        key: hour.hour_start,
        hourStart: hour.hour_start,
        label: formatHourLabel(hour.hour_start) || hour.label || '',
        good,
        target,
        scrap,
        downtime,
        isCurrent: Boolean(hour.is_current),
        pace: hourPace(good, target),
      }
    })
    .sort((a, b) => Date.parse(b.hourStart) - Date.parse(a.hourStart))
}

function summaryText(rows, unit) {
  const goodAll = rows.reduce((sum, row) => sum + row.good, 0)
  const targeted = rows.filter((row) => row.target != null)
  if (!targeted.length) return `${goodAll} good`
  const good = targeted.reduce((sum, row) => sum + row.good, 0)
  const target = targeted.reduce((sum, row) => sum + row.target, 0)
  const suffix = unit ? ` ${unit}` : ''
  return `${good} / ${target}${suffix}`
}

function quantityText(row, unit) {
  if (row.target == null) return `${row.good} ${unit || 'pcs'}`
  return `${row.good} / ${row.target}`
}

function barLabel(row, unit) {
  if (row.target == null) {
    return `${row.label}, ${row.good} ${unit || 'pcs'}, no standard target`
  }
  return `${row.label}, ${row.good} of ${row.target}`
}

function downtimeTitle(minutes) {
  return minutes === 1 ? '1 minute downtime' : `${minutes} minutes downtime`
}

function scrapTitle(scrap) {
  return scrap === 1 ? '1 scrap piece' : `${scrap} scrap pieces`
}

export default function HourByHourBoard({ hours, unit = 'pcs', now = Date.now() }) {
  const headingId = useId()
  const currentRef = useRef(null)
  const rows = useMemo(() => prepareHours(hours, now), [hours, now])
  const currentKey = rows.find((row) => row.isCurrent)?.hourStart || rows[0]?.hourStart || ''
  useLayoutEffect(() => {
    const node = currentRef.current
    const list = node?.parentElement
    if (!node || !list) return
    const listRect = list.getBoundingClientRect()
    const rowRect = node.getBoundingClientRect()
    if (rowRect.height === 0 || listRect.height === 0) return
    if (rowRect.top < listRect.top) {
      list.scrollTop -= listRect.top - rowRect.top
    } else if (rowRect.bottom > listRect.bottom) {
      list.scrollTop += rowRect.bottom - listRect.bottom
    }
  }, [currentKey])

  return (
    <section className="op-hour-board" data-testid="hour-by-hour" aria-labelledby={headingId}>
      <header className="op-hour-head">
        <h3 id={headingId} className="op-hour-title">Hour-by-hour</h3>
        <span className="op-hour-summary tabular-nums" data-testid="hour-by-hour-summary">
          {summaryText(rows, unit)}
        </span>
      </header>
      <ol className="op-hour-list" tabIndex={0} aria-label="Hours this shift">
        {rows.map((row) => (
          <li
            key={row.key}
            className={`op-hour-row${row.isCurrent ? ' is-current' : ''}`}
            data-testid="hour-row"
            data-pace={row.pace}
            aria-current={row.isCurrent ? 'time' : undefined}
            ref={row.hourStart === currentKey ? currentRef : undefined}
          >
            <span className="op-hour-label tabular-nums">
              {row.isCurrent && <span className="op-hour-live" aria-hidden="true" />}
              <time dateTime={row.hourStart}>{row.label}</time>
            </span>
            <progress
              className={`op-hour-bar is-${row.pace}`}
              max={row.target > 0 ? row.target : 1}
              value={row.target > 0 ? Math.min(row.good, row.target) : 0}
              aria-label={barLabel(row, unit)}
              aria-valuetext={barLabel(row, unit)}
            />
            <span className="op-hour-qty tabular-nums">{quantityText(row, unit)}</span>
            {row.downtime > 0 && (
              <span className="op-hour-loss op-hour-loss-down" title={downtimeTitle(row.downtime)}>
                {row.downtime}m
                <span className="visually-hidden"> downtime</span>
              </span>
            )}
            {row.scrap > 0 && (
              <span className="op-hour-loss op-hour-loss-scrap" title={scrapTitle(row.scrap)}>
                {row.scrap} scrap
                <span className="visually-hidden">
                  {row.scrap === 1 ? ' piece' : ' pieces'}
                </span>
              </span>
            )}
          </li>
        ))}
      </ol>
    </section>
  )
}
