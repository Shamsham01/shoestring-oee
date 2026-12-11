import { describe, expect, it, vi } from 'vitest'
import { api, ApiError, query, request } from '../api/client'

function jsonResponse(status, body) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('API client', () => {
  it('encodes special characters in query parameters', () => {
    expect(query('/jobs/scan/', { code: 'WM+100', station: 'st-1' }))
      .toBe('/jobs/scan/?code=WM%2B100&station=st-1')
    expect(query('/products/lookup/', { code: 'A/B&C' }))
      .toBe('/products/lookup/?code=A%2FB%26C')
  })

  it('returns parsed JSON for successful requests', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(200, { username: 'op1' }))
    await expect(api.me()).resolves.toEqual({ username: 'op1' })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/me/', expect.objectContaining({
      method: 'GET', credentials: 'same-origin',
    }))
  })

  it('maps the error envelope to ApiError', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(401, {
      error: { code: 'not_authenticated', message: 'Log in first.', details: null },
    }))
    const error = await api.me().catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, code: 'not_authenticated', message: 'Log in first.' })
  })

  it('reports network failures without leaking internals', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    await expect(api.me()).rejects.toMatchObject({ status: 0, code: 'network_error' })
  })

  it('handles non-JSON error bodies', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<h1>Bad gateway</h1>', { status: 502 }))
    await expect(request('/x/')).rejects.toMatchObject({ status: 502, code: 'http_error' })
  })

  it('fetches a CSRF cookie before the first unsafe request and sends the token', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      if (url === '/api/v1/auth/csrf/') {
        document.cookie = 'csrftoken=token-123; path=/'
        return new Response(null, { status: 204 })
      }
      return jsonResponse(200, { username: 'op1', display_name: 'op1', roles: [] })
    })
    await api.login('op1', 'secret')
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/v1/auth/csrf/', '/api/v1/auth/login/'])
    const [, options] = fetchMock.mock.calls[1]
    expect(options.method).toBe('POST')
    expect(options.headers['X-CSRFToken']).toBe('token-123')
    expect(JSON.parse(options.body)).toEqual({ username: 'op1', password: 'secret' })
  })

  it('returns the health body for a degraded (503) server', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(jsonResponse(503, { status: 'degraded', database: 'unavailable', version: 'x' }))
    await expect(api.health()).resolves.toMatchObject({ status: 'degraded' })
  })
})
