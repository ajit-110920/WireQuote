import type {
  AuthMeResponse,
  CompanyCreatePayload,
  CompanyResponse,
  CompanyUpdatePayload,
} from '@/types/auth'
import type {
  CustomerCreatePayload,
  CustomerListParams,
  CustomerListResponse,
  CustomerResponse,
  CustomerUpdatePayload,
} from '@/types/customer'
import type { HealthStatus } from '@/types/health'

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, '')
}

async function extractErrorMessage(
  response: Response,
  fallback: string,
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string' && body.detail.trim()) {
      return body.detail
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as { msg?: unknown }
      if (typeof first?.msg === 'string' && first.msg.trim()) {
        return first.msg
      }
    }
  } catch {
    // Ignore non-JSON error responses
  }
  return fallback
}

async function requestJson<T>(
  path: string,
  options: {
    method: 'GET' | 'POST' | 'PATCH'
    accessToken: string
    companyId?: string
    body?: unknown
    fallbackError: string
    signal?: AbortSignal
  },
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    Authorization: `Bearer ${options.accessToken}`,
  }
  if (options.companyId) {
    headers['X-Company-ID'] = options.companyId
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(`${getApiBaseUrl()}${path}`, {
    method: options.method,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(response, options.fallbackError)
    throw new ApiError(response.status, `${message}${message.includes('status') ? '' : ''}`)
  }

  return (await response.json()) as T
}

export async function fetchHealthStatus(
  signal?: AbortSignal,
): Promise<HealthStatus> {
  const url = `${getApiBaseUrl()}/api/v1/health`
  const response = await fetch(url, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`)
  }

  return (await response.json()) as HealthStatus
}

export async function fetchAuthMe(
  accessToken: string,
  signal?: AbortSignal,
): Promise<AuthMeResponse> {
  return requestJson<AuthMeResponse>('/api/v1/auth/me', {
    method: 'GET',
    accessToken,
    fallbackError: 'Session verification failed',
    signal,
  })
}

export async function createCompany(
  accessToken: string,
  payload: CompanyCreatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies', {
    method: 'POST',
    accessToken,
    body: payload,
    fallbackError: 'Company creation failed',
    signal,
  })
}

export async function fetchCurrentCompany(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies/current', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load company profile',
    signal,
  })
}

export async function updateCurrentCompany(
  accessToken: string,
  companyId: string,
  payload: CompanyUpdatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies/current', {
    method: 'PATCH',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to update company profile',
    signal,
  })
}

export async function fetchCustomers(
  accessToken: string,
  companyId: string,
  params: CustomerListParams = {},
  signal?: AbortSignal,
): Promise<CustomerListResponse> {
  const query = new URLSearchParams()
  if (params.page) {
    query.set('page', String(params.page))
  }
  if (params.pageSize) {
    query.set('page_size', String(params.pageSize))
  }
  if (params.search && params.search.trim()) {
    query.set('search', params.search.trim())
  }
  if (params.status) {
    query.set('status', params.status)
  }
  if (params.customerType) {
    query.set('customer_type', params.customerType)
  }
  if (params.sortBy) {
    query.set('sort_by', params.sortBy)
  }
  if (params.sortDir) {
    query.set('sort_dir', params.sortDir)
  }

  const qs = query.toString()
  return requestJson<CustomerListResponse>(
    `/api/v1/customers${qs ? `?${qs}` : ''}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load customers',
      signal,
    },
  )
}

export async function fetchCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load customer',
      signal,
    },
  )
}

export async function createCustomer(
  accessToken: string,
  companyId: string,
  payload: CustomerCreatePayload,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>('/api/v1/customers', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create customer',
    signal,
  })
}

export async function updateCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  payload: CustomerUpdatePayload,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update customer',
      signal,
    },
  )
}

export async function archiveCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive customer',
      signal,
    },
  )
}

export async function restoreCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore customer',
      signal,
    },
  )
}
