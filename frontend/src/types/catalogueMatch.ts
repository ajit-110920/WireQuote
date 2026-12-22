export type MatchConfidenceLevel = 'high' | 'medium' | 'low'
export type MatchStatus = 'matched' | 'ambiguous' | 'unmatched'
export type UnitCompatibility = 'exact' | 'compatible' | 'mismatch' | 'unknown'
export type DetectedIntent = 'material' | 'service' | 'combined' | 'unknown'

export interface CatalogueMatchQueryItem {
  query_index?: number
  raw_text: string
  quantity?: string | number | null
  unit?: string | null
  preferred_item_type?: 'any' | 'material' | 'service'
  preferred_brand?: string | null
}

export interface CatalogueMatchCandidate {
  item_id: string
  item_type: 'material' | 'service'
  code: string | null
  name: string
  brand: string | null
  model_number: string | null
  specifications: string | null
  description: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  unit_symbol: string | null
  hsn_sac_code: string | null
  selling_price: string
  gst_rate: string
  is_active: boolean
  score: number
  confidence_level: MatchConfidenceLevel
  matched_signals: string[]
  explanation: string
  matched_specs: string[]
  conflicting_specs: string[]
  unit_compatibility: UnitCompatibility
  unit_warning: string | null
  historical_hints: string[]
}

export interface HistoricalSupportNote {
  document_id: string
  document_title: string
  document_date: string | null
  source_reference: string | null
  source_locator: string
  excerpt: string
  review_status: 'approved'
}

export interface CatalogueMatchItemResult {
  query_index: number
  raw_text: string
  detected_intent: DetectedIntent
  parsed_unit: string | null
  parsed_specs: Record<string, unknown>
  match_status: MatchStatus
  confidence_level: MatchConfidenceLevel | 'none'
  requires_confirmation: boolean
  primary_candidate: CatalogueMatchCandidate | null
  alternatives: CatalogueMatchCandidate[]
  combined_notice: string | null
  historical_evidence: HistoricalSupportNote[]
  warnings: string[]
  explanation: string
}

export interface CatalogueMatchBatchResponse {
  company_id: string
  total_queries: number
  matched_count: number
  ambiguous_count: number
  unmatched_count: number
  deterministic_resolved_count: number
  semantic_search_used: boolean
  semantic_notice: string | null
  historical_context_used: boolean
  ai_requests_made: number
  catalogue_items_indexed: number
  latency_ms: number
  results: CatalogueMatchItemResult[]
}

export interface CatalogueMatchStatusResponse {
  company_id: string
  active_materials_count: number
  active_services_count: number
  total_active_catalogue_items: number
  indexed_embeddings_count: number
  stale_or_unindexed_count: number
  embedding_config_version: string
  ai_enabled: boolean
  ai_available: boolean
}

export interface CatalogueReindexResponse {
  company_id: string
  scanned_items: number
  indexed_count: number
  remaining_unindexed: number
  ai_requests_made: number
  notice: string | null
}
