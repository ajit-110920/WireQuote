import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AISettingsSection } from '@/components/settings/AISettingsSection'

const COMPANY_ID = '11111111-1111-1111-1111-111111111111'

vi.mock('@/context/auth-context', () => ({
  useAuth: () => ({
    session: { access_token: 'mock-jwt-token' },
  }),
}))

describe('Milestone 4.1 AISettingsSection', () => {
  afterEach(() => {
    cleanup()
  })

  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('displays disabled/unavailable AI notice, usage metrics, updates limits for owner, and runs smoke test', async () => {
    let isEnabled = true
    let reqLimit = 500
    let requestsUsed = 4

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/v1/ai/status')) {
        return {
          ok: true,
          json: async () => ({
            ai_enabled: true,
            provider_configured: true,
            available: true,
            company_available: isEnabled,
            unavailable_reason: isEnabled ? null : 'AI features are paused for this company.',
            provider: 'gemini',
            generation_model: 'gemini-4-hydrogen',
            embedding_model: 'gemini-embedding-001',
            request_timeout_seconds: 30,
            max_retries: 3,
            max_input_tokens: 16384,
            max_output_tokens: 2048,
            max_response_bytes: 65536,
            settings: {
              company_id: COMPANY_ID,
              is_ai_enabled: isEnabled,
              monthly_request_limit: reqLimit,
              monthly_token_limit: 2000000,
              max_concurrent_requests: 5,
              updated_at: '2026-12-17T00:00:00Z',
            },
          }),
        }
      }
      if (url.includes('/api/v1/ai/usage')) {
        return {
          ok: true,
          json: async () => ({
            settings: {
              company_id: COMPANY_ID,
              is_ai_enabled: isEnabled,
              monthly_request_limit: reqLimit,
              monthly_token_limit: 2000000,
              max_concurrent_requests: 5,
              updated_at: '2026-12-17T00:00:00Z',
            },
            summary: {
              billing_period_start: '2026-12-01',
              requests_used: requestsUsed,
              succeeded_count: requestsUsed,
              failed_count: 0,
              active_concurrent_requests: 0,
              input_tokens: 800,
              output_tokens: 400,
              total_tokens: 1200,
              estimated_cost_usd: null,
            },
            recent_logs: [],
          }),
        }
      }
      if (url.endsWith('/api/v1/ai/settings') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as {
          is_ai_enabled: boolean
          monthly_request_limit: number
        }
        isEnabled = body.is_ai_enabled
        reqLimit = body.monthly_request_limit
        return {
          ok: true,
          json: async () => ({
            company_id: COMPANY_ID,
            is_ai_enabled: isEnabled,
            monthly_request_limit: reqLimit,
            monthly_token_limit: 2000000,
            max_concurrent_requests: 5,
            updated_at: '2026-12-17T01:00:00Z',
          }),
        }
      }
      if (url.endsWith('/api/v1/ai/smoke-test') && init?.method === 'POST') {
        requestsUsed += 1
        return {
          ok: true,
          json: async () => ({
            status: 'ok',
            provider: 'gemini',
            model: 'gemini-4-hydrogen',
            duration_ms: 145,
            input_tokens: 20,
            output_tokens: 12,
            total_tokens: 32,
            estimated_cost_usd: null,
            parsed: {
              status: 'ok',
              domain: 'electrical_contracting',
              echo_code: 'WQ-PING',
              schema_version: 1,
            },
          }),
        }
      }
      return { ok: false, status: 404, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <AISettingsSection
        companyId={COMPANY_ID}
        canManageCompany={true}
        activeRole="owner"
      />,
    )

    expect(await screen.findByTestId('ai-availability-badge')).toHaveTextContent('Available')
    expect(screen.getByTestId('ai-requests-used')).toHaveTextContent('4 / 500')
    expect(screen.getByTestId('ai-tokens-used')).toHaveTextContent('1,200')

    // Run synthetic connectivity smoke test
    fireEvent.click(screen.getByRole('button', { name: 'Run Connectivity Check' }))
    expect(await screen.findByText(/AI Connectivity Verified/i)).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByTestId('ai-requests-used')).toHaveTextContent('5 / 500')
    })

    // Update monthly request limit
    fireEvent.change(screen.getByLabelText(/Monthly request limit/i), {
      target: { value: '750' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save AI Settings' }))
    expect(await screen.findByText('Company AI usage controls updated.')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByTestId('ai-requests-used')).toHaveTextContent('5 / 750')
    })
  })

  it('enforces read-only UI for estimator/viewer and surfaces unavailable reason safely', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/v1/ai/status')) {
        return {
          ok: true,
          json: async () => ({
            ai_enabled: false,
            provider_configured: false,
            available: false,
            company_available: false,
            unavailable_reason: 'Platform AI is currently disabled by server configuration (AI_ENABLED=false).',
            provider: 'gemini',
            generation_model: 'gemini-4-hydrogen',
            embedding_model: 'gemini-embedding-001',
            request_timeout_seconds: 30,
            max_retries: 3,
            max_input_tokens: 16384,
            max_output_tokens: 2048,
            max_response_bytes: 65536,
            settings: {
              company_id: COMPANY_ID,
              is_ai_enabled: true,
              monthly_request_limit: 500,
              monthly_token_limit: 2000000,
              max_concurrent_requests: 5,
              updated_at: null,
            },
          }),
        }
      }
      if (url.includes('/api/v1/ai/usage')) {
        return {
          ok: true,
          json: async () => ({
            settings: {
              company_id: COMPANY_ID,
              is_ai_enabled: true,
              monthly_request_limit: 500,
              monthly_token_limit: 2000000,
              max_concurrent_requests: 5,
              updated_at: null,
            },
            summary: {
              billing_period_start: '2026-12-01',
              requests_used: 0,
              succeeded_count: 0,
              failed_count: 0,
              active_concurrent_requests: 0,
              input_tokens: 0,
              output_tokens: 0,
              total_tokens: 0,
              estimated_cost_usd: null,
            },
            recent_logs: [],
          }),
        }
      }
      return { ok: false, status: 404, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <AISettingsSection
        companyId={COMPANY_ID}
        canManageCompany={false}
        activeRole="estimator"
      />,
    )

    expect(await screen.findByTestId('ai-availability-badge')).toHaveTextContent(
      'Disabled / Unavailable',
    )
    expect(screen.getByText(/AI_ENABLED=false/i)).toBeInTheDocument()
    expect(screen.getByLabelText(/Monthly request limit/i)).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save AI Settings' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Run Connectivity Check' })).not.toBeInTheDocument()
  })
})
