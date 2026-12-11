import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  createCompany,
  fetchAuthMe,
  fetchCurrentCompany,
  fetchHealthStatus,
  getApiBaseUrl,
  updateCurrentCompany,
} from '@/lib/api'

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

  it('fetches /api/v1/auth/me with Bearer token', async () => {
    const payload = {
      user_id: '11111111-1111-1111-1111-111111111111',
      email: 'contractor@example.com',
      role: 'authenticated',
      profile: {
        id: '11111111-1111-1111-1111-111111111111',
        email: 'contractor@example.com',
        full_name: 'Alex Spark',
        created_at: null,
        updated_at: null,
      },
      memberships: [],
    }

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => payload,
    })
    vi.stubGlobal('fetch', fetchMock)

    const result = await fetchAuthMe('jwt-token-value')

    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/api/v1/auth/me',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({
          Authorization: 'Bearer jwt-token-value',
        }),
      }),
    )
    expect(result).toEqual(payload)
  })

  it('throws ApiError with backend detail on 401', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        json: async () => ({ detail: 'Invalid or expired authentication token.' }),
      }),
    )

    await expect(fetchAuthMe('expired-token')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      message: 'Invalid or expired authentication token.',
    })

    const err = new ApiError(401, 'Unauthorized')
    expect(err.status).toBe(401)
  })

  it('calls tenant company endpoints with Bearer JWT and X-Company-ID header', async () => {
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    const companyResponse = {
      id: companyId,
      name: 'Summit Electrical',
      slug: null,
      email: 'quotes@summit.test',
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'AUD',
      default_tax_rate: 10,
      quote_prefix: 'SE-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: '11111111-1111-1111-1111-111111111111',
      created_at: '2026-12-10T00:00:00Z',
      updated_at: '2026-12-10T00:00:00Z',
      current_role: 'owner',
    }

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => companyResponse,
    })
    vi.stubGlobal('fetch', fetchMock)

    const created = await createCompany('jwt-token', {
      name: 'Summit Electrical',
      currency_code: 'AUD',
      default_tax_rate: 10,
      quote_prefix: 'SE-',
    })
    expect(created.id).toBe(companyId)
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:8000/api/v1/companies',
      expect.objectContaining({ method: 'POST' }),
    )

    await fetchCurrentCompany('jwt-token', companyId)
    expect(fetchMock).toHaveBeenLastCalledWith(
      'http://127.0.0.1:8000/api/v1/companies/current',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({
          Authorization: 'Bearer jwt-token',
          'X-Company-ID': companyId,
        }),
      }),
    )

    await updateCurrentCompany('jwt-token', companyId, { quote_prefix: 'SUM-' })
    expect(fetchMock).toHaveBeenLastCalledWith(
      'http://127.0.0.1:8000/api/v1/companies/current',
      expect.objectContaining({
        method: 'PATCH',
        headers: expect.objectContaining({
          Authorization: 'Bearer jwt-token',
          'X-Company-ID': companyId,
        }),
      }),
    )
  })
})
