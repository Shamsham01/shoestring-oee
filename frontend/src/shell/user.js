const ORDER = ['administrator', 'supervisor', 'reporting', 'operator']

const LABELS = {
  administrator: 'Administrator',
  supervisor: 'Supervisor',
  reporting: 'Reporting',
  operator: 'Shift operator',
}

export function roleLabels(roles = []) {
  const known = ORDER.filter((role) => roles.includes(role)).map((role) => LABELS[role])
  const extra = roles.filter((role) => !LABELS[role])
  return [...known, ...extra]
}

export function primaryRole(roles = []) {
  const labels = roleLabels(roles)
  return labels[0] || 'no role'
}

export function initials(name) {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return '?'
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
}
