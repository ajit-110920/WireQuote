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

export interface MockBackendState {
  userId: string
  email: string
  fullName: string
  password: string
  companies: Map<string, MockCompany>
  memberships: MockMembership[]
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

  const state: MockBackendState = {
    userId,
    email,
    fullName,
    password,
    companies: new Map(),
    memberships: [],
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

    await fulfillJson(route, 404, { detail: 'Not found' })
  })

  return state
}
