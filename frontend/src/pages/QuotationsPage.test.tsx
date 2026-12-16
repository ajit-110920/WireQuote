import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type { QuotationDetailResponse, QuotationSummaryResponse } from '@/types/quotation'

const USER_ID = '11111111-1111-1111-1111-111111111111'
const COMPANY_A_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const COMPANY_B_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
const CUST_A_ID = 'cccccccc-0000-0000-0000-000000000001'
const MAT_A_ID = 'dddddddd-0000-0000-0000-000000000001'
const SRV_A_ID = 'eeeeeeee-0000-0000-0000-000000000001'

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

function makeCompany(
  id: string,
  name: string,
  role: string,
  defaultTaxRate = 12,
): CompanyResponse {
  return {
    id,
    name,
    slug: null,
    email: 'office@example.com',
    phone: '+91 98000 00000',
    address: '100 Grid Lane',
    website: null,
    tax_id: '27AAACA1111A1Z5',
    currency_code: 'INR',
    default_tax_rate: defaultTaxRate,
    quote_prefix: 'WQ-',
    timezone: 'Asia/Kolkata',
    terms_and_conditions: '50% advance with PO.',
    logo_path: null,
    created_by: USER_ID,
    created_at: '2026-12-14T00:00:00Z',
    updated_at: '2026-12-14T00:00:00Z',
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
      from: vi.fn().mockReturnValue({
        createSignedUrl: vi.fn().mockResolvedValue({ data: null, error: null }),
      }),
    },
  } as unknown as SupabaseClient
}

function makeJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Milestone 3.4 QuotationsPage & Builder workflows', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('creates draft quotation with customer, section, material, service, 12% custom item, 409 recovery, and unsaved prompt', async () => {
    const compA = makeCompany(COMPANY_A_ID, 'Apex Electricals', 'owner', 12)
    const compB = makeCompany(COMPANY_B_ID, 'Bolt View Co', 'viewer', 18)

    const authMe: AuthMeResponse = {
      user_id: USER_ID,
      email: 'riley@example.com',
      role: 'authenticated',
      profile: {
        id: USER_ID,
        email: 'riley@example.com',
        full_name: 'Riley Volt',
        created_at: null,
        updated_at: null,
      },
      memberships: [
        { id: 'm1', company_id: COMPANY_A_ID, role: 'owner', is_active: true, company: compA },
        { id: 'm2', company_id: COMPANY_B_ID, role: 'viewer', is_active: true, company: compB },
      ],
    }

    const storedQuotes: QuotationDetailResponse[] = []
    let failNextPutWith409 = true

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), 'http://localhost')
        const method = (init?.method ?? 'GET').toUpperCase()
        const headers = new Headers(init?.headers)
        const companyHeader = headers.get('X-Company-ID') ?? COMPANY_A_ID

        if (url.pathname === '/api/v1/auth/me') return makeJsonResponse(authMe)
        if (url.pathname === '/api/v1/companies/current') {
          return makeJsonResponse(companyHeader === COMPANY_B_ID ? compB : compA)
        }
        if (url.pathname === '/api/v1/customers') {
          return makeJsonResponse({
            items:
              companyHeader === COMPANY_A_ID
                ? [
                    {
                      id: CUST_A_ID,
                      company_id: COMPANY_A_ID,
                      customer_type: 'business',
                      name: 'Metro Builders',
                      business_name: 'Metro Infra',
                      billing_address: 'Plot 7, Pune',
                      site_address: 'Site 4',
                      city: 'Pune',
                      state: 'Maharashtra',
                      country: 'India',
                      tax_id: '27AAACB',
                      is_active: true,
                    },
                  ]
                : [],
            total: 1,
            page: 1,
            page_size: 100,
            total_pages: 1,
          })
        }
        if (url.pathname === '/api/v1/materials') {
          return makeJsonResponse({
            items: [
              {
                id: MAT_A_ID,
                company_id: COMPANY_A_ID,
                name: 'Polycab 4C Cable',
                material_code: 'MAT-01',
                unit_name: 'Meter',
                unit_symbol: 'm',
                selling_price: '250.00',
                gst_rate: '18.00',
                is_active: true,
              },
            ],
            total: 1,
            page: 1,
            page_size: 12,
            total_pages: 1,
          })
        }
        if (url.pathname === '/api/v1/services') {
          return makeJsonResponse({
            items: [
              {
                id: SRV_A_ID,
                company_id: COMPANY_A_ID,
                name: 'Panel Wiring Service',
                service_code: 'SRV-01',
                unit_name: 'Job',
                unit_symbol: 'job',
                selling_price: '1000.00',
                gst_rate: '18.00',
                is_active: true,
              },
            ],
            total: 1,
            page: 1,
            page_size: 12,
            total_pages: 1,
          })
        }
        if (url.pathname === '/api/v1/quotation-templates') {
          return makeJsonResponse({ items: [], total: 0 })
        }
        if (url.pathname === '/api/v1/quotations/numbering') {
          return makeJsonResponse({
            company_id: companyHeader,
            prefix: 'WQ-',
            separator: '-',
            use_financial_year: true,
            financial_year_format: 'YY-YY',
            sequence_padding: 4,
            starting_number: 1,
            next_sequence_number: storedQuotes.length + 1,
            next_number_preview: `WQ-26-27-000${storedQuotes.length + 1}`,
          })
        }
        if (url.pathname === '/api/v1/quotations/calculate') {
          const body = JSON.parse(String(init?.body ?? '{}')) as {
            items?: Array<{ quantity: string; unit_price: string; gst_rate: string }>
          }
          const lines = (body.items ?? []).map((it) => {
            const net = Number(it.quantity) * Number(it.unit_price)
            const tax = net * (Number(it.gst_rate) / 100)
            return {
              line_gross: net.toFixed(2),
              line_item_discount: '0.00',
              line_net_amount: net.toFixed(2),
              line_quote_discount: '0.00',
              line_taxable_amount: net.toFixed(2),
              line_tax_amount: tax.toFixed(2),
              line_total: (net + tax).toFixed(2),
            }
          })
          const taxable = lines.reduce((a, l) => a + Number(l.line_taxable_amount), 0)
          const tax = lines.reduce((a, l) => a + Number(l.line_tax_amount), 0)
          return makeJsonResponse({
            gst_pricing_mode: 'exclusive',
            tax_mode: 'auto',
            resolved_tax_supply: 'cgst_sgst',
            discount_type: 'none',
            discount_value: '0.00',
            gross_subtotal: taxable.toFixed(2),
            item_discount_total: '0.00',
            net_before_quote_discount: taxable.toFixed(2),
            quote_discount_amount: '0.00',
            taxable_amount: taxable.toFixed(2),
            tax_amount: tax.toFixed(2),
            cgst_amount: (tax / 2).toFixed(2),
            sgst_amount: (tax / 2).toFixed(2),
            igst_amount: '0.00',
            grand_total: (taxable + tax).toFixed(2),
            items: lines,
          })
        }
        if (url.pathname === '/api/v1/quotations' && method === 'GET') {
          const filtered = storedQuotes.filter((q) => q.company_id === companyHeader)
          if (companyHeader === COMPANY_B_ID) {
            return makeJsonResponse({
              items: [
                {
                  id: 'ffffffff-0000-0000-0000-000000000099',
                  company_id: COMPANY_B_ID,
                  customer_id: CUST_A_ID,
                  quotation_number: 'BV-26-27-0001',
                  financial_year: '26-27',
                  sequence_number: 1,
                  status: 'draft',
                  version: 1,
                  revision_number: 1,
                  source_type: 'manual',
                  title: 'Company B Read-Only Quote',
                  project_name: null,
                  reference_number: null,
                  quotation_date: '2026-12-14',
                  validity_date: null,
                  currency_code: 'INR',
                  customer_type_snapshot: 'individual',
                  customer_name_snapshot: 'Bolt Client',
                  customer_business_name_snapshot: null,
                  customer_contact_person_snapshot: null,
                  customer_email_snapshot: null,
                  customer_phone_snapshot: null,
                  customer_billing_address_snapshot: null,
                  customer_site_address_snapshot: null,
                  customer_city_snapshot: null,
                  customer_state_snapshot: null,
                  customer_postal_code_snapshot: null,
                  customer_country_snapshot: null,
                  customer_tax_id_snapshot: null,
                  company_state: null,
                  place_of_supply_state: null,
                  gst_pricing_mode: 'exclusive',
                  tax_mode: 'auto',
                  resolved_tax_supply: 'unassigned',
                  discount_type: 'none',
                  discount_value: '0.00',
                  gross_subtotal: '100.00',
                  item_discount_total: '0.00',
                  net_before_quote_discount: '100.00',
                  quote_discount_amount: '0.00',
                  taxable_amount: '100.00',
                  tax_amount: '18.00',
                  cgst_amount: '0.00',
                  sgst_amount: '0.00',
                  igst_amount: '0.00',
                  grand_total: '118.00',
                  requested_advance_type: 'none',
                  requested_advance_value: '0.00',
                  requested_advance_amount: '0.00',
                  total_received: '0.00',
                  outstanding_balance: '118.00',
                  is_finalized: false,
                  is_latest_revision: true,
                  payment_terms: null,
                  terms_and_conditions: null,
                  customer_notes: null,
                  is_active: true,
                  created_by: USER_ID,
                  updated_by: USER_ID,
                  created_at: '2026-12-14T00:00:00Z',
                  updated_at: '2026-12-14T00:00:00Z',
                } satisfies QuotationSummaryResponse,
              ],
              total: 1,
              page: 1,
              page_size: 10,
              total_pages: 1,
            })
          }
          return makeJsonResponse({
            items: filtered,
            total: filtered.length,
            page: 1,
            page_size: 10,
            total_pages: 1,
          })
        }
        if (url.pathname === '/api/v1/quotations' && method === 'POST') {
          const body = JSON.parse(String(init?.body ?? '{}'))
          const qid = 'ffffffff-0000-0000-0000-000000000001'
          const detail: QuotationDetailResponse = {
            id: qid,
            company_id: companyHeader,
            customer_id: body.customer_id,
            quotation_number: 'WQ-26-27-0001',
            financial_year: '26-27',
            sequence_number: 1,
            status: 'draft',
            version: 1,
            revision_number: 1,
            source_type: 'manual',
            title: body.title,
            project_name: body.project_name ?? null,
            reference_number: body.reference_number ?? null,
            quotation_date: body.quotation_date,
            validity_date: body.validity_date ?? null,
            currency_code: 'INR',
            customer_type_snapshot: 'business',
            customer_name_snapshot: 'Metro Builders',
            customer_business_name_snapshot: 'Metro Infra',
            customer_contact_person_snapshot: null,
            customer_email_snapshot: null,
            customer_phone_snapshot: null,
            customer_billing_address_snapshot: 'Plot 7, Pune',
            customer_site_address_snapshot: 'Site 4',
            customer_city_snapshot: 'Pune',
            customer_state_snapshot: 'Maharashtra',
            customer_postal_code_snapshot: null,
            customer_country_snapshot: 'India',
            customer_tax_id_snapshot: '27AAACB',
            company_state: body.company_state ?? null,
            place_of_supply_state: body.place_of_supply_state ?? null,
            gst_pricing_mode: body.gst_pricing_mode,
            tax_mode: body.tax_mode,
            resolved_tax_supply: 'cgst_sgst',
            discount_type: body.discount_type,
            discount_value: body.discount_value,
            gross_subtotal: '1250.00',
            item_discount_total: '0.00',
            net_before_quote_discount: '1250.00',
            quote_discount_amount: '0.00',
            taxable_amount: '1250.00',
            tax_amount: '225.00',
            cgst_amount: '112.50',
            sgst_amount: '112.50',
            igst_amount: '0.00',
            grand_total: '1475.00',
            requested_advance_type: 'none',
            requested_advance_value: '0.00',
            requested_advance_amount: '0.00',
            total_received: '0.00',
            outstanding_balance: '1475.00',
            is_finalized: false,
            is_latest_revision: true,
            payment_terms: body.payment_terms ?? null,
            terms_and_conditions: body.terms_and_conditions ?? null,
            customer_notes: body.customer_notes ?? null,
            internal_notes: body.internal_notes ?? null,
            is_active: true,
            created_by: USER_ID,
            updated_by: USER_ID,
            created_at: '2026-12-14T00:00:00Z',
            updated_at: '2026-12-14T00:00:00Z',
            sections: [],
            items: (body.items ?? []).map((it: Record<string, unknown>, idx: number) => ({
              ...it,
              id: `00000000-0000-0000-0000-${String(idx + 1).padStart(12, '0')}`,
              company_id: companyHeader,
              quotation_id: qid,
              section_id: null,
              line_gross: '0.00',
              line_item_discount: '0.00',
              line_net_amount: '0.00',
              line_quote_discount: '0.00',
              line_taxable_amount: '0.00',
              line_tax_amount: '0.00',
              line_total: '0.00',
            })),
          }
          storedQuotes.push(detail)
          return makeJsonResponse(detail, 201)
        }
        if (url.pathname.endsWith('/revisions') && method === 'GET') {
          return makeJsonResponse({
            root_quotation_id: 'ffffffff-0000-0000-0000-000000000001',
            items: [],
          })
        }
        if (url.pathname.endsWith('/payments') && method === 'GET') {
          return makeJsonResponse({
            quotation_id: 'ffffffff-0000-0000-0000-000000000001',
            grand_total: '1475.00',
            requested_advance_amount: '0.00',
            total_received: '0.00',
            outstanding_balance: '1475.00',
            items: [],
          })
        }
        if (url.pathname.endsWith('/activity') && method === 'GET') {
          return makeJsonResponse({ items: [], total: 0 })
        }
        if (url.pathname === '/api/v1/quotations/dashboard-metrics' && method === 'GET') {
          return makeJsonResponse({
            business_date: '2026-12-15',
            counts: {
              total_quotations: storedQuotes.length,
              draft_count: storedQuotes.length,
              sent_count: 0,
              accepted_count: 0,
              rejected_count: 0,
              expired_count: 0,
              overdue_sent_count: 0,
              superseded_count: 0,
              archived_count: 0,
              acceptance_rate_pct: null,
            },
            currency_metrics: [],
            monthly_trends: [],
            recent_quotations: [],
            recent_activity: [],
          })
        }
        if (url.pathname.startsWith('/api/v1/quotations/') && method === 'GET') {
          const found = storedQuotes.find((q) => q.company_id === companyHeader)
          return found
            ? makeJsonResponse(found)
            : makeJsonResponse({ detail: 'Quotation not found.' }, 404)
        }
        if (url.pathname.startsWith('/api/v1/quotations/') && method === 'PUT') {
          if (failNextPutWith409) {
            failNextPutWith409 = false
            return makeJsonResponse(
              { detail: 'This quotation was modified by another session. Reload before saving.' },
              409,
            )
          }
          storedQuotes[0].version = 2
          storedQuotes[0].title = 'Reloaded & Saved v2'
          return makeJsonResponse(storedQuotes[0])
        }
        return makeJsonResponse({ detail: 'Unhandled route' }, 404)
      }),
    )

    render(
      <MemoryRouter initialEntries={['/quotations']}>
        <AuthProvider supabaseClient={makeMockSupabase()}>
          <TenantProvider supabaseClient={makeMockSupabase()}>
            <AppRoutes />
          </TenantProvider>
        </AuthProvider>
      </MemoryRouter>,
    )

    await waitFor(
      () => {
        expect(screen.getByText(/Quotations — Apex Electricals/i)).toBeInTheDocument()
      },
      { timeout: 5000 },
    )

    // Navigate to New Quotation Builder
    fireEvent.click(screen.getByRole('button', { name: 'New Quotation' }))
    await waitFor(
      () => {
        expect(screen.getByRole('heading', { name: 'Quotation Builder' })).toBeInTheDocument()
      },
      { timeout: 5000 },
    )
    expect(await screen.findByText(/Metro Builders/i)).toBeInTheDocument()

    // Select customer, add section, add material, add service, add custom item (receives 12% company default)
    fireEvent.change(screen.getByLabelText('Select customer'), {
      target: { value: CUST_A_ID },
    })
    fireEvent.change(screen.getByLabelText(/Quotation title/i), {
      target: { value: 'LT Feeder Cabling' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add Section' }))
    fireEvent.click(await screen.findByRole('button', { name: '+ Material' }))
    fireEvent.click(await screen.findByRole('button', { name: '+ Service' }))
    fireEvent.click(screen.getByRole('button', { name: 'Add Custom Item' }))

    // Custom line item #3 defaults to company default_tax_rate = 12.00%
    expect(screen.getByLabelText('Line 3 GST rate')).toHaveValue(12)
    fireEvent.change(screen.getByLabelText('Line 3 name'), {
      target: { value: 'Brass Cable Glands' },
    })
    fireEvent.change(screen.getByLabelText('Line 3 unit price'), {
      target: { value: '100.00' },
    })

    // Server calculation preview updates grand total
    await waitFor(() => {
      expect(screen.getByTestId('quote-grand-total')).toHaveTextContent('1,587.00')
    })

    // Unsaved-change guard triggers when clicking Back before saving
    fireEvent.click(screen.getByRole('button', { name: 'Back to Quotations' }))
    expect(screen.getByText(/Discard unsaved quotation changes/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Keep Editing' }))

    // Create & save draft
    fireEvent.click(screen.getAllByRole('button', { name: 'Create & Save Draft' })[0])
    const saveDraftButtons = await screen.findAllByRole(
      'button',
      { name: 'Save Draft' },
      { timeout: 5000 },
    )
    expect(screen.getByText(/Saved draft quotation WQ-26-27-0001 \(v1\)/i)).toBeInTheDocument()

    // Trigger edit -> simulate 409 concurrency conflict -> verify warning banner
    fireEvent.change(screen.getByLabelText(/Quotation title/i), {
      target: { value: 'Updated Title Conflict' },
    })
    fireEvent.click(saveDraftButtons[0])
    await waitFor(() => {
      expect(screen.getByText(/Version conflict detected/i)).toBeInTheDocument()
    })

    // Switch company to Company B (viewer role) -> prevents stale Company A data & hides New Quotation
    fireEvent.change(screen.getByLabelText('Switch company'), {
      target: { value: COMPANY_B_ID },
    })
    await waitFor(() => {
      expect(screen.getByText(/Company B Read-Only Quote/i)).toBeInTheDocument()
    })
    expect(screen.queryByRole('button', { name: 'New Quotation' })).not.toBeInTheDocument()
  })
})
