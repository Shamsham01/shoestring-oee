/** Display helpers. A missing figure is never rendered as 0% or as a zero cost. */

export function ratioText(factor) {
  if (!factor || factor.available !== true
      || factor.numerator == null || factor.denominator == null || factor.denominator === 0) {
    return missing('Not available', factor?.reason_label || '')
  }
  const percent = (100 * factor.numerator) / factor.denominator
  const rounded = Math.round(percent * 10) / 10
  const shown = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)
  return value(`${shown}%`, `${factor.numerator} of ${factor.denominator}`)
}

export function countText(count, reasonLabel) {
  if (count == null) return missing('Not available', reasonLabel || '')
  return value(String(count), '')
}

export function durationText(seconds, reasonLabel) {
  if (seconds == null) return missing('Not available', reasonLabel || '')
  const whole = Math.max(0, Math.trunc(seconds))
  if (whole < 60) return value(`${whole} s`, '')
  const minutes = Math.floor(whole / 60)
  const rest = whole % 60
  return value(rest ? `${minutes} min ${rest} s` : `${minutes} min`, '')
}

export function costText(figure) {
  if (!figure || figure.available !== true || figure.amount == null) {
    if (figure?.reason === 'no_cost_set') return missing('No cost set', '')
    return missing('Not available', figure?.reason_label || '')
  }
  return value(figure.amount, '')
}

function missing(primary, detail) {
  return { kind: 'missing', primary, detail }
}

function value(primary, detail) {
  return { kind: 'value', primary, detail }
}
