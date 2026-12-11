import type {
  AuthMeResponse,
  CompanyCreatePayload,
  CompanyResponse,
  CompanyUpdatePayload,
} from '@/types/auth'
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
  const url = `${getApiBaseUrl()}/api/v1/auth/me`
  const response = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${accessToken}`,
    },
    signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      `Session verification failed with status ${response.status}`,
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as AuthMeResponse
}

export async function createCompany(
  accessToken: string,
  payload: CompanyCreatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  const url = `${getApiBaseUrl()}/api/v1/companies`
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
    },
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      `Company creation failed with status ${response.status}`,
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as CompanyResponse
}

export async function fetchCurrentCompany(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  const url = `${getApiBaseUrl()}/api/v1/companies/current`
  const response = await fetch(url, {
    method: 'GET',
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${accessToken}`,
      'X-Company-ID': companyId,
    },
    signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      `Failed to load company profile (status ${response.status})`,
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as CompanyResponse
}

export async function updateCurrentCompany(
  accessToken: string,
  companyId: string,
  payload: CompanyUpdatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  const url = `${getApiBaseUrl()}/api/v1/companies/current`
  const response = await fetch(url, {
    method: 'PATCH',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
      'X-Company-ID': companyId,
    },
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      `Failed to update company profile (status ${response.status})`,
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as CompanyResponse
}
