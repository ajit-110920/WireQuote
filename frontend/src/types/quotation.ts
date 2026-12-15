export type QuotationStatus =
  | 'draft'
  | 'sent'
  | 'approved'
  | 'rejected'
  | 'expired'
  | 'archived'

export type QuotationStatusFilter = 'active' | 'archived' | 'all'
export type QuotationItemType = 'material' | 'service' | 'custom'
export type DiscountType = 'none' | 'percentage' | 'fixed'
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
  items: QuotationItemInput[]
}

export interface QuotationDraftSavePayload {
  customer_id: string
  expected_version?: number | null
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
  sort_by?: QuotationSortField
  sort_dir?: SortDirection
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
