export type PreferredLanguage =
  | 'auto'
  | 'en'
  | 'hi'
  | 'mr'
  | 'hinglish'
  | 'marathi_roman'

export type ProposalStatus =
  | 'pending'
  | 'accepted'
  | 'applied'
  | 'saved'
  | 'rejected'
  | 'expired'
  | 'superseded'
  | 'conflict'
  | 'failed'
  | 'undone'

export interface AssistantReferenceCard {
  source_type:
    | 'catalogue_material'
    | 'catalogue_service'
    | 'historical_quotation'
    | 'approved_historical_doc'
  reference: string
  date?: string | null
  item_name: string
  unit?: string | null
  rate?: string | null
  currency_code: string
  eligibility: 'eligible' | 'excluded' | 'catalogue_current'
  confidence?: 'high' | 'medium' | 'low' | 'insufficient_evidence' | null
  explanation: string
}

export interface AssistantClarificationPrompt {
  question: string
  reason: string
  options: string[]
}

export interface AssistantAffectedItemPreview {
  item_id?: string | null
  name: string
  field: string
  current_value?: string | null
  proposed_value?: string | null
}

export interface AssistantProposalPreview {
  previous_total?: string | null
  updated_total?: string | null
  financial_difference?: string | null
  currency_code?: string
  affected_items?: AssistantAffectedItemPreview[]
  warnings?: string[]
  assumptions?: string[]
  preserves_manual_rates?: boolean
}

export interface AssistantProposalResponse {
  id: string
  conversation_id: string
  target_quotation_id?: string | null
  expected_quotation_version?: number | null
  action_batch: Array<{
    action_type: string
    summary: string
    requires_confirmation?: boolean
    current_value?: string | null
    proposed_value?: string | null
    warnings?: string[]
  }>
  preview_summary: AssistantProposalPreview
  status: ProposalStatus
  applied_quotation_id?: string | null
  applied_quotation_version?: number | null
  created_at?: string | null
  resolved_at?: string | null
}

export interface AssistantConversationResponse {
  id: string
  company_id: string
  title: string
  preferred_language: PreferredLanguage
  active_quotation_id?: string | null
  context_state: Record<string, unknown>
  context_summary?: string | null
  message_count: number
  is_archived: boolean
  created_at?: string | null
  updated_at?: string | null
}

export interface AssistantConversationListResponse {
  items: AssistantConversationResponse[]
  total: number
  page: number
  page_size: number
}

export interface AssistantMessageResponse {
  id: string
  conversation_id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  detected_language?: string | null
  structured_payload: {
    intent?: string
    references?: AssistantReferenceCard[]
    financial_summary?: Record<string, unknown> | null
    clarification?: AssistantClarificationPrompt | null
    warnings?: string[]
  }
  orchestration_mode:
    | 'deterministic'
    | 'ai_structured'
    | 'hybrid'
    | 'fallback_deterministic'
  created_at?: string | null
}

export interface AssistantConversationDetailResponse {
  conversation: AssistantConversationResponse
  messages: AssistantMessageResponse[]
  pending_proposal?: AssistantProposalResponse | null
}

export interface AssistantTurnResponse {
  replayed: boolean
  user_message: AssistantMessageResponse
  assistant_message: AssistantMessageResponse
  proposal?: AssistantProposalResponse | null
  detected_language: string
  intent: string
  orchestration_mode:
    | 'deterministic'
    | 'ai_structured'
    | 'hybrid'
    | 'fallback_deterministic'
  clarification?: AssistantClarificationPrompt | null
  references: AssistantReferenceCard[]
  financial_summary?: Record<string, unknown> | null
  warnings: string[]
  ai_requests_made: number
  tokens_used: number
  latency_ms: number
}

export interface AssistantProposalResolveResponse {
  replayed: boolean
  proposal_id: string
  proposal_status: ProposalStatus
  applied_quotation_id?: string | null
  applied_quotation_version?: number | null
  saved_to_database: boolean
  updated_grand_total?: string | null
  currency_code: string
  message: string
  warnings: string[]
}

export interface AssistantSuggestedPromptsResponse {
  prompts: string[]
  role: string
  has_active_quotation: boolean
}
