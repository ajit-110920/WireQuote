export type RateItemType = 'material' | 'service' | 'custom' | 'combined'
export type RateConfidenceCategory = 'high' | 'medium' | 'low' | 'insufficient_evidence'
export type RateFeedbackDecision = 'accepted' | 'modified' | 'dismissed' | 'manual'
export type RateEvidenceSourceType =
  | 'accepted_quotation'
  | 'issued_quotation'
  | 'approved_historical_doc'

export interface RateSuggestionQueryItem {
  query_index: number
  item_type: RateItemType
  catalogue_item_id?: string | null
  description: string
  unit?: string | null
  quantity?: string | null
  currency_code?: string
  current_rate?: string | null
  scope_confirmed?: boolean
}

export interface RateSuggestionBatchPayload {
  exclude_quotation_id?: string | null
  project_type?: string | null
  items: RateSuggestionQueryItem[]
}

export interface RateEvidenceItem {
  source_type: RateEvidenceSourceType
  source_id: string
  source_reference: string | null
  evidence_date: string | null
  description: string
  unit: string | null
  quantity: string | null
  normalized_unit_rate: string
  original_unit_rate: string | null
  currency_code: string
  status_reliability_label: string
  spec_similarity: number
  recency_weight: number
  total_weight: number
  is_outlier: boolean
  is_stale: boolean
  notes: string[]
}

export interface RejectedEvidenceNote {
  source_type: string
  source_reference: string | null
  reason: string
}

export interface RateTrendPoint {
  evidence_date: string
  normalized_unit_rate: string
  source_type: RateEvidenceSourceType
}

export interface RateProfitabilityInfo {
  known_cost: string
  cost_source: 'material_purchase_price' | 'service_cost_price'
  suggested_gross_profit: string | null
  suggested_gross_margin_pct: string | null
  suggested_markup_pct: string | null
  target_gross_margin_pct: string | null
  target_margin_price: string | null
  below_cost_warning: boolean
  current_rate_below_cost_warning: boolean
}

export interface RateSuggestionResult {
  query_index: number
  item_type: RateItemType
  catalogue_item_id: string | null
  description: string
  currency_code: string
  normalized_unit: string | null
  suggested_rate: string | null
  suggested_range_low: string | null
  suggested_range_high: string | null
  catalogue_rate: string | null
  current_quotation_rate: string | null
  historical_median: string | null
  weighted_median: string | null
  latest_comparable_rate: string | null
  comparable_evidence_count: number
  accepted_evidence_count: number
  outlier_count: number
  stale_evidence_count: number
  confidence_category: RateConfidenceCategory
  evidence_oldest_date: string | null
  evidence_latest_date: string | null
  price_movement_pct: string | null
  catalogue_vs_historical_pct: string | null
  scope_blocked: boolean
  requires_manual_rate: boolean
  reasons: string[]
  warnings: string[]
  evidence: RateEvidenceItem[]
  rejected_evidence: RejectedEvidenceNote[]
  trend_points: RateTrendPoint[]
  profitability: RateProfitabilityInfo | null
}

export interface RateSuggestionBatchResponse {
  company_id: string
  total_items: number
  covered_items_count: number
  insufficient_evidence_count: number
  scope_blocked_count: number
  db_queries_executed: number
  ai_requests_made: number
  latency_ms: number
  results: RateSuggestionResult[]
}

export interface RateFeedbackPayload {
  quotation_id?: string | null
  item_type: RateItemType
  catalogue_item_id?: string | null
  decision: RateFeedbackDecision
  suggested_rate?: string | null
  chosen_rate?: string | null
  currency_code?: string
  confidence_category: RateConfidenceCategory
  evidence_count?: number
}

export interface RateSettingsResponse {
  company_id: string
  target_gross_margin_pct: string | null
  stale_evidence_days: number
  updated_at: string | null
}
