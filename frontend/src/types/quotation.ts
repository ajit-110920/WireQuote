export type QuotationStatus =
  | 'draft'
  | 'sent'
  | 'accepted'
  | 'rejected'
  | 'expired'
  | 'superseded'

export type QuotationStatusFilter = 'active' | 'archived' | 'all'
export type QuotationItemType = 'material' | 'service' | 'custom'
export type DiscountType = 'none' | 'percentage' | 'fixed'
export type RequestedAdvanceType = 'none' | 'percentage' | 'fixed'
export type PaymentCategory = 'advance' | 'milestone' | 'balance' | 'final' | 'other'
export type PaymentMethod =
  | 'bank_transfer'
  | 'upi'
  | 'cash'
  | 'cheque'
  | 'card'
  | 'other'
export type PaymentEntryType = 'payment' | 'reversal'
export type TaxTreatment = 'taxable' | 'zero_rated' | 'exempt'
export type GstPricingMode = 'exclusive' | 'inclusive'
export type TaxMode = 'auto' | 'cgst_sgst' | 'igst'
export type ResolvedTaxSupply = 'cgst_sgst' | 'igst' | 'unassigned'
export type FinancialYearFormat = 'YY-YY' | 'YYYY-YY'
export type QuotationSortField =
  | 'quotation_date'
  | 'quotation_number'
  | 'title'
  | 'grand_total'
  | 'outstanding_balance'
  | 'updated_at'
export type SortDirection = 'asc' | 'desc'

export interface QuotationSectionInput {
  client_key?: string | null
  id?: string | null
  title: string
  description?: string | null
  sort_order: number
}

export interface QuotationItemInput {
  id?: string | null
  section_id?: string | null
  section_key?: string | null
  item_type: QuotationItemType
  material_id?: string | null
  service_id?: string | null
  item_code?: string | null
  name: string
  description?: string | null
  hsn_sac_code?: string | null
  unit_name: string
  unit_symbol?: string | null
  quantity: string
  unit_price: string
  discount_type: DiscountType
  discount_value: string
  tax_treatment: TaxTreatment
  gst_rate: string
  sort_order: number
}

export interface QuotationPreviewPayload {
  company_state?: string | null
  place_of_supply_state?: string | null
  gst_pricing_mode: GstPricingMode
  tax_mode: TaxMode
  discount_type: DiscountType
  discount_value: string
  requested_advance_type?: RequestedAdvanceType
  requested_advance_value?: string
  items: QuotationItemInput[]
}

export interface QuotationDraftSavePayload {
  customer_id: string
  client_request_id?: string | null
  expected_version?: number | null
  refresh_customer_snapshot?: boolean
  title: string
  project_name?: string | null
  reference_number?: string | null
  quotation_date: string
  validity_date?: string | null
  company_state?: string | null
  place_of_supply_state?: string | null
  gst_pricing_mode: GstPricingMode
  tax_mode: TaxMode
  discount_type: DiscountType
  discount_value: string
  requested_advance_type?: RequestedAdvanceType
  requested_advance_value?: string
  payment_terms?: string | null
  terms_and_conditions?: string | null
  customer_notes?: string | null
  internal_notes?: string | null
  sections: QuotationSectionInput[]
  items: QuotationItemInput[]
}

export interface QuotationCalculatedLine {
  line_gross: string
  line_item_discount: string
  line_net_amount: string
  line_quote_discount: string
  line_taxable_amount: string
  line_tax_amount: string
  line_total: string
}

export interface QuotationPreviewResponse {
  gst_pricing_mode: GstPricingMode
  tax_mode: TaxMode
  resolved_tax_supply: ResolvedTaxSupply
  discount_type: DiscountType
  discount_value: string
  requested_advance_type: RequestedAdvanceType
  requested_advance_value: string
  requested_advance_amount: string
  gross_subtotal: string
  item_discount_total: string
  net_before_quote_discount: string
  quote_discount_amount: string
  taxable_amount: string
  tax_amount: string
  cgst_amount: string
  sgst_amount: string
  igst_amount: string
  grand_total: string
  items: QuotationCalculatedLine[]
}

export interface QuotationSectionResponse {
  id: string
  company_id: string
  quotation_id: string
  title: string
  description: string | null
  sort_order: number
}

export interface QuotationItemResponse {
  id: string
  company_id: string
  quotation_id: string
  section_id: string | null
  item_type: QuotationItemType
  material_id: string | null
  service_id: string | null
  item_code: string | null
  name: string
  description: string | null
  hsn_sac_code: string | null
  unit_name: string
  unit_symbol: string | null
  quantity: string
  unit_price: string
  discount_type: DiscountType
  discount_value: string
  tax_treatment: TaxTreatment
  gst_rate: string
  line_gross: string
  line_item_discount: string
  line_net_amount: string
  line_quote_discount: string
  line_taxable_amount: string
  line_tax_amount: string
  line_total: string
  sort_order: number
}

export interface QuotationSummaryResponse {
  id: string
  company_id: string
  customer_id: string
  quotation_number: string
  financial_year: string | null
  sequence_number: number
  status: QuotationStatus
  version: number
  revision_number: number
  template_id?: string | null
  source_type: string
  title: string
  project_name: string | null
  reference_number: string | null
  quotation_date: string
  validity_date: string | null
  currency_code: string
  customer_type_snapshot: string
  customer_name_snapshot: string
  customer_business_name_snapshot: string | null
  customer_contact_person_snapshot: string | null
  customer_email_snapshot: string | null
  customer_phone_snapshot: string | null
  customer_billing_address_snapshot: string | null
  customer_site_address_snapshot: string | null
  customer_city_snapshot: string | null
  customer_state_snapshot: string | null
  customer_postal_code_snapshot: string | null
  customer_country_snapshot: string | null
  customer_tax_id_snapshot: string | null
  company_state: string | null
  place_of_supply_state: string | null
  gst_pricing_mode: GstPricingMode
  tax_mode: TaxMode
  resolved_tax_supply: ResolvedTaxSupply
  discount_type: DiscountType
  discount_value: string
  gross_subtotal: string
  item_discount_total: string
  net_before_quote_discount: string
  quote_discount_amount: string
  taxable_amount: string
  tax_amount: string
  cgst_amount: string
  sgst_amount: string
  igst_amount: string
  grand_total: string
  requested_advance_type: RequestedAdvanceType
  requested_advance_value: string
  requested_advance_amount: string
  total_received: string
  outstanding_balance: string
  is_finalized: boolean
  finalized_at?: string | null
  finalized_by?: string | null
  root_quotation_id?: string | null
  parent_quotation_id?: string | null
  superseded_by_quotation_id?: string | null
  is_latest_revision: boolean
  sent_at?: string | null
  accepted_at?: string | null
  rejected_at?: string | null
  expired_at?: string | null
  superseded_at?: string | null
  lifecycle_reason?: string | null
  payment_terms: string | null
  terms_and_conditions: string | null
  customer_notes: string | null
  is_active: boolean
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface QuotationDetailResponse extends QuotationSummaryResponse {
  internal_notes?: string | null
  sections: QuotationSectionResponse[]
  items: QuotationItemResponse[]
}

export interface QuotationListResponse {
  items: QuotationSummaryResponse[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface QuotationListParams {
  page?: number
  page_size?: number
  search?: string
  status?: QuotationStatusFilter
  quote_status?: QuotationStatus | ''
  customer_id?: string
  date_from?: string
  date_to?: string
  revision_scope?: 'all' | 'latest_only'
  sort_by?: QuotationSortField
  sort_dir?: SortDirection
}

export interface QuotationFinalizePayload {
  expected_version: number
  template_id?: string | null
}

export interface QuotationTransitionPayload {
  target_status: 'accepted' | 'rejected' | 'expired'
  expected_version: number
  reason?: string | null
}

export interface QuotationRevisionCreatePayload {
  expected_version: number
}

export interface QuotationDuplicatePayload {
  customer_id?: string | null
  title?: string | null
  project_name?: string | null
  reference_number?: string | null
  refresh_catalogue_rates?: boolean
}

export interface RecordPaymentPayload {
  amount: string
  payment_date?: string | null
  payment_category: PaymentCategory
  payment_method: PaymentMethod
  reference_number?: string | null
  notes?: string | null
  idempotency_key: string
}

export interface ReversePaymentPayload {
  idempotency_key: string
  reason?: string | null
}

export interface QuotationPaymentEntryResponse {
  id: string
  company_id: string
  quotation_id: string
  entry_type: PaymentEntryType
  reversed_payment_id?: string | null
  amount: string
  payment_date: string
  payment_category: PaymentCategory
  payment_method: PaymentMethod
  reference_number?: string | null
  recorded_by: string
  created_at: string
  notes?: string | null
}

export interface QuotationPaymentsListResponse {
  quotation_id: string
  grand_total: string
  requested_advance_amount: string
  total_received: string
  outstanding_balance: string
  items: QuotationPaymentEntryResponse[]
}

export interface QuotationPaymentMutationResponse {
  quotation_id: string
  payment_id?: string | null
  reversal_id?: string | null
  reversed_payment_id?: string | null
  total_received: string
  outstanding_balance: string
  idempotent_replay: boolean
}

export interface QuotationActivityEventResponse {
  id: string
  company_id: string
  quotation_id: string
  event_type: string
  actor_user_id: string
  metadata: Record<string, unknown>
  created_at: string
}

export interface QuotationActivityListResponse {
  items: QuotationActivityEventResponse[]
  total: number
}

export interface QuotationRevisionSummaryResponse {
  id: string
  quotation_number: string
  revision_number: number
  status: QuotationStatus
  is_latest_revision: boolean
  is_finalized: boolean
  is_active: boolean
  grand_total: string
  total_received: string
  outstanding_balance: string
  currency_code: string
  quotation_date: string
  created_at: string
  finalized_at?: string | null
}

export interface QuotationRevisionsListResponse {
  root_quotation_id: string
  items: QuotationRevisionSummaryResponse[]
}

export interface DashboardCountsResponse {
  total_quotations: number
  draft_count: number
  sent_count: number
  accepted_count: number
  rejected_count: number
  expired_count: number
  overdue_sent_count: number
  superseded_count: number
  archived_count: number
  acceptance_rate_pct?: string | null
}

export interface DashboardCurrencyMetricResponse {
  currency_code: string
  quoted_count: number
  quoted_value: string
  draft_value: string
  accepted_count: number
  accepted_value: string
  total_received: string
  outstanding_balance: string
}

export interface DashboardMonthlyTrendResponse {
  month: string
  currency_code: string
  quotation_count: number
  accepted_count: number
  quoted_value: string
  accepted_value: string
}

export interface DashboardRecentQuotationResponse {
  id: string
  quotation_number: string
  revision_number: number
  title: string
  customer_name: string
  status: QuotationStatus
  quotation_date: string
  validity_date?: string | null
  currency_code: string
  grand_total: string
  total_received: string
  outstanding_balance: string
}

export interface DashboardRecentActivityResponse {
  id: string
  quotation_id: string
  quotation_number: string
  event_type: string
  actor_user_id: string
  created_at: string
  metadata: Record<string, unknown>
}

export interface QuotationDashboardMetricsResponse {
  business_date: string
  counts: DashboardCountsResponse
  currency_metrics: DashboardCurrencyMetricResponse[]
  monthly_trends: DashboardMonthlyTrendResponse[]
  recent_quotations: DashboardRecentQuotationResponse[]
  recent_activity: DashboardRecentActivityResponse[]
}

export interface QuotationNumberConfigResponse {
  company_id: string
  prefix: string
  separator: string
  use_financial_year: boolean
  financial_year_format: FinancialYearFormat
  sequence_padding: number
  starting_number: number
  next_sequence_number: number
  next_number_preview: string
}

export interface QuotationNumberConfigUpdatePayload {
  prefix: string
  separator: string
  use_financial_year: boolean
  financial_year_format: FinancialYearFormat
  sequence_padding: number
  starting_number: number
}
