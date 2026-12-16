import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type { CustomerResponse } from '@/types/customer'

const USER_ID = '11111111-1111-1111-1111-111111111111'
const COMPANY_A_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const COMPANY_B_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'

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
      email_confirmed_at: '2026-12-10T00:00:00Z',
      created_at: '2026-12-10T00:00:00Z',
    },
  } as Session
}

function makeCompany(
  id: string,
  name: string,
  role: string,
  overrides: Partial<CompanyResponse> = {},
): CompanyResponse {
  return {
    id,
    name,
    slug: null,
    email: 'office@example.com',
    phone: '+91 98000 00000',
    address: '100 Circuit Ave',
    website: 'https://example.com',
    tax_id: 'TAX-101',
    currency_code: 'INR',
    default_tax_rate: 18,
    quote_prefix: 'WQ-',
    timezone: 'Asia/Kolkata',
    terms_and_conditions: 'Net 14 days',
    logo_path: null,
    created_by: USER_ID,
    created_at: '2026-12-10T00:00:00Z',
    updated_at: '2026-12-10T00:00:00Z',
    current_role: role,
    ...overrides,
  }
}

function makeCustomer(
  id: string,
  companyId: string,
  name: string,
  overrides: Partial<CustomerResponse> = {},
): CustomerResponse {
  return {
    id,
    company_id: companyId,
    customer_type: 'individual',
    name,
    business_name: null,
    contact_person: null,
    email: `${name.toLowerCase().replace(/[^a-z0-9]/g, '')}@example.com`,
    phone: '+91 98111 22334',
    alternate_phone: null,
    billing_address: '12 Main St',
    site_address: '14 Site Rd',
    city: 'Pune',
    state: 'Maharashtra',
    postal_code: '411001',
    country: 'India',
    tax_id: null,
    notes: null,
    is_active: true,
    created_by: USER_ID,
    created_at: '2026-12-10T10:00:00Z',
    updated_at: '2026-12-10T10:00:00Z',
    ...overrides,
  }
}

function makeMockSupabase(session: Session | null = makeSession()) {
  const client = {
    auth: {
      getSession: vi.fn().mockResolvedValue({
        data: { session },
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
        upload: vi.fn().mockResolvedValue({ data: {}, error: null }),
        createSignedUrl: vi.fn().mockResolvedValue({ data: null, error: null }),
        remove: vi.fn().mockResolvedValue({ data: [], error: null }),
      }),
    },
  } as unknown as SupabaseClient

  return client
}

function renderCustomersPage(initialEntries = ['/customers']) {
  const client = makeMockSupabase()
  render(
    <MemoryRouter initialEntries={initialEntries}>
      <AuthProvider supabaseClient={client}>
        <TenantProvider supabaseClient={client}>
          <AppRoutes />
        </TenantProvider>
      </AuthProvider>
    </MemoryRouter>,
  )
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('Milestone 3.1 CustomersPage workflows & RBAC', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it(
    'supports create, edit, search, status filter, pagination, archive confirmation, and restore for owner',
    async () => {
    const companyA = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'owner')
    const store: CustomerResponse[] = Array.from({ length: 11 }, (_, idx) =>
      makeCustomer(
        `cust-${String(idx + 1).padStart(2, '0')}`,
        COMPANY_A_ID,
        `Client ${String(idx + 1).padStart(2, '0')}`,
        {
          customer_type: idx % 2 === 0 ? 'individual' : 'business',
          business_name: idx % 2 === 0 ? null : `Firm ${idx + 1} LLP`,
          created_at: `2026-12-10T${String(23 - idx).padStart(2, '0')}:00:00Z`,
        },
      ),
    )

    let nextSeq = 12

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input))
      const method = init?.method ?? 'GET'

      if (url.pathname === '/api/v1/auth/me') {
        const authMe: AuthMeResponse = {
          user_id: USER_ID,
          email: 'morgan@example.com',
          role: 'authenticated',
          profile: {
            id: USER_ID,
            email: 'morgan@example.com',
            full_name: 'Morgan Spark',
            created_at: null,
            updated_at: null,
          },
          memberships: [
            {
              id: 'm1',
              company_id: COMPANY_A_ID,
              role: 'owner',
              is_active: true,
              company: companyA,
            },
          ],
        }
        return jsonResponse(authMe)
      }

      if (url.pathname === '/api/v1/companies/current') {
        return jsonResponse(companyA)
      }

      if (url.pathname === '/api/v1/customers' && method === 'GET') {
        const page = Number(url.searchParams.get('page') ?? '1')
        const pageSize = Number(url.searchParams.get('page_size') ?? '10')
        const search = (url.searchParams.get('search') ?? '').toLowerCase()
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const customerType = url.searchParams.get('customer_type') ?? ''

        const filtered = store.filter((item) => {
          if (statusFilter === 'active' && !item.is_active) return false
          if (statusFilter === 'archived' && item.is_active) return false
          if (customerType && item.customer_type !== customerType) return false
          if (search) {
            const haystack = [
              item.name,
              item.business_name ?? '',
              item.email ?? '',
              item.phone ?? '',
            ]
              .join(' ')
              .toLowerCase()
            if (!haystack.includes(search)) return false
          }
          return true
        })

        const start = (page - 1) * pageSize
        const items = filtered.slice(start, start + pageSize)
        return jsonResponse({
          items,
          total: filtered.length,
          page,
          page_size: pageSize,
          total_pages: Math.ceil(filtered.length / pageSize),
        })
      }

      if (url.pathname === '/api/v1/customers' && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<
          string,
          unknown
        >
        const created = makeCustomer(
          `cust-${nextSeq++}`,
          COMPANY_A_ID,
          String(body.name),
          {
            customer_type:
              (body.customer_type as 'individual' | 'business') ?? 'individual',
            business_name: (body.business_name as string | null) ?? null,
            billing_address: (body.billing_address as string | null) ?? null,
            site_address: (body.site_address as string | null) ?? null,
            city: (body.city as string | null) ?? null,
            country: String(body.country ?? 'India'),
          },
        )
        store.unshift(created)
        return jsonResponse(created, 201)
      }

      if (url.pathname.startsWith('/api/v1/customers/') && method === 'PATCH') {
        const id = url.pathname.split('/')[4]
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<
          string,
          unknown
        >
        const idx = store.findIndex((c) => c.id === id)
        store[idx] = {
          ...store[idx],
          ...body,
          updated_at: '2026-12-11T10:00:00Z',
        }
        return jsonResponse(store[idx])
      }

      if (url.pathname.endsWith('/archive') && method === 'POST') {
        const id = url.pathname.split('/')[4]
        const idx = store.findIndex((c) => c.id === id)
        store[idx] = { ...store[idx], is_active: false }
        return jsonResponse(store[idx])
      }

      if (url.pathname.endsWith('/restore') && method === 'POST') {
        const id = url.pathname.split('/')[4]
        const idx = store.findIndex((c) => c.id === id)
        store[idx] = { ...store[idx], is_active: true }
        return jsonResponse(store[idx])
      }

      return jsonResponse({ detail: 'Not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderCustomersPage()

    // Initial list + pagination check (11 items across 2 pages)
    expect(
      await screen.findByRole('heading', { name: 'Customers' }, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(await screen.findByText('Client 01')).toBeInTheDocument()
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()

    // Navigate to Page 2
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Client 11')).toBeInTheDocument()
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument()

    // Navigate back to Page 1 and create a new business customer
    fireEvent.click(screen.getByRole('button', { name: 'Previous' }))
    expect(await screen.findByText('Client 01')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Add Customer' }))
    fireEvent.click(screen.getByRole('button', { name: 'business' }))

    // Validation requires name
    fireEvent.click(screen.getByRole('button', { name: 'Create Customer' }))
    expect(
      await screen.findByText('Customer name is required (max 160 characters).'),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Primary customer \/ display name/i), {
      target: { value: 'Solaris Mall' },
    })
    fireEvent.change(screen.getByLabelText(/Business name/i), {
      target: { value: 'Solaris Commercial Pvt Ltd' },
    })
    fireEvent.change(screen.getByLabelText(/Billing address/i), {
      target: { value: 'Sector 18, Tower B' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: 'Copy from billing address' }),
    )
    expect(screen.getByLabelText(/Site address/i)).toHaveValue(
      'Sector 18, Tower B',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Create Customer' }))
    expect(
      await screen.findByText('Customer "Solaris Mall" added.'),
    ).toBeInTheDocument()
    expect(await screen.findByText('Solaris Mall')).toBeInTheDocument()

    // Search for Solaris Mall
    fireEvent.change(screen.getByLabelText(/Search customers/i), {
      target: { value: 'Solaris' },
    })
    await waitFor(() => {
      expect(screen.getByText('Solaris Mall')).toBeInTheDocument()
      expect(screen.queryByText('Client 01')).not.toBeInTheDocument()
    })

    // Edit Solaris Mall
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.change(screen.getByLabelText(/Primary customer \/ display name/i), {
      target: { value: 'Solaris Mall Phase II' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Customer' }))
    expect(
      await screen.findByText('Customer "Solaris Mall Phase II" updated.'),
    ).toBeInTheDocument()

    // Clear search, wait for active list to reload, open detail modal, archive, and restore
    fireEvent.change(screen.getByLabelText(/Search customers/i), {
      target: { value: '' },
    })
    expect(
      await screen.findByText('Client 01', {}, { timeout: 4000 }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole(
        'button',
        { name: 'Solaris Mall Phase II' },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: 'Solaris Mall Phase II' }),
    )
    expect(
      await screen.findByRole(
        'button',
        { name: 'Archive Customer' },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Archive Customer' }))
    expect(
      await screen.findByRole(
        'button',
        { name: 'Confirm Archive' },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Archive' }))

    expect(
      await screen.findByText(
        'Customer "Solaris Mall Phase II" archived.',
        {},
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()

    // Switch filter to Archived and restore
    fireEvent.change(screen.getByLabelText(/Filter by status/i), {
      target: { value: 'archived' },
    })
    expect(
      await screen.findByRole(
        'button',
        { name: 'Solaris Mall Phase II' },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    fireEvent.click(screen.getByRole('button', { name: 'Restore Customer' }))
    expect(
      await screen.findByText(
        'Customer "Solaris Mall Phase II" restored.',
        {},
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()
  }, 15_000)

  it('enforces estimator and viewer role permissions in UI controls', async () => {
    const estimatorCompany = makeCompany(COMPANY_A_ID, 'Est Co', 'estimator')
    const viewerCompany = makeCompany(COMPANY_B_ID, 'View Co', 'viewer')

    const customerEst = makeCustomer('cust-est', COMPANY_A_ID, 'Est Client')
    const customerView = makeCustomer('cust-view', COMPANY_B_ID, 'View Client')

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input))
        const headers = (init?.headers ?? {}) as Record<string, string>
        const companyId = headers['X-Company-ID'] ?? COMPANY_A_ID

        if (url.pathname === '/api/v1/auth/me') {
          return jsonResponse({
            user_id: USER_ID,
            email: 'morgan@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [
              {
                id: 'm1',
                company_id: COMPANY_A_ID,
                user_id: USER_ID,
                role: 'estimator',
                is_active: true,
                created_at: '2026-12-10T00:00:00Z',
                company: estimatorCompany,
              },
              {
                id: 'm2',
                company_id: COMPANY_B_ID,
                user_id: USER_ID,
                role: 'viewer',
                is_active: true,
                created_at: '2026-12-10T00:00:00Z',
                company: viewerCompany,
              },
            ],
          })
        }

        if (url.pathname === '/api/v1/companies/current') {
          return jsonResponse(
            companyId === COMPANY_B_ID ? viewerCompany : estimatorCompany,
          )
        }

        if (url.pathname === '/api/v1/customers') {
          const item = companyId === COMPANY_B_ID ? customerView : customerEst
          return jsonResponse({
            items: [item],
            total: 1,
            page: 1,
            page_size: 10,
            total_pages: 1,
          })
        }

        return jsonResponse({ detail: 'Not found' }, 404)
      }),
    )

    renderCustomersPage()

    // Estimator sees Add & Edit, but NOT Archive in detail modal
    expect(await screen.findByText('Est Client')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Customer' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    expect(
      await screen.findByRole('button', { name: 'Edit Customer' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Archive Customer' }),
    ).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))

    // Switch to Viewer company -> stale Est Client disappears, View Client appears, read-only banner shown
    const switcher = screen.getByLabelText(/Switch company/i)
    fireEvent.change(switcher, { target: { value: COMPANY_B_ID } })

    expect(await screen.findByText('View Client')).toBeInTheDocument()
    expect(screen.queryByText('Est Client')).not.toBeInTheDocument()
    expect(
      screen.getByText(/You have read-only viewer access in View Co/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Add Customer' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    expect(
      screen.queryByRole('button', { name: 'Edit Customer' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Archive Customer' }),
    ).not.toBeInTheDocument()
  })

  it('displays error banner and recovers on Retry when loading customers fails', async () => {
    const companyA = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'admin')
    let shouldFail = true

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input))
        if (url.pathname === '/api/v1/auth/me') {
          return jsonResponse({
            user_id: USER_ID,
            email: 'morgan@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [
              {
                id: 'm1',
                company_id: COMPANY_A_ID,
                user_id: USER_ID,
                role: 'admin',
                is_active: true,
                created_at: '2026-12-10T00:00:00Z',
                company: companyA,
              },
            ],
          })
        }
        if (url.pathname === '/api/v1/companies/current') {
          return jsonResponse(companyA)
        }
        if (url.pathname === '/api/v1/customers') {
          if (shouldFail) {
            shouldFail = false
            return jsonResponse({ detail: 'Temporary database timeout' }, 503)
          }
          return jsonResponse({
            items: [],
            total: 0,
            page: 1,
            page_size: 10,
            total_pages: 0,
          })
        }
        return jsonResponse({ detail: 'Not found' }, 404)
      }),
    )

    renderCustomersPage()

    expect(
      await screen.findByText('Temporary database timeout'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('No customers yet')).toBeInTheDocument()
  })
})
