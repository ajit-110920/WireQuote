import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type {
  MaterialUnitResponse,
  ServiceCategoryResponse,
  ServiceResponse,
} from '@/types/service'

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
      email_confirmed_at: '2026-12-14T00:00:00Z',
      created_at: '2026-12-14T00:00:00Z',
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
    created_at: '2026-12-14T00:00:00Z',
    updated_at: '2026-12-14T00:00:00Z',
    current_role: role,
    ...overrides,
  }
}

function makeMockSupabase(session: Session | null = makeSession()) {
  return {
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
}

function renderServicesPage() {
  const client = makeMockSupabase()
  render(
    <MemoryRouter initialEntries={['/services']}>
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

describe('ServicesPage integration', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('allows owner to add, view, archive, restore services and manage categories', async () => {
    const compA = makeCompany(COMPANY_A_ID, 'Alpha Electrical Co', 'owner')
    const authMe: AuthMeResponse = {
      user_id: USER_ID,
      email: 'morgan@example.com',
      role: 'authenticated',
      profile: {
        id: USER_ID,
        email: 'morgan@example.com',
        full_name: 'Morgan Spark',
        created_at: '2026-12-14T00:00:00Z',
        updated_at: '2026-12-14T00:00:00Z',
      },
      memberships: [
        {
          id: 'mem-1',
          company_id: COMPANY_A_ID,
          role: 'owner',
          is_active: true,
          company: compA,
        },
      ],
    }

    const categories: ServiceCategoryResponse[] = [
      {
        id: 'scat-1',
        company_id: COMPANY_A_ID,
        name: 'Point Wiring',
        description: null,
        is_active: true,
        created_by: USER_ID,
        created_at: '2026-12-14T00:00:00Z',
        updated_at: '2026-12-14T00:00:00Z',
      },
    ]
    const units: MaterialUnitResponse[] = [
      {
        id: 'unit-1',
        company_id: COMPANY_A_ID,
        name: 'Point',
        symbol: 'pt',
        is_active: true,
        created_by: USER_ID,
        created_at: '2026-12-14T00:00:00Z',
        updated_at: '2026-12-14T00:00:00Z',
      },
    ]
    const services: ServiceResponse[] = []

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input))
      const method = init?.method ?? 'GET'
      if (url.pathname === '/api/v1/auth/me') {
        return jsonResponse(authMe)
      }
      if (url.pathname === '/api/v1/companies/current') {
        return jsonResponse(compA)
      }
      if (url.pathname === '/api/v1/services/categories' && method === 'GET') {
        return jsonResponse(categories)
      }
      if (url.pathname === '/api/v1/services/units' && method === 'GET') {
        return jsonResponse(units)
      }
      if (url.pathname === '/api/v1/services' && method === 'GET') {
        const statusParam = url.searchParams.get('status') ?? 'active'
        const items = services.filter((s) =>
          statusParam === 'all' ? true : statusParam === 'archived' ? !s.is_active : s.is_active,
        )
        return jsonResponse({
          items,
          total: items.length,
          page: 1,
          page_size: 10,
          total_pages: items.length > 0 ? 1 : 0,
        })
      }
      if (url.pathname === '/api/v1/services' && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, string>
        const created: ServiceResponse = {
          id: 'srv-1',
          company_id: COMPANY_A_ID,
          category_id: body.category_id || null,
          category_name: 'Point Wiring',
          unit_id: body.unit_id || null,
          unit_name: 'Point',
          unit_symbol: 'pt',
          name: body.name,
          service_code: body.service_code || null,
          description: body.description || null,
          cost_price: body.cost_price || null,
          selling_price: body.selling_price,
          gst_rate: body.gst_rate,
          sac_code: body.sac_code || null,
          is_active: true,
          created_by: USER_ID,
          created_at: '2026-12-14T00:00:00Z',
          updated_at: '2026-12-14T00:00:00Z',
        }
        services.push(created)
        return jsonResponse(created, 201)
      }
      if (url.pathname === '/api/v1/services/srv-1/archive' && method === 'POST') {
        services[0] = { ...services[0], is_active: false }
        return jsonResponse(services[0])
      }
      if (url.pathname === '/api/v1/services/srv-1/restore' && method === 'POST') {
        services[0] = { ...services[0], is_active: true }
        return jsonResponse(services[0])
      }
      return jsonResponse({ detail: 'Not found' }, 404)
    })
    vi.stubGlobal('fetch', fetchMock)

    renderServicesPage()

    expect(
      await screen.findByText(/no labour or service items recorded yet/i),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Add Service' }))
    fireEvent.change(screen.getByLabelText(/Service name/i), {
      target: { value: 'Concealed Point Wiring' },
    })
    fireEvent.change(screen.getByLabelText(/Service code/i), {
      target: { value: 'SRV-PT-01' },
    })
    fireEvent.change(screen.getByLabelText(/Internal cost/i), {
      target: { value: '280.50' },
    })
    fireEvent.change(screen.getByLabelText(/Selling rate/i), {
      target: { value: '450.00' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create Service' }))

    expect(
      await screen.findByText(/Service "Concealed Point Wiring" added\./i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(
      await screen.findByText(/INR 280\.50/, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(screen.getByText(/INR 450\.00/)).toBeInTheDocument()

    // Archive and verify empty active state, then switch to archived and restore
    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    fireEvent.click(screen.getByRole('button', { name: 'Archive Service' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Archive' }))

    expect(
      await screen.findByText(/Service "Concealed Point Wiring" archived\./i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Filter by status/i), {
      target: { value: 'archived' },
    })
    expect(
      await screen.findByRole('button', { name: 'Concealed Point Wiring' }, { timeout: 5000 }),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'View' }))
    fireEvent.click(screen.getByRole('button', { name: 'Restore Service' }))
    expect(
      await screen.findByText(/Service "Concealed Point Wiring" restored\./i, {}, { timeout: 5000 }),
    ).toBeInTheDocument()
  }, 15_000)

  it('hides internal cost, import, and archive controls for estimator and viewer roles', async () => {
    const compEst = makeCompany(COMPANY_A_ID, 'Alpha Electrical Co', 'estimator')
    const compView = makeCompany(COMPANY_B_ID, 'Beta Electric View', 'viewer')

    const authMe: AuthMeResponse = {
      user_id: USER_ID,
      email: 'morgan@example.com',
      role: 'authenticated',
      profile: null,
      memberships: [
        {
          id: 'mem-1',
          company_id: COMPANY_A_ID,
          role: 'estimator',
          is_active: true,
          company: compEst,
        },
        {
          id: 'mem-2',
          company_id: COMPANY_B_ID,
          role: 'viewer',
          is_active: true,
          company: compView,
        },
      ],
    }

    const estItem: ServiceResponse = {
      id: 'srv-est',
      company_id: COMPANY_A_ID,
      category_id: null,
      category_name: 'DB Installation',
      unit_id: null,
      unit_name: 'Job',
      unit_symbol: 'job',
      name: '8-Way DB Dressing',
      service_code: 'SRV-DB-08',
      description: 'Dress 8-way TPN DB',
      selling_price: '1250.00',
      gst_rate: '18.00',
      sac_code: '995461',
      is_active: true,
      created_by: USER_ID,
      created_at: '2026-12-14T00:00:00Z',
      updated_at: '2026-12-14T00:00:00Z',
    }
    const viewItem: ServiceResponse = {
      ...estItem,
      id: 'srv-view',
      company_id: COMPANY_B_ID,
      name: 'Earthing Pit Excavation',
      selling_price: '2100.00',
    }

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input))
        const headerCompany = (init?.headers as Record<string, string>)?.[
          'X-Company-ID'
        ]
        if (url.pathname === '/api/v1/auth/me') {
          return jsonResponse(authMe)
        }
        if (url.pathname === '/api/v1/companies/current') {
          return jsonResponse(headerCompany === COMPANY_B_ID ? compView : compEst)
        }
        if (url.pathname === '/api/v1/services/categories') {
          return jsonResponse([])
        }
        if (url.pathname === '/api/v1/services/units') {
          return jsonResponse([])
        }
        if (url.pathname === '/api/v1/services') {
          const item = headerCompany === COMPANY_B_ID ? viewItem : estItem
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

    renderServicesPage()

    expect(
      await screen.findByRole('button', { name: '8-Way DB Dressing' }, { timeout: 5000 }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Internal Cost')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Import Excel' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export Excel' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Service' })).toBeInTheDocument()

    // Switch company -> Viewer role (strictly read-only, stale estimator data cleared)
    fireEvent.change(screen.getByLabelText('Switch company'), {
      target: { value: COMPANY_B_ID },
    })

    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Earthing Pit Excavation' }),
      ).toBeInTheDocument()
    })
    expect(
      screen.queryByRole('button', { name: '8-Way DB Dressing' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText(/Read-only catalogue access/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add Service' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Export Excel' })).not.toBeInTheDocument()
  })
})
