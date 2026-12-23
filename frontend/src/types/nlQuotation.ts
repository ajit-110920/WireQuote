import type {
  CatalogueMatchCandidate,
  HistoricalSupportNote,
  UnitCompatibility,
} from '@/types/catalogueMatch'
import type {
  DiscountType,
  GstPricingMode,
  RequestedAdvanceType,
  TaxMode,
  TaxTreatment,
} from '@/types/quotation'

export type NLRateSource = 'catalogue' | 'explicit_user_input' | 'manual_entry' | 'missing'

export type NLClarificationCategory =
  | 'missing_quantity'
  | 'missing_rating'
  | 'ambiguous_customer'
  | 'missing_rate'
  | 'supply_vs_install'
  | 'conflicting_tax'
  | 'incompatible_unit'
  | 'ambiguous_catalogue'
  | 'rate_override_review'
  | 'duplicate_item'
  | 'double_charging_risk'

export interface NLClarificationOption {
  option_id: string
  label: string
  value: string
  item_type?: 'material' | 'service' | 'custom' | null
  metadata?: Record<string, unknown>
}

export interface NLClarificationQuestion {
  question_id: string
  category: NLClarificationCategory
  target_item_index: number | null
  prompt: string
  options: NLClarificationOption[]
  allow_custom_input: boolean
}

export interface NLClarificationAnswer {
  question_id: string
  target_item_index?: number | null
  category: NLClarificationCategory
  selected_option_id?: string | null
  answer_text: string
}

export interface NLPreservedItemInput {
  item_index: number
  source_text: string
  section_key?: string | null
  item_type: 'material' | 'service' | 'custom'
  material_id?: string | null
  service_id?: string | null
  item_code?: string | null
  name: string
  description?: string | null
  hsn_sac_code?: string | null
  unit_name: string
  unit_symbol?: string | null
  quantity: string | null
  unit_price: string | null
  rate_source: NLRateSource
  discount_type: DiscountType
  discount_value: string
  tax_treatment: TaxTreatment
  gst_rate: string
  confirmed: boolean
}

export interface NLQuotationGeneratePayload {
  prompt_text: string
  customer_id?: string | null
  use_ai?: boolean
  use_semantic_matching?: boolean
  include_historical_context?: boolean
  preserve_items?: NLPreservedItemInput[]
  clarification_answers?: NLClarificationAnswer[]
}

export interface NLCustomerMatchCandidate {
  id: string
  name: string
  business_name: string | null
  city: string | null
  state: string | null
  score: number
}

export interface NLCustomerResolution {
  mentioned_name: string | null
  status: 'resolved' | 'ambiguous' | 'unmatched' | 'not_mentioned'
  selected_customer: NLCustomerMatchCandidate | null
  candidates: NLCustomerMatchCandidate[]
}

export interface NLProposalSection {
  client_key: string
  title: string
  description: string | null
  sort_order: number
}

export interface NLProposalItem {
  item_index: number
  source_text: string
  section_key: string | null
  item_intent: 'material' | 'service' | 'combined' | 'unknown'
  item_type: 'material' | 'service' | 'custom'
  material_id: string | null
  service_id: string | null
  item_code: string | null
  name: string
  description: string | null
  hsn_sac_code: string | null
  unit_name: string
  unit_symbol: string | null
  quantity: string | null
  unit_price: string | null
  rate_source: NLRateSource
  explicit_rate: string | null
  catalogue_rate: string | null
  discount_type: DiscountType
  discount_value: string
  tax_treatment: TaxTreatment
  gst_rate: string
  match_status: 'matched' | 'ambiguous' | 'unmatched' | 'preserved'
  confidence_level: 'high' | 'medium' | 'low' | 'none'
  requires_confirmation: boolean
  unit_compatibility: UnitCompatibility
  primary_candidate: CatalogueMatchCandidate | null
  alternatives: CatalogueMatchCandidate[]
  matched_specs: string[]
  conflicting_specs: string[]
  missing_fields: string[]
  warnings: string[]
  historical_evidence: HistoricalSupportNote[]
  is_duplicate_of_index: number | null
}

export interface NLCommercialTermsProposal {
  quotation_title: string
  project_name: string | null
  place_of_supply_state: string | null
  gst_pricing_mode: GstPricingMode
  tax_mode: TaxMode
  quote_discount_type: DiscountType
  quote_discount_value: string
  requested_advance_type: RequestedAdvanceType
  requested_advance_value: string
  payment_terms: string | null
  validity_days: number | null
  customer_notes: string | null
  conflicting_instructions: string[]
}

export interface NLFinancialPreviewSummary {
  calculable_items_count: number
  incomplete_items_count: number
  subtotal_gross: string
  item_discount_total: string
  quote_discount_amount: string
  taxable_amount: string
  cgst_amount: string
  sgst_amount: string
  igst_amount: string
  tax_amount: string
  grand_total: string
  requested_advance_amount: string
  amount_in_words: string
}

export interface NLHistoricalWorkSuggestion {
  document_id: string
  document_title: string
  source_reference: string | null
  source_locator: string
  suggested_scope: string
  review_status: 'approved'
}

export interface NLQuotationProposalResponse {
  company_id: string
  extraction_mode: 'ai_structured' | 'deterministic_fallback'
  detected_languages: string[]
  ai_requests_made: number
  ai_total_tokens: number
  ai_notice: string | null
  historical_context_used: boolean
  customer_resolution: NLCustomerResolution
  commercial_terms: NLCommercialTermsProposal
  sections: NLProposalSection[]
  items: NLProposalItem[]
  clarifications: NLClarificationQuestion[]
  historical_work_suggestions: NLHistoricalWorkSuggestion[]
  financial_preview: NLFinancialPreviewSummary
  warnings: string[]
  ready_to_create_draft: boolean
  latency_ms: number
}
