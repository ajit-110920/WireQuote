export type DocumentLayoutKey =
  | 'classic_contractor'
  | 'modern_professional'
  | 'detailed_boq'

export type DocumentPaperSize = 'A4' | 'LETTER'

export interface QuotationDocumentTemplateResponse {
  id: string
  company_id: string
  name: string
  layout_key: DocumentLayoutKey
  description: string | null
  is_default: boolean
  is_active: boolean
  template_version: number
  document_title: string
  paper_size: DocumentPaperSize
  primary_color: string
  accent_color: string
  margin_top_mm: string | number
  margin_bottom_mm: string | number
  margin_left_mm: string | number
  margin_right_mm: string | number
  use_company_logo: boolean
  letterhead_path: string | null
  signature_path: string | null
  header_text: string | null
  footer_text: string | null
  signatory_label: string
  signatory_name: string | null
  show_customer_signature: boolean
  customer_signatory_label: string
  show_company_address: boolean
  show_company_gstin: boolean
  show_company_contact: boolean
  show_hsn_sac: boolean
  show_item_code: boolean
  show_item_description: boolean
  show_discount_column: boolean
  show_gst_column: boolean
  show_gst_breakup: boolean
  show_advance_balance: boolean
  show_amount_in_words: boolean
  show_payment_terms: boolean
  show_terms_and_conditions: boolean
  show_customer_notes: boolean
  show_signature_block: boolean
  show_page_numbers: boolean
  show_draft_watermark: boolean
  default_payment_terms: string | null
  default_terms_and_conditions: string | null
  default_customer_notes: string | null
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface QuotationTemplateListResponse {
  items: QuotationDocumentTemplateResponse[]
  total: number
}

export interface QuotationDocumentTemplateCreatePayload {
  name: string
  layout_key: DocumentLayoutKey
  description?: string | null
  document_title: string
  paper_size: DocumentPaperSize
  primary_color: string
  accent_color: string
  margin_top_mm: number | string
  margin_bottom_mm: number | string
  margin_left_mm: number | string
  margin_right_mm: number | string
  use_company_logo: boolean
  letterhead_path?: string | null
  signature_path?: string | null
  header_text?: string | null
  footer_text?: string | null
  signatory_label: string
  signatory_name?: string | null
  show_customer_signature?: boolean
  customer_signatory_label?: string
  show_company_address: boolean
  show_company_gstin: boolean
  show_company_contact: boolean
  show_hsn_sac: boolean
  show_item_code: boolean
  show_item_description: boolean
  show_discount_column: boolean
  show_gst_column: boolean
  show_gst_breakup: boolean
  show_advance_balance?: boolean
  show_amount_in_words: boolean
  show_payment_terms: boolean
  show_terms_and_conditions: boolean
  show_customer_notes: boolean
  show_signature_block: boolean
  show_page_numbers: boolean
  show_draft_watermark: boolean
  default_payment_terms?: string | null
  default_terms_and_conditions?: string | null
  default_customer_notes?: string | null
}

export type QuotationDocumentTemplateUpdatePayload =
  Partial<QuotationDocumentTemplateCreatePayload> & {
    is_active?: boolean
  }

export interface DocumentCompanyInfo {
  id: string
  name: string
  email: string | null
  phone: string | null
  address: string | null
  website: string | null
  tax_id: string | null
}

export interface DocumentCustomerInfo {
  id: string
  customer_type: string
  name: string
  business_name: string | null
  contact_person: string | null
  email: string | null
  phone: string | null
  billing_address: string | null
  site_address: string | null
  city: string | null
  state: string | null
  postal_code: string | null
  country: string | null
  tax_id: string | null
}

export interface DocumentSectionInfo {
  id: string
  title: string
  description: string | null
  sort_order: number
}

export interface DocumentLineItem {
  serial_number: number
  id: string
  section_id: string | null
  item_type: string
  item_code: string | null
  name: string
  description: string | null
  hsn_sac_code: string | null
  unit_name: string
  unit_symbol: string | null
  quantity: string
  unit_price: string
  discount_type: string
  discount_value: string
  tax_treatment: string
  gst_rate: string
  line_gross: string
  line_item_discount: string
  line_net_amount: string
  line_quote_discount: string
  line_taxable_amount: string
  line_tax_amount: string
  line_total: string
}

export interface DocumentPaymentSummaryItem {
  entry_type: string
  payment_date: string
  payment_category: string
  payment_method: string
  amount: string
  reversed_payment_id?: string | null
}

export interface QuotationSnapshotSummaryResponse {
  id: string
  quotation_id: string
  quotation_version: number
  revision_number: number
  quotation_number: string
  document_generator_version: string
  pdf_sha256: string
  pdf_size_bytes: number
  docx_sha256: string
  docx_size_bytes: number
  finalized_at: string
  finalized_by: string
}

export interface QuotationDocumentData {
  quotation_id: string
  quotation_number: string
  financial_year: string | null
  status: string
  is_active: boolean
  is_draft: boolean
  is_finalized?: boolean
  finalized_at?: string | null
  document_mode?: 'draft_live' | 'finalized_snapshot' | 'balance_statement'
  version: number
  revision_number: number
  title: string
  project_name: string | null
  reference_number: string | null
  quotation_date: string
  validity_date: string | null
  currency_code: string
  company_state: string | null
  place_of_supply_state: string | null
  gst_pricing_mode: string
  tax_mode: string
  resolved_tax_supply: string
  discount_type: string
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
  requested_advance_type?: string
  requested_advance_value?: string
  requested_advance_amount?: string
  total_received?: string
  outstanding_balance?: string
  payments?: DocumentPaymentSummaryItem[]
  amount_in_words: string
  payment_terms: string | null
  terms_and_conditions: string | null
  customer_notes: string | null
  non_invoice_notice: string
  company: DocumentCompanyInfo
  customer: DocumentCustomerInfo
  sections: DocumentSectionInfo[]
  items: DocumentLineItem[]
  template: QuotationDocumentTemplateResponse
}

export interface QuotationDocumentPreviewResponse {
  document: QuotationDocumentData
  has_logo: boolean
  has_letterhead: boolean
  has_signature: boolean
  logo_data_uri: string | null
  letterhead_data_uri: string | null
  signature_data_uri: string | null
}
