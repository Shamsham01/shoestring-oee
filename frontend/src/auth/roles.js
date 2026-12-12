export const ROLES = {
  OPERATOR: 'operator',
  SUPERVISOR: 'supervisor',
  ADMINISTRATOR: 'administrator',
  REPORTING: 'reporting',
}

/** Which roles may open each area. The backend enforces the same rules per endpoint. */
export const AREA_ROLES = {
  operator: [ROLES.OPERATOR, ROLES.SUPERVISOR, ROLES.ADMINISTRATOR],
  dashboard: [ROLES.OPERATOR, ROLES.SUPERVISOR, ROLES.ADMINISTRATOR, ROLES.REPORTING],
  andon: [ROLES.OPERATOR, ROLES.SUPERVISOR, ROLES.ADMINISTRATOR],
  admin: [ROLES.ADMINISTRATOR],
  production: [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR],
}

export function adminEntryPath(user) {
  if (hasAnyRole(user, AREA_ROLES.admin)) return '/admin'
  if (hasAnyRole(user, AREA_ROLES.production)) return '/admin/orders'
  if (hasAnyRole(user, [ROLES.REPORTING])) return '/reporting/labour'
  return '/admin'
}

export function hasAnyRole(user, roles) {
  return Boolean(user) && roles.some((role) => user.roles.includes(role))
}
