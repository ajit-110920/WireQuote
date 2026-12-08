import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchHealthStatus, getApiBaseUrl } from '@/lib/api'

describe('api client', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('returns default API base URL when env var is unset', () => {
    expect(getApiBaseUrl()).toBe('http://127.0.0.1:8000')
  })

  it('fetches and parses health status from backend', async () => {
    const payload = {
      status: 'ok',
      service: 'WireQuote API',
      version: '0.1.0',
      environment: 'development',
      timestamp: '2026-12-08T13:00:00Z',
    }

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => payload,
    })
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchHealthStatus()

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/api/v1/health',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(result).toEqual(payload)
  })

  it('throws an error when backend returns non-OK response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
      }),
    )

    await expect(fetchHealthStatus()).rejects.toThrow(
      'Health check failed with status 503',
    )
  })
})

