import type { HealthStatus } from '@/types/health'

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000'

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, '')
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

