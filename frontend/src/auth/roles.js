export const ROLES = {
  OPERATOR: 'operator',
  SUPERVISOR: 'supervisor',
  ADMINISTRATOR: 'administrator',
  REPORTING: 'reporting',
}

/** Which roles may open each area. The backend enforces the same rules per endpoint. */
export const AREA_ROLES = {
  operator: [ROLES.OPERATOR, ROLES.SUPERVISOR, ROLES.ADMINISTRATOR],
  dashboard: [ROLES.SUPERVISOR, ROLES.ADMINISTRATOR, ROLES.REPORTING],
  admin: [ROLES.ADMINISTRATOR],
}

export function hasAnyRole(user, roles) {
  return Boolean(user) && roles.some((role) => user.roles.includes(role))
}
