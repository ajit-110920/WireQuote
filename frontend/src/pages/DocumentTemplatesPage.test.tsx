import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type { QuotationDetailResponse, QuotationSummaryResponse } from '@/types/quotation'
import type {
  QuotationDocumentPreviewResponse,
  QuotationDocumentTemplateResponse,
} from '@/types/quotationDocument'

const USER_ID = '11111111-1111-1111-1111-111111111111'
const COMPANY_A_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const COMPANY_B_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
const QUOTE_A_ID = '77777777-0000-0000-0000-000000000001'
const TPL_A_1 = '99999999-0000-0000-0000-000000000001'
const TPL_A_2 = '99999999-0000-0000-0000-000000000002'
const TPL_B_1 = '99999999-0000-0000-0000-000000000099'

function makeSession(): Session {
  return {
    access_token: 'valid-jwt',
    refresh_token: 'refresh',
    expires_in: 3600,
    token_type: 'bearer',
    user: {
      id: USER_ID,
      app_metadata: {},
      user_metadata: { full_name: 'Riley Volt' },
      aud: 'authenticated',
      email: 'riley@example.com',
      email_confirmed_at: '2026-12-14T00:00:00Z',
      created_at: '2026-12-14T00:00:00Z',
    },
  } as Session
}

function makeCompany(id: string, name: string, role: string): CompanyResponse {
  return {
    id,
    name,
    slug: null,
    email: 'quotes@example.com',
    phone: '+91 98000 00000',
    address: 'MIDC Zone, Pune',
    website: null,
    tax_id: '27AAACA1111A1Z5',
    currency_code: 'INR',
    default_tax_rate: 12,
    quote_prefix: 'WQ-',
    timezone: 'Asia/Kolkata',
    terms_and_conditions: '50% advance.',
    logo_path: null,
    created_by: USER_ID,
    created_at: '2026-12-14T00:00:00Z',
    updated_at: '2026-12-14T00:00:00Z',
    current_role: role,
  }
}

function makeTemplate(
  id: string,
  companyId: string,
  name: string,
  layoutKey: 'classic_contractor' | 'modern_professional' | 'detailed_boq',
  isDefault: boolean,
): QuotationDocumentTemplateResponse {
  return {
    id,
    company_id: companyId,
    name,
    layout_key: layoutKey,
    description: `${name} layout`,
    is_default: isDefault,
    is_active: true,
    template_version: 1,
    document_title: layoutKey === 'modern_professional' ? 'COMMERCIAL QUOTATION' : 'QUOTATION',
    paper_size: 'A4',
    primary_color: '#1E293B',
    accent_color: '#B45309',
    margin_top_mm: '16.0',
    margin_bottom_mm: '16.0',
    margin_left_mm: '14.0',
    margin_right_mm: '14.0',
    use_company_logo: true,
    letterhead_path: null,
    signature_path: null,
    header_text: null,
    footer_text: null,
    signatory_label: 'Authorized Signatory',
    signatory_name: null,
    show_customer_signature: false,
    customer_signatory_label: 'Customer Acceptance / Signature',
    show_company_address: true,
    show_company_gstin: true,
    show_company_contact: true,
    show_hsn_sac: true,
    show_item_code: true,
    show_item_description: true,
    show_discount_column: true,
    show_gst_column: true,
    show_gst_breakup: true,
    show_advance_balance: true,
    show_amount_in_words: true,
    show_payment_terms: true,
    show_terms_and_conditions: true,
    show_customer_notes: true,
    show_signature_block: true,
    show_page_numbers: true,
    show_draft_watermark: true,
    default_payment_terms: null,
    default_terms_and_conditions: null,
    default_customer_notes: null,
    created_by: USER_ID,
    updated_by: USER_ID,
    created_at: '2026-12-14T00:00:00Z',
    updated_at: '2026-12-14T00:00:00Z',
  }
}

function makeMockSupabase() {
  return {
    auth: {
      getSession: vi.fn().mockResolvedValue({
        data: { session: makeSession() },
        error: null,
      }),
      onAuthStateChange: vi.fn(
        (_cb: (event: AuthChangeEvent, s: Session | null) => void) => ({
          data: { subscription: { unsubscribe: vi.fn() } },
        }),
      ),
      signOut: vi.fn().mockResolvedValue({ error: null }),
    },
    storage: {
      from: vi.fn().mockReturnValue({
        createSignedUrl: vi.fn().mockResolvedValue({ data: null, error: null }),
      }),
    },
  } as unknown as SupabaseClient
}

vi.mock('@/lib/supabase', () => ({
  getSupabaseClient: () => makeMockSupabase(),
  isSupabaseConfigured: () => true,
  requireSupabaseClient: () => makeMockSupabase(),
}))

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Milestone 3.5 Document Templates, Preview, PDF/Word Downloads & Unsaved Guard', () => {
  beforeEach(() => {
    window.localStorage.clear()
    vi.restoreAllMocks()
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-doc')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  })

  afterEach(() => {
    cleanup()
  })

  it('supports template configuration, default toggle, role read-only enforcement, and company switch isolation', async () => {
    const compA = makeCompany(COMPANY_A_ID, 'Alpha Switchgear', 'owner')
    const compB = makeCompany(COMPANY_B_ID, 'Beta Viewer Corp', 'viewer')

    let templatesA = [
      makeTemplate(TPL_A_1, COMPANY_A_ID, 'Classic Contractor', 'classic_contractor', true),
      makeTemplate(TPL_A_2, COMPANY_A_ID, 'Modern Professional', 'modern_professional', false),
    ]
    const templatesB = [
      makeTemplate(TPL_B_1, COMPANY_B_ID, 'Viewer BOQ Layout', 'detailed_boq', true),
    ]

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString()
      const method = (init?.method ?? 'GET').toUpperCase()
      const headers = (init?.headers ?? {}) as Record<string, string>
      const companyId = headers['X-Company-ID']

      if (url.endsWith('/api/v1/auth/me')) {
        const authMe: AuthMeResponse = {
          user_id: USER_ID,
          email: 'riley@example.com',
          role: 'authenticated',
          profile: {
            id: USER_ID,
            email: 'riley@example.com',
            full_name: 'Riley Volt',
            created_at: '2026-12-14T00:00:00Z',
            updated_at: '2026-12-14T00:00:00Z',
          },
          memberships: [
            { id: 'm1', company_id: COMPANY_A_ID, role: 'owner', is_active: true, company: compA },
            { id: 'm2', company_id: COMPANY_B_ID, role: 'viewer', is_active: true, company: compB },
          ],
        }
        return jsonResponse(authMe)
      }
      if (url.endsWith('/api/v1/companies/current')) {
        return jsonResponse(companyId === COMPANY_B_ID ? compB : compA)
      }
      if (url.includes('/api/v1/quotation-templates?') && method === 'GET') {
        return jsonResponse({
          items: companyId === COMPANY_B_ID ? templatesB : templatesA,
          total: companyId === COMPANY_B_ID ? templatesB.length : templatesA.length,
        })
      }
      if (url.includes('/api/v1/quotations?')) {
        return jsonResponse({ items: [], total: 0, page: 1, page_size: 20, total_pages: 1 })
      }
      if (url.endsWith(`/api/v1/quotation-templates/${TPL_A_2}/set-default`) && method === 'POST') {
        templatesA = templatesA.map((t) => ({
          ...t,
          is_default: t.id === TPL_A_2,
        }))
        return jsonResponse(templatesA.find((t) => t.id === TPL_A_2))
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })

    render(
      <MemoryRouter initialEntries={['/settings/document-templates']}>
        <AuthProvider>
          <TenantProvider>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Quotation Document Templates' })).toBeInTheDocument()
    })

    expect(await screen.findByRole('heading', { name: 'Classic Contractor' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Modern Professional/i }))

    const previewDialog = await screen.findByRole('dialog')
    const setDefaultBtn = within(previewDialog).getByRole('button', { name: 'Set as Default' })
    fireEvent.click(setDefaultBtn)

    await waitFor(() => {
      expect(screen.getByText(/is now the default quotation template/i)).toBeInTheDocument()
    })

    // Switch to Company B (viewer role) -> stale Company A templates cleared, mutations hidden
    fireEvent.change(screen.getByLabelText('Switch company'), {
      target: { value: COMPANY_B_ID },
    })

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Viewer BOQ Layout' })).toBeInTheDocument()
    })
    expect(screen.getByText(/Read-only template configuration/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save Template Settings' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New Custom Template' })).not.toBeInTheDocument()
  })

  it('previews quotation document, downloads PDF & Word, and blocks download while unsaved edits exist', async () => {
    const compA = makeCompany(COMPANY_A_ID, 'Alpha Switchgear', 'owner')
    const tpl1 = makeTemplate(TPL_A_1, COMPANY_A_ID, 'Classic Contractor', 'classic_contractor', true)

    const quoteSummary: QuotationSummaryResponse = {
      id: QUOTE_A_ID,
      company_id: COMPANY_A_ID,
      customer_id: 'cccccccc-0000-0000-0000-000000000001',
      quotation_number: 'WQ-26-27-0001',
      financial_year: '26-27',
      sequence_number: 1,
      status: 'draft',
      version: 1,
      revision_number: 1,
      template_id: TPL_A_1,
      source_type: 'manual',
      title: 'Substation Earthing',
      project_name: 'Plant 1',
      reference_number: null,
      quotation_date: '2026-12-14',
      validity_date: '2027-01-13',
      currency_code: 'INR',
      customer_type_snapshot: 'business',
      customer_name_snapshot: 'Metro Client',
      customer_business_name_snapshot: 'Metro Infra',
      customer_contact_person_snapshot: null,
      customer_email_snapshot: null,
      customer_phone_snapshot: null,
      customer_billing_address_snapshot: null,
      customer_site_address_snapshot: null,
      customer_city_snapshot: null,
      customer_state_snapshot: 'Maharashtra',
      customer_postal_code_snapshot: null,
      customer_country_snapshot: 'India',
      customer_tax_id_snapshot: null,
      company_state: 'Maharashtra',
      place_of_supply_state: 'Maharashtra',
      gst_pricing_mode: 'exclusive',
      tax_mode: 'auto',
      resolved_tax_supply: 'cgst_sgst',
      discount_type: 'none',
      discount_value: '0.00',
      gross_subtotal: '1000.00',
      item_discount_total: '0.00',
      net_before_quote_discount: '1000.00',
      quote_discount_amount: '0.00',
      taxable_amount: '1000.00',
      tax_amount: '180.00',
      cgst_amount: '90.00',
      sgst_amount: '90.00',
      igst_amount: '0.00',
      grand_total: '1180.00',
      requested_advance_type: 'none',
      requested_advance_value: '0.00',
      requested_advance_amount: '0.00',
      total_received: '0.00',
      outstanding_balance: '1180.00',
      is_finalized: false,
      is_latest_revision: true,
      payment_terms: '50% advance',
      terms_and_conditions: 'Valid 30 days',
      customer_notes: null,
      is_active: true,
      created_by: USER_ID,
      updated_by: USER_ID,
      created_at: '2026-12-14T00:00:00Z',
      updated_at: '2026-12-14T00:00:00Z',
    }
    const quoteDetail: QuotationDetailResponse = {
      ...quoteSummary,
      internal_notes: 'SECRET_MARGIN_12',
      sections: [],
      items: [],
    }
    const previewPayload: QuotationDocumentPreviewResponse = {
      has_logo: false,
      has_letterhead: false,
      has_signature: false,
      logo_data_uri: null,
      letterhead_data_uri: null,
      signature_data_uri: null,
      document: {
        quotation_id: QUOTE_A_ID,
        quotation_number: 'WQ-26-27-0001',
        financial_year: '26-27',
        status: 'draft',
        is_active: true,
        is_draft: true,
        version: 1,
        revision_number: 1,
        title: 'Substation Earthing',
        project_name: 'Plant 1',
        reference_number: null,
        quotation_date: '2026-12-14',
        validity_date: '2027-01-13',
        currency_code: 'INR',
        company_state: 'Maharashtra',
        place_of_supply_state: 'Maharashtra',
        gst_pricing_mode: 'exclusive',
        tax_mode: 'auto',
        resolved_tax_supply: 'cgst_sgst',
        discount_type: 'none',
        discount_value: '0.00',
        gross_subtotal: '1000.00',
        item_discount_total: '0.00',
        net_before_quote_discount: '1000.00',
        quote_discount_amount: '0.00',
        taxable_amount: '1000.00',
        tax_amount: '180.00',
        cgst_amount: '90.00',
        sgst_amount: '90.00',
        igst_amount: '0.00',
        grand_total: '1180.00',
        amount_in_words: 'Rupees One Thousand One Hundred Eighty Only',
        payment_terms: '50% advance',
        terms_and_conditions: 'Valid 30 days',
        customer_notes: null,
        non_invoice_notice: 'This document is a Commercial Quotation and not a Tax Invoice.',
        company: { id: COMPANY_A_ID, name: 'Alpha Switchgear', email: null, phone: null, address: null, website: null, tax_id: '27AAACA1111A1Z5' },
        customer: { id: quoteSummary.customer_id, customer_type: 'business', name: 'Metro Client', business_name: 'Metro Infra', contact_person: null, email: null, phone: null, billing_address: null, site_address: null, city: null, state: 'Maharashtra', postal_code: null, country: 'India', tax_id: null },
        sections: [],
        items: [],
        template: tpl1,
      },
    }

    const downloadCalls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/v1/auth/me')) {
        return jsonResponse({
          user_id: USER_ID,
          email: 'riley@example.com',
          role: 'authenticated',
          profile: { id: USER_ID, email: 'riley@example.com', full_name: 'Riley Volt', created_at: '2026-12-14T00:00:00Z', updated_at: '2026-12-14T00:00:00Z' },
          memberships: [{ id: 'm1', company_id: COMPANY_A_ID, role: 'owner', is_active: true, company: compA }],
        })
      }
      if (url.endsWith('/api/v1/companies/current')) return jsonResponse(compA)
      if (url.includes('/api/v1/quotation-templates?')) return jsonResponse({ items: [tpl1], total: 1 })
      if (url.includes('/api/v1/customers?')) return jsonResponse({ items: [{ id: quoteSummary.customer_id, company_id: COMPANY_A_ID, customer_type: 'business', name: 'Metro Client', business_name: 'Metro Infra', state: 'Maharashtra', country: 'India', is_active: true, created_by: USER_ID, created_at: '2026-12-14T00:00:00Z', updated_at: '2026-12-14T00:00:00Z' }], total: 1, page: 1, page_size: 100, total_pages: 1 })
      if (url.includes('/api/v1/materials?')) return jsonResponse({ items: [], total: 0, page: 1, page_size: 10, total_pages: 1 })
      if (url.includes('/api/v1/services?')) return jsonResponse({ items: [], total: 0, page: 1, page_size: 10, total_pages: 1 })
      if (url.includes('/api/v1/quotations/calculate')) return jsonResponse({ gst_pricing_mode: 'exclusive', tax_mode: 'auto', resolved_tax_supply: 'cgst_sgst', discount_type: 'none', discount_value: '0.00', gross_subtotal: '0.00', item_discount_total: '0.00', net_before_quote_discount: '0.00', quote_discount_amount: '0.00', taxable_amount: '0.00', tax_amount: '0.00', cgst_amount: '0.00', sgst_amount: '0.00', igst_amount: '0.00', grand_total: '0.00', items: [] })
      if (url.includes(`/api/v1/quotations/${QUOTE_A_ID}/documents/preview`)) return jsonResponse(previewPayload)
      if (url.includes(`/api/v1/quotations/${QUOTE_A_ID}/documents/pdf`)) {
        downloadCalls.push('pdf')
        return new Response(new Blob(['%PDF-1.4\n%fake'], { type: 'application/pdf' }), { status: 200 })
      }
      if (url.includes(`/api/v1/quotations/${QUOTE_A_ID}/documents/docx`)) {
        downloadCalls.push('docx')
        return new Response(new Blob(['PK\x03\x04'], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' }), { status: 200 })
      }
      if (url.endsWith(`/api/v1/quotations/${QUOTE_A_ID}`)) return jsonResponse(quoteDetail)
      return jsonResponse({ detail: 'Not found' }, 404)
    })

    render(
      <MemoryRouter initialEntries={[`/quotations/${QUOTE_A_ID}`]}>
        <AuthProvider>
          <TenantProvider>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Preview Document' })).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Download PDF' }))
    await waitFor(() => {
      expect(downloadCalls).toEqual(['pdf'])
    })
    fireEvent.click(screen.getByRole('button', { name: 'Download Word' }))
    await waitFor(() => {
      expect(downloadCalls).toEqual(['pdf', 'docx'])
    })

    // Preview modal opens cleanly
    fireEvent.click(screen.getByRole('button', { name: 'Preview Document' }))
    await waitFor(() => {
      expect(screen.getByText('Rupees One Thousand One Hundred Eighty Only')).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))

    // Editing title disables downloads until saved so stale totals cannot be downloaded silently
    fireEvent.change(screen.getByLabelText(/Quotation Title/i), {
      target: { value: 'Unsaved Edited Title' },
    })
    expect(screen.getByRole('button', { name: 'Download PDF' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Download Word' })).toBeDisabled()
  })
})
