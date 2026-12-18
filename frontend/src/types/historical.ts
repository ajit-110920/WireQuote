export type HistoricalProcessingStatus =
  | 'queued'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type HistoricalExtractionStatus =
  | 'pending'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type HistoricalReviewStatus =
  | 'unreviewed'
  | 'needs_correction'
  | 'approved'
  | 'rejected'

export type HistoricalIndexingStatus =
  | 'pending'
  | 'processing'
  | 'completed'
  | 'failed'
  | 'skipped'

export type HistoricalItemCategory = 'material' | 'labour_service' | 'other'
export type HistoricalProvenance = 'deterministic' | 'ai_extracted' | 'human_corrected'

export interface HistoricalProcessingJob {
  id: string
  company_id: string
  document_id: string
  stage: 'full_pipeline' | 'extraction_only' | 'indexing_only'
  status: HistoricalProcessingStatus
  attempt_count: number
  max_attempts: number
  progress_pct: number
  progress_message: string | null
  last_error_code: string | null
  last_error_message: string | null
  started_at: string | null
  completed_at: string | null
  cancelled_at: string | null
  created_at: string
  updated_at: string
}

export interface HistoricalDocumentSummary {
  id: string
  company_id: string
  title: string
  original_filename: string
  safe_filename: string
  file_extension: 'pdf' | 'docx'
  mime_type: string
  file_size_bytes: number
  sha256_hash: string
  document_date: string | null
  source_reference: string | null
  external_ai_authorized: boolean
  processing_status: HistoricalProcessingStatus
  extraction_status: HistoricalExtractionStatus
  review_status: HistoricalReviewStatus
  indexing_status: HistoricalIndexingStatus
  page_count: number | null
  ocr_used: boolean
  ocr_status: string
  extraction_confidence: string | null
  attempt_count: number
  last_error_code: string | null
  last_error_message: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  review_notes: string | null
  is_active: boolean
  version: number
  created_at: string
  updated_at: string
}

export interface HistoricalDocumentListResponse {
  items: HistoricalDocumentSummary[]
  total: number
  page: number
  page_size: number
}

export interface HistoricalBulkUploadItemResult {
  filename: string
  status: 'uploaded' | 'duplicate' | 'rejected'
  document: HistoricalDocumentSummary | null
  job: HistoricalProcessingJob | null
  detail: string | null
  error_code: string | null
}

export interface HistoricalBulkUploadResponse {
  uploaded_count: number
  duplicate_count: number
  rejected_count: number
  results: HistoricalBulkUploadItemResult[]
}

export interface HistoricalExtractionMetadata {
  document_id: string
  company_id: string
  extraction_method: 'deterministic' | 'hybrid_ai' | 'human_edited'
  quotation_reference_raw: string | null
  quotation_date_raw: string | null
  quotation_date_normalized: string | null
  currency_raw: string | null
  currency_normalized: string | null
  project_description: string | null
  customer_summary_redacted: string | null
  quoted_total_raw: string | null
  quoted_total_normalized: string | null
  tax_info_raw: string | null
  tax_rate_normalized: string | null
  discounts_raw: string | null
  requested_advance_raw: string | null
  requested_advance_normalized: string | null
  payment_terms: string | null
  commercial_terms: string[]
  source_locators: Record<string, unknown>
  extraction_warnings: string[]
  financial_inconsistency_flagged: boolean
  financial_inconsistency_details: string | null
  extracted_at: string | null
  updated_at: string | null
}

export interface HistoricalExtractedItem {
  id: string
  company_id: string
  document_id: string
  line_index: number
  item_category: HistoricalItemCategory
  description: string
  brand: string | null
  model_number: string | null
  technical_specs: string | null
  normalized_spec_tokens: string[]
  quantity_raw: string | null
  quantity_normalized: string | null
  unit_raw: string | null
  unit_normalized: string | null
  unit_rate_raw: string | null
  unit_rate_normalized: string | null
  line_amount_raw: string | null
  line_amount_normalized: string | null
  currency_code: string
  tax_rate_raw: string | null
  page_number: number | null
  table_index: number | null
  row_index: number | null
  source_locator: string | null
  confidence: string | null
  provenance: HistoricalProvenance
  needs_review: boolean
  missing_value_flags: string[]
  is_edited: boolean
}

export interface HistoricalDocumentDetailResponse {
  document: HistoricalDocumentSummary
  latest_job: HistoricalProcessingJob | null
  extraction: HistoricalExtractionMetadata | null
  items: HistoricalExtractedItem[]
  chunk_count: number
}

export interface HistoricalSaveReviewPayload {
  expected_version: number
  metadata: {
    quotation_reference_raw?: string | null
    quotation_date_normalized?: string | null
    currency_normalized?: string | null
    project_description?: string | null
    quoted_total_normalized?: string | null
    tax_rate_normalized?: string | null
    payment_terms?: string | null
    extraction_warnings?: string[] | null
  }
  items: Array<{
    id?: string | null
    item_category: HistoricalItemCategory
    description: string
    brand?: string | null
    model_number?: string | null
    technical_specs?: string | null
    quantity_normalized?: string | null
    unit_normalized?: string | null
    unit_rate_normalized?: string | null
    line_amount_normalized?: string | null
    currency_code: string
    source_locator?: string | null
    provenance: HistoricalProvenance
    needs_review: boolean
    is_edited: boolean
    missing_value_flags: string[]
  }>
  review_notes?: string | null
}

export interface HistoricalSearchResultItem {
  chunk_id: string
  document_id: string
  document_title: string
  document_date: string | null
  currency_code: string
  source_reference: string | null
  item_id: string | null
  chunk_type: string
  source_locator: string
  page_number: number | null
  section_title: string | null
  normalized_content: string
  exact_codes: string[]
  review_status: HistoricalReviewStatus
  is_trusted_approved: boolean
  unreviewed_warning: string | null
  metadata: Record<string, unknown>
  matched_signals: string[]
  vector_similarity: number | null
  rrf_score: number
}

export interface HistoricalSearchResponse {
  query: string
  exact_terms: string[]
  semantic_search_used: boolean
  semantic_notice: string | null
  embedding_config_version: string
  total: number
  results: HistoricalSearchResultItem[]
}
