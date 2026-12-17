export interface CompanyAISettingsResponse {
  company_id: string
  is_ai_enabled: boolean
  monthly_request_limit: number
  monthly_token_limit: number | null
  max_concurrent_requests: number
  updated_at: string | null
}

export interface CompanyAISettingsUpdatePayload {
  is_ai_enabled?: boolean
  monthly_request_limit?: number
  monthly_token_limit?: number | null
  clear_monthly_token_limit?: boolean
  max_concurrent_requests?: number
}

export interface AIStatusResponse {
  ai_enabled: boolean
  provider_configured: boolean
  available: boolean
  company_available: boolean
  unavailable_reason: string | null
  provider: string
  generation_model: string
  embedding_model: string
  request_timeout_seconds: number
  total_timeout_seconds?: number
  max_retries: number
  max_input_tokens: number
  max_output_tokens: number
  max_response_bytes: number
  settings: CompanyAISettingsResponse
}

export interface AIUsageSummaryResponse {
  billing_period_start: string
  requests_used: number
  succeeded_count: number
  failed_count: number
  active_concurrent_requests: number
  reserved_tokens?: number
  input_tokens: number
  output_tokens: number
  total_tokens: number
  partial_usage_count?: number
  estimated_cost_usd: string | number | null
}

export interface AIUsageLogEntryResponse {
  id: string
  company_id: string
  user_id: string
  request_id: string
  operation_type: string
  provider: string
  model: string
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
  estimated_cost_usd: string | number | null
  status: string
  duration_ms: number | null
  error_category: string | null
  created_at: string
  completed_at: string | null
}

export interface AIUsageResponse {
  settings: CompanyAISettingsResponse
  summary: AIUsageSummaryResponse
  recent_logs: AIUsageLogEntryResponse[]
}

export interface AISmokeTestResponse {
  status: 'ok'
  provider: string
  model: string
  duration_ms: number
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
  estimated_cost_usd: string | number | null
  parsed: {
    status: 'ok'
    domain: string
    echo_code: string
    schema_version: number
  }
}
