import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  archiveCustomer,
  createCompany,
  createCustomer,
  fetchAuthMe,
  fetchCurrentCompany,
  fetchCustomer,
  fetchCustomers,
  fetchHealthStatus,
  getApiBaseUrl,
  restoreCustomer,
  updateCurrentCompany,
  updateCustomer,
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

  it('calls tenant customer endpoints with Bearer JWT, X-Company-ID, and query params', async () => {
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    const customerId = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
    const customer = {
      id: customerId,
      company_id: companyId,
      customer_type: 'business' as const,
      name: 'Apex Builders',
      business_name: 'Apex Builders Pvt Ltd',
      contact_person: 'Rohan',
      email: 'rohan@apex.test',
      phone: '+91 9876543210',
      alternate_phone: null,
      billing_address: '12 MG Road',
      site_address: 'Plot 7, Indiranagar',
      city: 'Bengaluru',
      state: 'Karnataka',
      postal_code: '560001',
      country: 'India',
      tax_id: '29ABCDE1234F1Z5',
      notes: 'Main panel upgrade',
      is_active: true,
      created_by: '11111111-1111-1111-1111-111111111111',
      created_at: '2026-12-10T00:00:00Z',
      updated_at: '2026-12-10T00:00:00Z',
    }

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          items: [customer],
          total: 1,
          page: 2,
          page_size: 10,
          total_pages: 1,
        }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => customer })
      .mockResolvedValueOnce({ ok: true, json: async () => customer })
      .mockResolvedValueOnce({ ok: true, json: async () => customer })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ ...customer, is_active: false }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => customer })
    vi.stubGlobal('fetch', fetchMock)

    const listed = await fetchCustomers('jwt-token', companyId, {
      page: 2,
      pageSize: 10,
      search: 'Apex',
      status: 'active',
      customerType: 'business',
      sortBy: 'name',
      sortDir: 'asc',
    })
    expect(listed.items).toHaveLength(1)
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://127.0.0.1:8000/api/v1/customers?page=2&page_size=10&search=Apex&status=active&customer_type=business&sort_by=name&sort_dir=asc',
      expect.objectContaining({
        method: 'GET',
        headers: expect.objectContaining({
          Authorization: 'Bearer jwt-token',
          'X-Company-ID': companyId,
        }),
      }),
    )

    await fetchCustomer('jwt-token', companyId, customerId)
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      `http://127.0.0.1:8000/api/v1/customers/${customerId}`,
      expect.objectContaining({ method: 'GET' }),
    )

    await createCustomer('jwt-token', companyId, {
      customer_type: 'business',
      name: 'Apex Builders',
      business_name: 'Apex Builders Pvt Ltd',
      country: 'India',
    })
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      'http://127.0.0.1:8000/api/v1/customers',
      expect.objectContaining({ method: 'POST' }),
    )

    await updateCustomer('jwt-token', companyId, customerId, { city: 'Mysuru' })
    expect(fetchMock).toHaveBeenNthCalledWith(
      4,
      `http://127.0.0.1:8000/api/v1/customers/${customerId}`,
      expect.objectContaining({ method: 'PATCH' }),
    )

    const archived = await archiveCustomer('jwt-token', companyId, customerId)
    expect(archived.is_active).toBe(false)
    expect(fetchMock).toHaveBeenNthCalledWith(
      5,
      `http://127.0.0.1:8000/api/v1/customers/${customerId}/archive`,
      expect.objectContaining({ method: 'POST' }),
    )

    const restored = await restoreCustomer('jwt-token', companyId, customerId)
    expect(restored.is_active).toBe(true)
    expect(fetchMock).toHaveBeenNthCalledWith(
      6,
      `http://127.0.0.1:8000/api/v1/customers/${customerId}/restore`,
      expect.objectContaining({ method: 'POST' }),
    )
  })
})
