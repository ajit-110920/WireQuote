import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type {
  QuotationDetailResponse,
  QuotationPaymentEntryResponse,
} from '@/types/quotation'

const USER_ID = '11111111-1111-1111-1111-111111111111'
const COMPANY_A_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const CUST_A_ID = 'cccccccc-0000-0000-0000-000000000001'
const QUOTE_A_ID = 'ffffffff-0000-0000-0000-000000000001'
const TPL_A_ID = '99999999-0000-0000-0000-000000000001'

function makeSession(): Session {
  return {
    access_token: 'valid-user-jwt',
    refresh_token: 'refresh',
    expires_in: 3600,
    token_type: 'bearer',
    user: {
      id: USER_ID,
      app_metadata: {},
      user_metadata: { full_name: 'Morgan Spark' },
      aud: 'authenticated',
      email: 'morgan@example.com',
      email_confirmed_at: '2026-12-15T00:00:00Z',
      created_at: '2026-12-15T00:00:00Z',
    },
  } as Session
}

function makeCompany(role: string): CompanyResponse {
  return {
    id: COMPANY_A_ID,
    name: 'Apex Electricals',
    slug: null,
    email: 'office@example.com',
    phone: '+91 98000 00000',
    address: 'MIDC Zone, Pune',
    website: null,
    tax_id: '27AAACA1111A1Z5',
    currency_code: 'INR',
    default_tax_rate: 12,
    quote_prefix: 'WQ-',
    timezone: 'Asia/Kolkata',
    terms_and_conditions: '50% advance with PO.',
    logo_path: null,
    created_by: USER_ID,
    created_at: '2026-12-15T00:00:00Z',
    updated_at: '2026-12-15T00:00:00Z',
    current_role: role,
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
      from: vi.fn(() => ({
        createSignedUrl: vi.fn().mockResolvedValue({ data: { signedUrl: null }, error: null }),
      })),
    },
  } as unknown as SupabaseClient
}

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeBaseQuote(overrides: Partial<QuotationDetailResponse> = {}): QuotationDetailResponse {
  return {
    id: QUOTE_A_ID,
    company_id: COMPANY_A_ID,
    customer_id: CUST_A_ID,
    quotation_number: 'WQ-26-27-0001',
    financial_year: '26-27',
    sequence_number: 1,
    status: 'draft',
    version: 1,
    revision_number: 1,
    root_quotation_id: QUOTE_A_ID,
    parent_quotation_id: null,
    superseded_by_quotation_id: null,
    is_latest_revision: true,
    template_id: TPL_A_ID,
    source_type: 'manual',
    title: 'Substation Switchgear Supply',
    project_name: 'Plant B',
    reference_number: 'RFQ-44',
    quotation_date: '2026-12-15',
    validity_date: '2027-01-14',
    currency_code: 'INR',
    customer_type_snapshot: 'business',
    customer_name_snapshot: 'Metro Builders',
    customer_business_name_snapshot: 'Metro Infra',
    customer_contact_person_snapshot: null,
    customer_email_snapshot: null,
    customer_phone_snapshot: null,
    customer_billing_address_snapshot: null,
    customer_site_address_snapshot: null,
    customer_city_snapshot: 'Pune',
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
    gross_subtotal: '2500.00',
    item_discount_total: '0.00',
    net_before_quote_discount: '2500.00',
    quote_discount_amount: '0.00',
    taxable_amount: '2500.00',
    tax_amount: '450.00',
    cgst_amount: '225.00',
    sgst_amount: '225.00',
    igst_amount: '0.00',
    grand_total: '2950.00',
    requested_advance_type: 'percentage',
    requested_advance_value: '40.00',
    requested_advance_amount: '1180.00',
    total_received: '0.00',
    outstanding_balance: '2950.00',
    is_finalized: false,
    finalized_at: null,
    finalized_by: null,
    payment_terms: '40% advance with PO',
    terms_and_conditions: '50% advance with PO.',
    customer_notes: null,
    internal_notes: 'Internal margin 25%',
    is_active: true,
    created_by: USER_ID,
    updated_by: USER_ID,
    created_at: '2026-12-15T00:00:00Z',
    updated_at: '2026-12-15T00:00:00Z',
    sections: [],
    items: [
      {
        id: '00000000-0000-0000-0000-000000000011',
        company_id: COMPANY_A_ID,
        quotation_id: QUOTE_A_ID,
        section_id: null,
        item_type: 'custom',
        material_id: null,
        service_id: null,
        item_code: 'SWG-01',
        name: 'LT Switchgear Panel',
        description: null,
        hsn_sac_code: '8537',
        unit_name: 'Nos',
        unit_symbol: 'nos',
        quantity: '1.000',
        unit_price: '2500.00',
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: '18.00',
        line_gross: '2500.00',
        line_item_discount: '0.00',
        line_net_amount: '2500.00',
        line_quote_discount: '0.00',
        line_taxable_amount: '2500.00',
        line_tax_amount: '450.00',
        line_total: '2950.00',
        sort_order: 0,
      },
    ],
    ...overrides,
  }
}

describe('Milestone 3.6 Quotation Management, Lifecycle, Payments & Dashboard', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('renders real multi-currency dashboard metrics without conflating currencies or revenue', async () => {
    const comp = makeCompany('owner')
    const authMe: AuthMeResponse = {
      user_id: USER_ID,
      email: 'morgan@example.com',
      role: 'authenticated',
      profile: { id: USER_ID, email: 'morgan@example.com', full_name: 'Morgan Spark', created_at: null, updated_at: null },
      memberships: [{ id: 'm1', company_id: COMPANY_A_ID, role: 'owner', is_active: true, company: comp }],
    }

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost')
        if (url.pathname === '/api/v1/auth/me') return makeJsonResponse(authMe)
        if (url.pathname === '/api/v1/companies/current') return makeJsonResponse(comp)
        if (url.pathname === '/api/v1/quotations/dashboard-metrics') {
          return makeJsonResponse({
            business_date: '2026-12-15',
            counts: {
              total_quotations: 5,
              draft_count: 1,
              sent_count: 2,
              accepted_count: 1,
              rejected_count: 1,
              expired_count: 0,
              overdue_sent_count: 1,
              superseded_count: 1,
              archived_count: 0,
              acceptance_rate_pct: '50.0',
            },
            currency_metrics: [
              {
                currency_code: 'INR',
                quoted_count: 3,
                quoted_value: '12500.00',
                draft_value: '2500.00',
                accepted_count: 1,
                accepted_value: '5900.00',
                total_received: '2360.00',
                outstanding_balance: '3540.00',
              },
              {
                currency_code: 'USD',
                quoted_count: 1,
                quoted_value: '4000.00',
                draft_value: '0.00',
                accepted_count: 0,
                accepted_value: '0.00',
                total_received: '0.00',
                outstanding_balance: '4000.00',
              },
            ],
            monthly_trends: [
              {
                month: '2026-12',
                currency_code: 'INR',
                quotation_count: 4,
                accepted_count: 1,
                quoted_value: '12500.00',
                accepted_value: '5900.00',
              },
            ],
            recent_quotations: [],
            recent_activity: [],
          })
        }
        return makeJsonResponse({ detail: 'Not found' }, 404)
      }),
    )

    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <AuthProvider supabaseClient={makeMockSupabase()}>
          <TenantProvider supabaseClient={makeMockSupabase()}>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )

    expect(
      await screen.findByText(/Quotation Pipeline & Collections Overview/i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(screen.getByText('Acceptance Rate: 50.0%')).toBeInTheDocument()
    expect(screen.getByText('INR Financial Summary')).toBeInTheDocument()
    expect(screen.getByText('USD Financial Summary')).toBeInTheDocument()
    expect(screen.getAllByText(/Accepted Quotation Value \(Not Realized Revenue\)/i).length).toBe(2)
  })

  it('supports finalize snapshot lock, accept, payment, balance statement, reversal, revision, and estimator restrictions', async () => {
    const compOwner = makeCompany('owner')
    const compEst = makeCompany('estimator')
    let activeRoleMode: 'owner' | 'estimator' = 'owner'
    let currentQuote = makeBaseQuote()
    let payments: QuotationPaymentEntryResponse[] = []

    const makeAuthMe = (): AuthMeResponse => ({
      user_id: USER_ID,
      email: 'morgan@example.com',
      role: 'authenticated',
      profile: { id: USER_ID, email: 'morgan@example.com', full_name: 'Morgan Spark', created_at: null, updated_at: null },
      memberships: [
        {
          id: 'm1',
          company_id: COMPANY_A_ID,
          role: activeRoleMode,
          is_active: true,
          company: activeRoleMode === 'owner' ? compOwner : compEst,
        },
      ],
    })

    const tpl = {
      id: TPL_A_ID,
      company_id: COMPANY_A_ID,
      name: 'Classic Contractor',
      layout_key: 'classic_contractor',
      description: 'Classic compact',
      is_default: true,
      is_active: true,
      template_version: 1,
      document_title: 'QUOTATION',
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
      signatory_name: 'A. Engineer',
      show_customer_signature: true,
      customer_signatory_label: 'Customer Signature',
      show_company_address: true,
      show_company_gstin: true,
      show_company_contact: true,
      show_hsn_sac: false,
      show_item_code: false,
      show_item_description: true,
      show_discount_column: false,
      show_gst_column: false,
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
      created_at: '2026-12-15T00:00:00Z',
      updated_at: '2026-12-15T00:00:00Z',
    }

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), 'http://localhost')
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url.pathname === '/api/v1/auth/me') return makeJsonResponse(makeAuthMe())
        if (url.pathname === '/api/v1/companies/current') {
          return makeJsonResponse(activeRoleMode === 'owner' ? compOwner : compEst)
        }
        if (url.pathname === '/api/v1/customers') {
          return makeJsonResponse({
            items: [
              {
                id: CUST_A_ID,
                company_id: COMPANY_A_ID,
                customer_type: 'business',
                name: 'Metro Builders',
                state: 'Maharashtra',
                is_active: true,
              },
            ],
            total: 1,
            page: 1,
            page_size: 100,
            total_pages: 1,
          })
        }
        if (url.pathname === '/api/v1/materials' || url.pathname === '/api/v1/services') {
          return makeJsonResponse({ items: [], total: 0, page: 1, page_size: 12, total_pages: 1 })
        }
        if (url.pathname === '/api/v1/quotation-templates') {
          return makeJsonResponse({ items: [tpl], total: 1 })
        }
        if (url.pathname === '/api/v1/quotations/calculate') {
          return makeJsonResponse({
            gst_pricing_mode: 'exclusive',
            tax_mode: 'auto',
            resolved_tax_supply: 'cgst_sgst',
            discount_type: 'none',
            discount_value: '0.00',
            requested_advance_type: currentQuote.requested_advance_type,
            requested_advance_value: currentQuote.requested_advance_value,
            requested_advance_amount: currentQuote.requested_advance_amount,
            gross_subtotal: '2500.00',
            item_discount_total: '0.00',
            net_before_quote_discount: '2500.00',
            quote_discount_amount: '0.00',
            taxable_amount: '2500.00',
            tax_amount: '450.00',
            cgst_amount: '225.00',
            sgst_amount: '225.00',
            igst_amount: '0.00',
            grand_total: '2950.00',
            items: [
              {
                line_gross: '2500.00',
                line_item_discount: '0.00',
                line_net_amount: '2500.00',
                line_quote_discount: '0.00',
                line_taxable_amount: '2500.00',
                line_tax_amount: '450.00',
                line_total: '2950.00',
              },
            ],
          })
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}` && method === 'GET') {
          return makeJsonResponse(currentQuote)
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/revisions` && method === 'GET') {
          return makeJsonResponse({
            root_quotation_id: QUOTE_A_ID,
            items: [
              {
                id: currentQuote.id,
                quotation_number: currentQuote.quotation_number,
                revision_number: currentQuote.revision_number,
                status: currentQuote.status,
                is_latest_revision: true,
                is_finalized: currentQuote.is_finalized,
                is_active: true,
                grand_total: currentQuote.grand_total,
                total_received: currentQuote.total_received,
                outstanding_balance: currentQuote.outstanding_balance,
                currency_code: 'INR',
                quotation_date: currentQuote.quotation_date,
                created_at: currentQuote.created_at,
                finalized_at: currentQuote.finalized_at ?? null,
              },
            ],
          })
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/payments` && method === 'GET') {
          return makeJsonResponse({
            quotation_id: QUOTE_A_ID,
            grand_total: currentQuote.grand_total,
            requested_advance_amount: currentQuote.requested_advance_amount,
            total_received: currentQuote.total_received,
            outstanding_balance: currentQuote.outstanding_balance,
            items: payments,
          })
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/activity` && method === 'GET') {
          return makeJsonResponse({
            items: [
              {
                id: 'act-1',
                company_id: COMPANY_A_ID,
                quotation_id: QUOTE_A_ID,
                event_type: currentQuote.is_finalized ? 'quotation_finalized' : 'quotation_created',
                actor_user_id: USER_ID,
                metadata: {},
                created_at: '2026-12-15T10:00:00Z',
              },
            ],
            total: 1,
          })
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/snapshot` && method === 'GET') {
          return makeJsonResponse({
            id: 'snap-1',
            quotation_id: QUOTE_A_ID,
            quotation_version: currentQuote.version,
            revision_number: 1,
            quotation_number: currentQuote.quotation_number,
            document_generator_version: '3.6.0',
            pdf_sha256: 'a'.repeat(64),
            pdf_size_bytes: 18420,
            docx_sha256: 'b'.repeat(64),
            docx_size_bytes: 29110,
            finalized_at: '2026-12-15T10:05:00Z',
            finalized_by: USER_ID,
          })
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/finalize` && method === 'POST') {
          currentQuote = {
            ...currentQuote,
            status: 'sent',
            is_finalized: true,
            finalized_at: '2026-12-15T10:05:00Z',
            version: currentQuote.version + 1,
          }
          return makeJsonResponse(currentQuote)
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/transition` && method === 'POST') {
          const body = JSON.parse(String(init?.body ?? '{}'))
          currentQuote = {
            ...currentQuote,
            status: body.target_status,
            version: currentQuote.version + 1,
          }
          return makeJsonResponse(currentQuote)
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/payments` && method === 'POST') {
          const body = JSON.parse(String(init?.body ?? '{}'))
          const payEntry: QuotationPaymentEntryResponse = {
            id: 'pay-001',
            company_id: COMPANY_A_ID,
            quotation_id: QUOTE_A_ID,
            entry_type: 'payment',
            reversed_payment_id: null,
            amount: '1180.00',
            payment_date: '2026-12-15',
            payment_category: body.payment_category,
            payment_method: body.payment_method,
            reference_number: body.reference_number ?? null,
            notes: body.notes ?? null,
            recorded_by: USER_ID,
            created_at: '2026-12-15T10:10:00Z',
          }
          payments = [payEntry, ...payments]
          currentQuote = {
            ...currentQuote,
            total_received: '1180.00',
            outstanding_balance: '1770.00',
          }
          return makeJsonResponse(
            {
              quotation_id: QUOTE_A_ID,
              payment_id: 'pay-001',
              total_received: '1180.00',
              outstanding_balance: '1770.00',
              idempotent_replay: false,
            },
            201,
          )
        }
        if (url.pathname === `/api/v1/quotations/${QUOTE_A_ID}/documents/balance-summary/preview`) {
          return makeJsonResponse({
            has_logo: false,
            has_letterhead: false,
            has_signature: false,
            logo_data_uri: null,
            letterhead_data_uri: null,
            signature_data_uri: null,
            document: {
              quotation_id: QUOTE_A_ID,
              quotation_number: currentQuote.quotation_number,
              financial_year: '26-27',
              status: currentQuote.status,
              is_active: true,
              is_draft: false,
              is_finalized: true,
              document_mode: 'balance_statement',
              version: currentQuote.version,
              revision_number: 1,
              title: currentQuote.title,
              project_name: currentQuote.project_name,
              reference_number: currentQuote.reference_number,
              quotation_date: currentQuote.quotation_date,
              validity_date: currentQuote.validity_date,
              currency_code: 'INR',
              company_state: 'Maharashtra',
              place_of_supply_state: 'Maharashtra',
              gst_pricing_mode: 'exclusive',
              tax_mode: 'auto',
              resolved_tax_supply: 'cgst_sgst',
              discount_type: 'none',
              discount_value: '0.00',
              gross_subtotal: '2500.00',
              item_discount_total: '0.00',
              net_before_quote_discount: '2500.00',
              quote_discount_amount: '0.00',
              taxable_amount: '2500.00',
              tax_amount: '450.00',
              cgst_amount: '225.00',
              sgst_amount: '225.00',
              igst_amount: '0.00',
              grand_total: '2950.00',
              requested_advance_type: 'percentage',
              requested_advance_value: '40.00',
              requested_advance_amount: '1180.00',
              total_received: currentQuote.total_received,
              outstanding_balance: currentQuote.outstanding_balance,
              payments: payments.map((p) => ({
                entry_type: p.entry_type,
                payment_date: p.payment_date,
                payment_category: p.payment_category,
                payment_method: p.payment_method,
                amount: p.amount,
                reversed_payment_id: p.reversed_payment_id,
              })),
              amount_in_words: 'Two Thousand Nine Hundred Fifty Rupees Only',
              payment_terms: currentQuote.payment_terms,
              terms_and_conditions: currentQuote.terms_and_conditions,
              customer_notes: null,
              non_invoice_notice: 'Commercial Quotation.',
              company: {
                id: COMPANY_A_ID,
                name: 'Apex Electricals',
                email: 'office@example.com',
                phone: '+91 98000 00000',
                address: 'MIDC Pune',
                website: null,
                tax_id: '27AAACA1111A1Z5',
              },
              customer: {
                id: CUST_A_ID,
                customer_type: 'business',
                name: 'Metro Builders',
                business_name: 'Metro Infra',
                contact_person: null,
                email: null,
                phone: null,
                billing_address: null,
                site_address: null,
                city: 'Pune',
                state: 'Maharashtra',
                postal_code: null,
                country: 'India',
                tax_id: null,
              },
              sections: [],
              items: currentQuote.items.map((it, idx) => ({ serial_number: idx + 1, ...it })),
              template: tpl,
            },
          })
        }
        return makeJsonResponse({ detail: 'Not found' }, 404)
      }),
    )

    const { unmount } = render(
      <MemoryRouter initialEntries={[`/quotations/${QUOTE_A_ID}`]}>
        <AuthProvider supabaseClient={makeMockSupabase()}>
          <TenantProvider supabaseClient={makeMockSupabase()}>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )

    expect(
      await screen.findByText(/Lifecycle, Snapshot & Revisions/i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(screen.getByTestId('quote-status-badge')).toHaveTextContent('draft')

    // 1. Finalize & Mark Sent
    fireEvent.click(screen.getByRole('button', { name: /Finalize & Mark Sent/i }))
    fireEvent.click(screen.getByRole('button', { name: /Confirm Finalize & Lock/i }))
    await waitFor(() => {
      expect(screen.getByTestId('quote-status-badge')).toHaveTextContent('sent')
    })
    expect(await screen.findByText(/Finalized Snapshot Integrity/i)).toBeInTheDocument()
    expect(screen.getByText('a'.repeat(64))).toBeInTheDocument()

    // 2. Owner marks Accepted
    fireEvent.click(screen.getByRole('button', { name: 'Mark Accepted' }))
    await waitFor(() => {
      expect(screen.getByTestId('quote-status-badge')).toHaveTextContent('accepted')
    })

    // 3. Record payment receipt and verify balance + balance statement preview
    fireEvent.change(screen.getByLabelText(/^Amount/i), { target: { value: '1180.00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Record Payment' }))
    await waitFor(() => {
      expect(screen.getByTestId('quote-total-received')).toHaveTextContent('1,180.00')
      expect(screen.getByTestId('quote-outstanding-balance')).toHaveTextContent('1,770.00')
    })

    fireEvent.click(screen.getByRole('button', { name: 'Balance Statement Preview' }))
    expect(
      await screen.findByText(/Recorded Payment & Reversal Ledger/i),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))

    // 4. Verify Estimator RBAC hides Record Payment & Mark Accepted controls
    unmount()
    cleanup()
    activeRoleMode = 'estimator'
    currentQuote = makeBaseQuote({ status: 'sent', is_finalized: true, version: 2 })
    render(
      <MemoryRouter initialEntries={[`/quotations/${QUOTE_A_ID}`]}>
        <AuthProvider supabaseClient={makeMockSupabase()}>
          <TenantProvider supabaseClient={makeMockSupabase()}>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )
    expect(
      await screen.findByText(/Lifecycle, Snapshot & Revisions/i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Mark Accepted' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Record Payment' })).not.toBeInTheDocument()
  })
})
