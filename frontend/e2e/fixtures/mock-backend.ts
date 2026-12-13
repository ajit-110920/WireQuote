import type { Page, Route } from '@playwright/test'
import { createValidPngFile } from './test-assets'

interface MockCompany {
  id: string
  name: string
  slug: string | null
  email: string | null
  phone: string | null
  address: string | null
  website: string | null
  tax_id: string | null
  currency_code: string
  default_tax_rate: number
  quote_prefix: string
  terms_and_conditions: string | null
  logo_path: string | null
  created_by: string
  created_at: string
  updated_at: string
}

interface MockMembership {
  id: string
  company_id: string
  user_id: string
  role: string
  is_active: boolean
  created_at: string
}

export interface MockCustomer {
  id: string
  company_id: string
  customer_type: 'individual' | 'business'
  name: string
  business_name: string | null
  contact_person: string | null
  email: string | null
  phone: string | null
  alternate_phone: string | null
  billing_address: string | null
  site_address: string | null
  city: string | null
  state: string | null
  postal_code: string | null
  country: string
  tax_id: string | null
  notes: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockBackendState {
  userId: string
  email: string
  fullName: string
  password: string
  companies: Map<string, MockCompany>
  memberships: MockMembership[]
  customers: MockCustomer[]
  storageObjects: Map<string, Buffer>
  deletedStoragePaths: string[]
  lastCompanyHeaders: string[]
  failNextCompanyPatch: boolean
  forceExpiredSession: boolean
}

function createUnsignedTestJwt(userId: string, email: string): string {
  const encode = (obj: Record<string, unknown>) =>
    Buffer.from(JSON.stringify(obj)).toString('base64url')
  const now = Math.floor(Date.now() / 1000)
  return `${encode({ alg: 'none', typ: 'JWT' })}.${encode({
    sub: userId,
    email,
    role: 'authenticated',
    aud: 'authenticated',
    exp: now + 3600,
    iat: now,
  })}.mock-sig`
}

export async function installMockBackend(
  page: Page,
  overrides: Partial<{ email: string; password: string; fullName: string }> = {},
): Promise<MockBackendState> {
  const userId = '11111111-1111-1111-1111-111111111111'
  const email = overrides.email ?? 'e2e-mock@wirequote.test'
  const password = overrides.password ?? 'StrongPass123!'
  const fullName = overrides.fullName ?? 'E2E Test Contractor'
  const accessToken = createUnsignedTestJwt(userId, email)
  let companySeq = 0
  let customerSeq = 0

  const state: MockBackendState = {
    userId,
    email,
    fullName,
    password,
    companies: new Map(),
    memberships: [],
    customers: [],
    storageObjects: new Map(),
    deletedStoragePaths: [],
    lastCompanyHeaders: [],
    failNextCompanyPatch: false,
    forceExpiredSession: false,
  }

  const fulfillJson = async (route: Route, status: number, body: unknown) => {
    await route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    })
  }

  // Mock Supabase Auth endpoints
  await page.route('**/auth/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const pathname = url.pathname

    if (pathname.endsWith('/auth/v1/token') && request.method() === 'POST') {
      const payload = request.postDataJSON() as {
        email?: string
        password?: string
      } | null
      if (
        payload?.email === state.email &&
        payload?.password === state.password
      ) {
        await fulfillJson(route, 200, {
          access_token: accessToken,
          token_type: 'bearer',
          expires_in: 3600,
          expires_at: Math.floor(Date.now() / 1000) + 3600,
          refresh_token: 'mock-refresh-token',
          user: {
            id: state.userId,
            aud: 'authenticated',
            role: 'authenticated',
            email: state.email,
            email_confirmed_at: '2026-12-10T00:00:00Z',
            user_metadata: { full_name: state.fullName },
            app_metadata: {},
            created_at: '2026-12-10T00:00:00Z',
          },
        })
        return
      }
      await fulfillJson(route, 400, {
        error: 'invalid_grant',
        error_description: 'Invalid login credentials',
      })
      return
    }

    if (pathname.endsWith('/auth/v1/user') && request.method() === 'GET') {
      await fulfillJson(route, 200, {
        id: state.userId,
        aud: 'authenticated',
        role: 'authenticated',
        email: state.email,
        email_confirmed_at: '2026-12-10T00:00:00Z',
        user_metadata: { full_name: state.fullName },
      })
      return
    }

    if (pathname.endsWith('/auth/v1/logout')) {
      await route.fulfill({ status: 204, body: '' })
      return
    }

    await fulfillJson(route, 200, {})
  })

  // Mock Supabase Storage endpoints for company-assets bucket
  await page.route('**/storage/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const pathname = url.pathname

    // Signed URL download rendering
    if (pathname.includes('/storage/v1/mock-signed/')) {
      const objectPath = decodeURIComponent(
        pathname.split('/storage/v1/mock-signed/')[1] ?? '',
      )
      const data =
        state.storageObjects.get(objectPath) ?? createValidPngFile().buffer
      await route.fulfill({
        status: 200,
        contentType: 'image/png',
        body: data,
      })
      return
    }

    // Create signed URL: POST /storage/v1/object/sign/company-assets/<path>
    if (
      pathname.includes('/storage/v1/object/sign/company-assets/') &&
      request.method() === 'POST'
    ) {
      const objectPath = decodeURIComponent(
        pathname.split('/storage/v1/object/sign/company-assets/')[1] ?? '',
      )
      if (!state.storageObjects.has(objectPath)) {
        await fulfillJson(route, 404, { error: 'Object not found' })
        return
      }
      await fulfillJson(route, 200, {
        signedURL: `/storage/v1/mock-signed/${encodeURIComponent(objectPath)}?token=short-lived`,
      })
      return
    }

    // Delete objects: DELETE /storage/v1/object/company-assets
    if (
      pathname.endsWith('/storage/v1/object/company-assets') &&
      request.method() === 'DELETE'
    ) {
      const body = request.postDataJSON() as { prefixes?: string[] } | null
      const prefixes = body?.prefixes ?? []
      for (const prefix of prefixes) {
        state.storageObjects.delete(prefix)
        state.deletedStoragePaths.push(prefix)
      }
      await fulfillJson(route, 200, prefixes.map((name) => ({ name })))
      return
    }

    // Upload object: POST /storage/v1/object/company-assets/<path>
    if (
      pathname.includes('/storage/v1/object/company-assets/') &&
      request.method() === 'POST'
    ) {
      const objectPath = decodeURIComponent(
        pathname.split('/storage/v1/object/company-assets/')[1] ?? '',
      )
      const bodyBuffer = request.postDataBuffer() ?? Buffer.from('mock')
      state.storageObjects.set(objectPath, bodyBuffer)
      await fulfillJson(route, 200, {
        Key: `company-assets/${objectPath}`,
        Id: objectPath,
      })
      return
    }

    await fulfillJson(route, 404, { error: 'Unhandled mock storage route' })
  })

  // Mock FastAPI backend endpoints
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const pathname = url.pathname

    if (pathname === '/api/v1/health') {
      await fulfillJson(route, 200, {
        status: 'ok',
        service: 'WireQuote API',
        version: '0.1.0',
        environment: 'test',
        timestamp: new Date().toISOString(),
      })
      return
    }

    const authHeader = request.headers()['authorization']
    if (!authHeader || !authHeader.startsWith('Bearer ') || state.forceExpiredSession) {
      await fulfillJson(route, 401, { detail: 'Invalid or expired authentication token.' })
      return
    }

    if (pathname === '/api/v1/auth/me' && request.method() === 'GET') {
      const memberships = state.memberships.map((m) => {
        const company = state.companies.get(m.company_id) ?? null
        return {
          ...m,
          company: company ? { ...company, current_role: m.role } : null,
        }
      })
      await fulfillJson(route, 200, {
        user_id: state.userId,
        email: state.email,
        role: 'authenticated',
        profile: {
          id: state.userId,
          email: state.email,
          full_name: state.fullName,
          created_at: '2026-12-10T00:00:00Z',
          updated_at: '2026-12-10T00:00:00Z',
        },
        memberships,
      })
      return
    }

    if (pathname === '/api/v1/companies' && request.method() === 'POST') {
      const payload = request.postDataJSON() as Record<string, unknown>
      companySeq += 1
      const companyId = `aaaaaaaa-aaaa-aaaa-aaaa-${String(companySeq).padStart(12, '0')}`
      const now = new Date().toISOString()
      const created: MockCompany = {
        id: companyId,
        name: String(payload.name),
        slug: null,
        email: (payload.email as string | null) ?? null,
        phone: (payload.phone as string | null) ?? null,
        address: (payload.address as string | null) ?? null,
        website: (payload.website as string | null) ?? null,
        tax_id: (payload.tax_id as string | null) ?? null,
        currency_code: String(payload.currency_code ?? 'USD').toUpperCase(),
        default_tax_rate: Number(payload.default_tax_rate ?? 0),
        quote_prefix: String(payload.quote_prefix ?? 'WQ-'),
        terms_and_conditions:
          (payload.terms_and_conditions as string | null) ?? null,
        logo_path: null,
        created_by: state.userId,
        created_at: now,
        updated_at: now,
      }
      state.companies.set(companyId, created)
      state.memberships.push({
        id: `mem-${companySeq}`,
        company_id: companyId,
        user_id: state.userId,
        role: 'owner',
        is_active: true,
        created_at: now,
      })
      await fulfillJson(route, 201, { ...created, current_role: 'owner' })
      return
    }

    if (pathname === '/api/v1/companies/current') {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      state.lastCompanyHeaders.push(companyId)
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      const company = state.companies.get(companyId)
      if (!membership || !company) {
        await fulfillJson(route, 403, {
          detail: 'You do not have access to the requested company.',
        })
        return
      }

      if (request.method() === 'GET') {
        await fulfillJson(route, 200, {
          ...company,
          current_role: membership.role,
        })
        return
      }

      if (request.method() === 'PATCH') {
        if (!['owner', 'admin'].includes(membership.role)) {
          await fulfillJson(route, 403, {
            detail: 'Insufficient company permissions for this action.',
          })
          return
        }
        if (state.failNextCompanyPatch) {
          state.failNextCompanyPatch = false
          await fulfillJson(route, 500, {
            detail: 'Simulated backend update failure',
          })
          return
        }
        const updates = request.postDataJSON() as Record<string, unknown>
        if (updates.logo_path === '') {
          updates.logo_path = null
        }
        const updated: MockCompany = {
          ...company,
          ...updates,
          updated_at: new Date().toISOString(),
        }
        state.companies.set(companyId, updated)
        await fulfillJson(route, 200, {
          ...updated,
          current_role: membership.role,
        })
        return
      }
    }

    if (
      pathname === '/api/v1/customers' ||
      pathname.startsWith('/api/v1/customers/')
    ) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      state.lastCompanyHeaders.push(companyId)
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      const company = state.companies.get(companyId)
      if (!membership || !company) {
        await fulfillJson(route, 403, {
          detail: 'You do not have access to the requested company.',
        })
        return
      }

      if (pathname === '/api/v1/customers' && request.method() === 'GET') {
        const page = Math.max(1, Number(url.searchParams.get('page') ?? '1'))
        const pageSize = Math.max(
          1,
          Math.min(100, Number(url.searchParams.get('page_size') ?? '20')),
        )
        const search = (url.searchParams.get('search') ?? '').trim().toLowerCase()
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const customerType = url.searchParams.get('customer_type') ?? ''
        const sortBy = url.searchParams.get('sort_by') ?? 'created_at'
        const sortDir = url.searchParams.get('sort_dir') ?? 'desc'

        const filtered = state.customers.filter((c) => {
          if (c.company_id !== companyId) return false
          if (statusFilter === 'active' && !c.is_active) return false
          if (statusFilter === 'archived' && c.is_active) return false
          if (customerType && c.customer_type !== customerType) return false
          if (search) {
            const haystack = [
              c.name,
              c.business_name ?? '',
              c.email ?? '',
              c.phone ?? '',
            ]
              .join(' ')
              .toLowerCase()
            if (!haystack.includes(search)) return false
          }
          return true
        })

        filtered.sort((a, b) => {
          const av = String(
            sortBy === 'name'
              ? a.name
              : sortBy === 'updated_at'
                ? a.updated_at
                : a.created_at,
          ).toLowerCase()
          const bv = String(
            sortBy === 'name'
              ? b.name
              : sortBy === 'updated_at'
                ? b.updated_at
                : b.created_at,
          ).toLowerCase()
          const cmp = av.localeCompare(bv) || a.id.localeCompare(b.id)
          return sortDir === 'asc' ? cmp : -cmp
        })

        const total = filtered.length
        const totalPages = total === 0 ? 0 : Math.ceil(total / pageSize)
        const start = (page - 1) * pageSize
        const items = filtered.slice(start, start + pageSize)
        await fulfillJson(route, 200, {
          items,
          total,
          page,
          page_size: pageSize,
          total_pages: totalPages,
        })
        return
      }

      if (pathname === '/api/v1/customers' && request.method() === 'POST') {
        if (!['owner', 'admin', 'estimator'].includes(membership.role)) {
          await fulfillJson(route, 403, {
            detail: 'Insufficient company permissions for this action.',
          })
          return
        }
        const payload = request.postDataJSON() as Record<string, unknown>
        const rawName = String(payload.name ?? '').trim()
        if (rawName.length < 2) {
          await fulfillJson(route, 422, {
            detail: 'Customer name must be at least 2 characters.',
          })
          return
        }
        customerSeq += 1
        const now = new Date().toISOString()
        const created: MockCustomer = {
          id: `cccccccc-cccc-cccc-cccc-${String(customerSeq).padStart(12, '0')}`,
          company_id: companyId,
          customer_type:
            payload.customer_type === 'business' ? 'business' : 'individual',
          name: rawName,
          business_name: (payload.business_name as string | null) ?? null,
          contact_person: (payload.contact_person as string | null) ?? null,
          email: (payload.email as string | null) ?? null,
          phone: (payload.phone as string | null) ?? null,
          alternate_phone: (payload.alternate_phone as string | null) ?? null,
          billing_address: (payload.billing_address as string | null) ?? null,
          site_address: (payload.site_address as string | null) ?? null,
          city: (payload.city as string | null) ?? null,
          state: (payload.state as string | null) ?? null,
          postal_code: (payload.postal_code as string | null) ?? null,
          country: String(payload.country ?? 'India').trim() || 'India',
          tax_id: (payload.tax_id as string | null) ?? null,
          notes: (payload.notes as string | null) ?? null,
          is_active: true,
          created_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.customers.push(created)
        await fulfillJson(route, 201, created)
        return
      }

      const parts = pathname.split('/')
      const customerId = parts[4] ?? ''
      const action = parts[5] ?? ''
      const idx = state.customers.findIndex(
        (c) => c.id === customerId && c.company_id === companyId,
      )
      if (idx === -1) {
        await fulfillJson(route, 404, { detail: 'Customer not found.' })
        return
      }

      if (!action && request.method() === 'GET') {
        await fulfillJson(route, 200, state.customers[idx])
        return
      }

      if (!action && request.method() === 'PATCH') {
        if (!['owner', 'admin', 'estimator'].includes(membership.role)) {
          await fulfillJson(route, 403, {
            detail: 'Insufficient company permissions for this action.',
          })
          return
        }
        const updates = request.postDataJSON() as Record<string, unknown>
        const updated: MockCustomer = {
          ...state.customers[idx],
          ...updates,
          company_id: companyId,
          updated_at: new Date().toISOString(),
        }
        state.customers[idx] = updated
        await fulfillJson(route, 200, updated)
        return
      }

      if (action === 'archive' && request.method() === 'POST') {
        if (!['owner', 'admin'].includes(membership.role)) {
          await fulfillJson(route, 403, {
            detail: 'Insufficient company permissions for this action.',
          })
          return
        }
        state.customers[idx] = {
          ...state.customers[idx],
          is_active: false,
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, state.customers[idx])
        return
      }

      if (action === 'restore' && request.method() === 'POST') {
        if (!['owner', 'admin'].includes(membership.role)) {
          await fulfillJson(route, 403, {
            detail: 'Insufficient company permissions for this action.',
          })
          return
        }
        state.customers[idx] = {
          ...state.customers[idx],
          is_active: true,
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, state.customers[idx])
        return
      }
    }

    await fulfillJson(route, 404, { detail: 'Not found' })
  })

  return state
}
