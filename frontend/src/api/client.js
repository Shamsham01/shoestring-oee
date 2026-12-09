const API_ROOT = '/api/v1'
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export class ApiError extends Error {
  constructor(status, code, message, details = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

function readCookie(name) {
  const prefix = `${name}=`
  const match = document.cookie.split('; ').find((part) => part.startsWith(prefix))
  return match ? decodeURIComponent(match.slice(prefix.length)) : null
}

async function ensureCsrfCookie() {
  if (!readCookie('csrftoken')) {
    await request('/auth/csrf/')
  }
  return readCookie('csrftoken')
}

async function send(path, { method, body, signal, headers }) {
  try {
    return await fetch(`${API_ROOT}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
      signal,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check the connection and try again.')
  }
}

/** Fetch JSON from the API and normalise every failure to an ApiError. */
export async function request(path, { method = 'GET', body, signal } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (!SAFE_METHODS.has(method)) {
    // Django rotates the token at login, so it is read fresh for every request.
    headers['X-CSRFToken'] = await ensureCsrfCookie()
  }

  const response = await send(path, { method, body, signal, headers })
  if (response.status === 204) return null

  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = data?.error
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? `Request failed with status ${response.status}.`,
      error?.details ?? null,
    )
  }
  return data
}

export const api = {
  /** Health returns a body for both 200 and 503, so it bypasses error mapping. */
  async health(signal) {
    const response = await send('/health/', { method: 'GET', signal, headers: { Accept: 'application/json' } })
    const data = await response.json().catch(() => null)
    if (!data) throw new ApiError(response.status, 'http_error', 'The server returned an unexpected response.')
    return data
  },
  me: (signal) => request('/auth/me/', { signal }),
  login: (username, password) => request('/auth/login/', { method: 'POST', body: { username, password } }),
  logout: () => request('/auth/logout/', { method: 'POST' }),
  systemStatus: (signal) => request('/system/status/', { signal }),
}
