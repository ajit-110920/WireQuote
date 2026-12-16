import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'
import type {
  MaterialCategoryResponse,
  MaterialResponse,
  MaterialUnitResponse,
} from '@/types/material'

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
      email_confirmed_at: '2026-12-13T00:00:00Z',
      created_at: '2026-12-13T00:00:00Z',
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
    created_at: '2026-12-13T00:00:00Z',
    updated_at: '2026-12-13T00:00:00Z',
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

function renderProductsPage() {
  const client = makeMockSupabase()
  render(
    <MemoryRouter initialEntries={['/products']}>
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

describe('Milestone 3.2 ProductsPage catalogue workflows & RBAC', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it(
    'supports category/unit setup, decimal material CRUD, search/filter/pagination, archive/restore, and Excel import preview',
    async () => {
      const companyA = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'owner')
      const categories: MaterialCategoryResponse[] = []
      const units: MaterialUnitResponse[] = []
      const materials: MaterialResponse[] = Array.from({ length: 10 }, (_, idx) => ({
        id: `mat-${String(idx + 1).padStart(2, '0')}`,
        company_id: COMPANY_A_ID,
        category_id: null,
        category_name: null,
        unit_id: null,
        unit_name: null,
        unit_symbol: null,
        name: `Cable Item ${String(idx + 1).padStart(2, '0')}`,
        material_code: `CBL-${idx + 1}`,
        brand: idx % 2 === 0 ? 'Polycab' : 'Havells',
        model_number: `M-${idx + 1}`,
        specifications: '1100V copper',
        description: null,
        purchase_price: '100.00',
        selling_price: '140.00',
        gst_rate: '18.00',
        hsn_code: '8544',
        is_active: true,
        created_by: USER_ID,
        created_at: '2026-12-13T00:00:00Z',
        updated_at: '2026-12-13T00:00:00Z',
      }))

      let nextSeq = 11

      vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = new URL(String(input))
          const method = init?.method ?? 'GET'

          if (url.pathname === '/api/v1/auth/me') {
            const authMe: AuthMeResponse = {
              user_id: USER_ID,
              email: 'morgan@example.com',
              role: 'authenticated',
              profile: null,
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

          if (url.pathname === '/api/v1/materials/categories' && method === 'GET') {
            return jsonResponse(categories)
          }

          if (url.pathname === '/api/v1/materials/units' && method === 'GET') {
            return jsonResponse(units)
          }

          if (url.pathname === '/api/v1/materials/bootstrap-defaults') {
            categories.push({
              id: 'cat-default',
              company_id: COMPANY_A_ID,
              name: 'Switchgear & MCBs',
              description: null,
              is_active: true,
              created_by: USER_ID,
              created_at: '2026-12-13T00:00:00Z',
              updated_at: '2026-12-13T00:00:00Z',
            })
            units.push({
              id: 'unit-default',
              company_id: COMPANY_A_ID,
              name: 'Piece',
              symbol: 'pcs',
              is_active: true,
              created_by: USER_ID,
              created_at: '2026-12-13T00:00:00Z',
              updated_at: '2026-12-13T00:00:00Z',
            })
            return jsonResponse({ categories_added: 1, units_added: 1 })
          }

          if (url.pathname === '/api/v1/materials' && method === 'GET') {
            const page = Number(url.searchParams.get('page') ?? '1')
            const pageSize = Number(url.searchParams.get('page_size') ?? '10')
            const search = (url.searchParams.get('search') ?? '').toLowerCase()
            const statusFilter = url.searchParams.get('status') ?? 'active'
            const brand = url.searchParams.get('brand') ?? ''
            const catId = url.searchParams.get('category_id') ?? ''

            const filtered = materials.filter((item) => {
              if (statusFilter === 'active' && !item.is_active) return false
              if (statusFilter === 'archived' && item.is_active) return false
              if (brand && item.brand !== brand) return false
              if (catId && item.category_id !== catId) return false
              if (search) {
                const hay = [
                  item.name,
                  item.material_code ?? '',
                  item.brand ?? '',
                  item.model_number ?? '',
                  item.specifications ?? '',
                ]
                  .join(' ')
                  .toLowerCase()
                if (!hay.includes(search)) return false
              }
              return true
            })
            const start = (page - 1) * pageSize
            return jsonResponse({
              items: filtered.slice(start, start + pageSize),
              total: filtered.length,
              page,
              page_size: pageSize,
              total_pages: Math.ceil(filtered.length / pageSize),
              available_brands: ['Havells', 'Polycab', 'Schneider'],
            })
          }

          if (url.pathname === '/api/v1/materials' && method === 'POST') {
            const body = JSON.parse(String(init?.body ?? '{}')) as Record<
              string,
              unknown
            >
            const created: MaterialResponse = {
              id: `mat-${nextSeq++}`,
              company_id: COMPANY_A_ID,
              category_id: (body.category_id as string | null) ?? null,
              category_name: body.category_id ? 'Switchgear & MCBs' : null,
              unit_id: (body.unit_id as string | null) ?? null,
              unit_name: body.unit_id ? 'Piece' : null,
              unit_symbol: body.unit_id ? 'pcs' : null,
              name: String(body.name),
              material_code: (body.material_code as string | null) ?? null,
              brand: (body.brand as string | null) ?? null,
              model_number: (body.model_number as string | null) ?? null,
              specifications: (body.specifications as string | null) ?? null,
              description: (body.description as string | null) ?? null,
              purchase_price: (body.purchase_price as string | null) ?? null,
              selling_price: String(body.selling_price),
              gst_rate: String(body.gst_rate),
              hsn_code: (body.hsn_code as string | null) ?? null,
              is_active: true,
              created_by: USER_ID,
              created_at: '2026-12-13T00:00:00Z',
              updated_at: '2026-12-13T00:00:00Z',
            }
            materials.unshift(created)
            return jsonResponse(created, 201)
          }

          if (url.pathname.endsWith('/archive') && method === 'POST') {
            const id = url.pathname.split('/')[4]
            const idx = materials.findIndex((m) => m.id === id)
            materials[idx] = { ...materials[idx], is_active: false }
            return jsonResponse(materials[idx])
          }

          if (url.pathname.endsWith('/restore') && method === 'POST') {
            const id = url.pathname.split('/')[4]
            const idx = materials.findIndex((m) => m.id === id)
            materials[idx] = { ...materials[idx], is_active: true }
            return jsonResponse(materials[idx])
          }

          if (
            url.pathname.startsWith('/api/v1/materials/mat-') &&
            method === 'PATCH'
          ) {
            const id = url.pathname.split('/')[4]
            const body = JSON.parse(String(init?.body ?? '{}')) as Record<
              string,
              unknown
            >
            const idx = materials.findIndex((m) => m.id === id)
            materials[idx] = { ...materials[idx], ...body }
            return jsonResponse(materials[idx])
          }

          if (url.pathname === '/api/v1/materials/import/preview') {
            return jsonResponse({
              file_name: 'bulk.xlsx',
              total_rows: 2,
              valid_count: 1,
              error_count: 0,
              duplicate_count: 1,
              warnings: [
                'Duplicate rows were detected. Existing material prices are never overwritten silently.',
              ],
              rows: [
                {
                  row_number: 2,
                  status: 'valid',
                  errors: [],
                  duplicate_reason: null,
                  existing_material_id: null,
                  category_id: 'cat-default',
                  category_name: 'Switchgear & MCBs',
                  unit_id: 'unit-default',
                  unit_name: 'Piece (pcs)',
                  name: 'RCCB 40A 30mA',
                  material_code: 'RCCB-40',
                  brand: 'Schneider',
                  model_number: 'A9R11440',
                  specifications: '4P 40A 30mA',
                  description: null,
                  purchase_price: '1250.50',
                  selling_price: '1690.00',
                  gst_rate: '18.00',
                  hsn_code: '8536',
                },
                {
                  row_number: 3,
                  status: 'duplicate_existing',
                  errors: [],
                  duplicate_reason: 'Material code already exists.',
                  existing_material_id: 'mat-01',
                  category_id: null,
                  category_name: null,
                  unit_id: null,
                  unit_name: null,
                  name: 'Cable Item 01',
                  material_code: 'CBL-1',
                  brand: 'Polycab',
                  model_number: null,
                  specifications: null,
                  description: null,
                  purchase_price: '999.00',
                  selling_price: '999.00',
                  gst_rate: '18.00',
                  hsn_code: null,
                },
              ],
            })
          }

          if (url.pathname === '/api/v1/materials/import/confirm') {
            materials.unshift({
              id: `mat-${nextSeq++}`,
              company_id: COMPANY_A_ID,
              category_id: 'cat-default',
              category_name: 'Switchgear & MCBs',
              unit_id: 'unit-default',
              unit_name: 'Piece',
              unit_symbol: 'pcs',
              name: 'RCCB 40A 30mA',
              material_code: 'RCCB-40',
              brand: 'Schneider',
              model_number: 'A9R11440',
              specifications: '4P 40A 30mA',
              description: null,
              purchase_price: '1250.50',
              selling_price: '1690.00',
              gst_rate: '18.00',
              hsn_code: '8536',
              is_active: true,
              created_by: USER_ID,
              created_at: '2026-12-13T00:00:00Z',
              updated_at: '2026-12-13T00:00:00Z',
            })
            return jsonResponse({ inserted_count: 1, skipped_duplicate_count: 1 })
          }

          return jsonResponse({ detail: 'Not found' }, 404)
        }),
      )

      renderProductsPage()

      expect(
        await screen.findByRole('heading', { name: 'Products & Materials' }),
      ).toBeInTheDocument()
      expect(await screen.findByText('Cable Item 01')).toBeInTheDocument()

      // Switch to Categories & Units tab and load starter defaults
      fireEvent.click(screen.getByRole('tab', { name: 'Categories & Units' }))
      fireEvent.click(
        await screen.findByRole('button', { name: 'Load Starter Categories & Units' }),
      )
      expect(await screen.findByText('Switchgear & MCBs')).toBeInTheDocument()

      // Switch back and add a material -> triggers 11 items -> 2 pages
      fireEvent.click(screen.getByRole('tab', { name: 'Materials Catalogue' }))
      fireEvent.click(screen.getByRole('button', { name: 'Add Material' }))

      fireEvent.click(screen.getByRole('button', { name: 'Create Material' }))
      expect(
        await screen.findByText(
          'Material name must be between 2 and 160 characters.',
        ),
      ).toBeInTheDocument()

      fireEvent.change(screen.getByLabelText(/Material name/i), {
        target: { value: '63A Isolator' },
      })
      fireEvent.change(screen.getByLabelText(/Purchase price/i), {
        target: { value: '325.25' },
      })
      fireEvent.change(screen.getByLabelText(/Selling price/i), {
        target: { value: '450.75' },
      })
      fireEvent.click(screen.getByRole('button', { name: 'Create Material' }))

      expect(
        await screen.findByText('Material "63A Isolator" added.'),
      ).toBeInTheDocument()
      expect(
        await screen.findByText('Page 1 of 2', {}, { timeout: 4000 }),
      ).toBeInTheDocument()

      // Bulk Excel Import Preview & Confirm
      fireEvent.click(screen.getByRole('button', { name: 'Import Excel' }))
      const xlsxInput = screen.getByLabelText(/Select Excel file/i)
      const file = new File([new Uint8Array([80, 75, 3, 4])], 'bulk.xlsx', {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      })
      fireEvent.change(xlsxInput, { target: { files: [file] } })
      fireEvent.click(screen.getByRole('button', { name: 'Preview Import' }))
      expect(await screen.findByText('RCCB 40A 30mA')).toBeInTheDocument()
      expect(screen.getByText('Existing Duplicate')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Confirm Import' }))
      expect(
        await screen.findByText(
          /Imported 1 material \(1 existing duplicates skipped\)/i,
        ),
      ).toBeInTheDocument()

      // Search & archive & restore
      fireEvent.change(screen.getByLabelText(/Search materials/i), {
        target: { value: '63A Isolator' },
      })
      await waitFor(() => {
        expect(screen.getByText('63A Isolator')).toBeInTheDocument()
        expect(screen.queryByText('Cable Item 01')).not.toBeInTheDocument()
      })

      fireEvent.click(screen.getByRole('button', { name: 'View' }))
      fireEvent.click(screen.getByRole('button', { name: 'Archive Material' }))
      fireEvent.click(screen.getByRole('button', { name: 'Confirm Archive' }))
      expect(
        await screen.findByText('Material "63A Isolator" archived.'),
      ).toBeInTheDocument()

      fireEvent.change(screen.getByLabelText(/Filter by status/i), {
        target: { value: 'archived' },
      })
      expect(await screen.findByText('63A Isolator')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'View' }))
      fireEvent.click(screen.getByRole('button', { name: 'Restore Material' }))
      expect(
        await screen.findByText('Material "63A Isolator" restored.'),
      ).toBeInTheDocument()
    },
    30_000,
  )

  it('hides purchase prices for estimator/viewer, prevents stale company data on switch, and shows read-only controls for viewer', async () => {
    const companyEst = makeCompany(COMPANY_A_ID, 'Est Co', 'estimator')
    const companyView = makeCompany(COMPANY_B_ID, 'View Co', 'viewer')

    const estItem: MaterialResponse = {
      id: 'mat-est',
      company_id: COMPANY_A_ID,
      category_id: null,
      category_name: 'Wires',
      unit_id: null,
      unit_name: 'Meter',
      unit_symbol: 'm',
      name: 'Estimator Wire Item',
      material_code: 'EST-1',
      brand: 'Polycab',
      model_number: null,
      specifications: null,
      description: null,
      selling_price: '25.00',
      gst_rate: '18.00',
      hsn_code: null,
      is_active: true,
      created_by: USER_ID,
      created_at: '2026-12-13T00:00:00Z',
      updated_at: '2026-12-13T00:00:00Z',
    }
    const viewItem: MaterialResponse = {
      ...estItem,
      id: 'mat-view',
      company_id: COMPANY_B_ID,
      name: 'Viewer Switch Item',
      material_code: 'VW-1',
    }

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
                role: 'estimator',
                is_active: true,
                company: companyEst,
              },
              {
                id: 'm2',
                company_id: COMPANY_B_ID,
                role: 'viewer',
                is_active: true,
                company: companyView,
              },
            ],
          })
        }
        if (url.pathname === '/api/v1/companies/current') {
          return jsonResponse(companyId === COMPANY_B_ID ? companyView : companyEst)
        }
        if (url.pathname.startsWith('/api/v1/materials/categories')) {
          return jsonResponse([])
        }
        if (url.pathname.startsWith('/api/v1/materials/units')) {
          return jsonResponse([])
        }
        if (url.pathname === '/api/v1/materials') {
          return jsonResponse({
            items: [companyId === COMPANY_B_ID ? viewItem : estItem],
            total: 1,
            page: 1,
            page_size: 10,
            total_pages: 1,
            available_brands: ['Polycab'],
          })
        }
        return jsonResponse({ detail: 'Not found' }, 404)
      }),
    )

    renderProductsPage()

    expect(await screen.findByText('Estimator Wire Item')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Material' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Export Excel' })).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Import Excel' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/Cost:/i)).not.toBeInTheDocument()

    // Open Add modal as estimator -> Purchase price input MUST NOT render
    fireEvent.click(screen.getByRole('button', { name: 'Add Material' }))
    expect(screen.queryByLabelText(/Purchase price/i)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    // Switch to Viewer company -> stale Estimator item clears, read-only banner shown
    fireEvent.change(screen.getByLabelText('Switch company'), {
      target: { value: COMPANY_B_ID },
    })
    expect(await screen.findByText('Viewer Switch Item')).toBeInTheDocument()
    expect(screen.queryByText('Estimator Wire Item')).not.toBeInTheDocument()
    expect(
      screen.getByText(/You have read-only viewer access in View Co/i),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Add Material' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Export Excel' }),
    ).not.toBeInTheDocument()
  })
})
