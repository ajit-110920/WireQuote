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
  timezone?: string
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

export interface MockMaterialCategory {
  id: string
  company_id: string
  name: string
  description: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockMaterialUnit {
  id: string
  company_id: string
  name: string
  symbol: string
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockMaterial {
  id: string
  company_id: string
  category_id: string | null
  unit_id: string | null
  name: string
  material_code: string | null
  brand: string | null
  model_number: string | null
  specifications: string | null
  description: string | null
  purchase_price: string | null
  selling_price: string
  gst_rate: string
  hsn_code: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockServiceCategory {
  id: string
  company_id: string
  name: string
  description: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockService {
  id: string
  company_id: string
  category_id: string | null
  unit_id: string | null
  name: string
  service_code: string | null
  description: string | null
  cost_price: string | null
  selling_price: string
  gst_rate: string
  sac_code: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MockQuotationNumberConfig {
  company_id: string
  prefix: string
  separator: string
  use_financial_year: boolean
  financial_year_format: 'YY-YY' | 'YYYY-YY'
  sequence_padding: number
  starting_number: number
}

export interface MockQuotation {
  id: string
  company_id: string
  customer_id: string
  quotation_number: string
  financial_year: string | null
  sequence_number: number
  status: string
  version: number
  revision_number: number
  root_quotation_id: string
  parent_quotation_id: string | null
  superseded_by_quotation_id: string | null
  is_latest_revision: boolean
  is_finalized: boolean
  finalized_at: string | null
  requested_advance_type: 'none' | 'percentage' | 'fixed'
  requested_advance_value: string
  requested_advance_amount: string
  total_received: string
  outstanding_balance: string
  template_id?: string | null
  title: string
  project_name: string | null
  reference_number: string | null
  quotation_date: string
  validity_date: string | null
  currency_code: string
  customer_type_snapshot: string
  customer_name_snapshot: string
  customer_business_name_snapshot: string | null
  customer_state_snapshot: string | null
  company_state: string | null
  place_of_supply_state: string | null
  gst_pricing_mode: 'exclusive' | 'inclusive'
  tax_mode: 'auto' | 'cgst_sgst' | 'igst'
  resolved_tax_supply: 'cgst_sgst' | 'igst' | 'unassigned'
  discount_type: 'none' | 'percentage' | 'fixed'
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
  internal_notes: string | null
  sections: Array<Record<string, unknown>>
  items: Array<Record<string, unknown>>
  is_active: boolean
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface MockDocumentTemplate {
  id: string
  company_id: string
  name: string
  layout_key: 'classic_contractor' | 'modern_professional' | 'detailed_boq'
  description: string | null
  is_default: boolean
  is_active: boolean
  template_version: number
  document_title: string
  paper_size: 'A4' | 'LETTER'
  primary_color: string
  accent_color: string
  margin_top_mm: string
  margin_bottom_mm: string
  margin_left_mm: string
  margin_right_mm: string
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

export interface MockBackendState {
  userId: string
  email: string
  fullName: string
  password: string
  companies: Map<string, MockCompany>
  memberships: MockMembership[]
  customers: MockCustomer[]
  materialCategories: MockMaterialCategory[]
  materialUnits: MockMaterialUnit[]
  materials: MockMaterial[]
  serviceCategories: MockServiceCategory[]
  services: MockService[]
  quotationNumberConfigs: Map<string, MockQuotationNumberConfig>
  quotationSequences: Map<string, number>
  quotations: MockQuotation[]
  documentTemplates: MockDocumentTemplate[]
  storageObjects: Map<string, Buffer>
  deletedStoragePaths: string[]
  lastCompanyHeaders: string[]
  failNextCompanyPatch: boolean
  forceExpiredSession: boolean
  aiPlatformEnabled: boolean
  failNextAiPatch: boolean
  failNextAiSmokeTest: boolean
  aiSettingsByCompany: Map<
    string,
    {
      company_id: string
      is_ai_enabled: boolean
      monthly_request_limit: number
      monthly_token_limit: number | null
      max_concurrent_requests: number
      updated_at: string
    }
  >
  aiUsageByCompany: Map<
    string,
    {
      billing_period_start: string
      requests_used: number
      succeeded_count: number
      failed_count: number
      active_concurrent_requests: number
      reserved_tokens: number
      input_tokens: number
      output_tokens: number
      total_tokens: number
      partial_usage_count: number
      estimated_cost_usd: string | null
    }
  >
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
  let categorySeq = 0
  let unitSeq = 0
  let materialSeq = 0
  let serviceCategorySeq = 0
  let serviceSeq = 0
  let quotationSeq = 0
  let paymentSeq = 0
  const quotationPayments = new Map<string, Array<Record<string, unknown>>>()
  const quotationActivity = new Map<string, Array<Record<string, unknown>>>()
  const quotationSnapshots = new Map<string, { summary: Record<string, unknown>; doc: Record<string, unknown>; pdf: Buffer; docx: Buffer }>()
  const logActivity = (cid: string, qid: string, eventType: string, meta: Record<string, unknown> = {}) => {
    const arr = quotationActivity.get(qid) ?? []
    arr.unshift({
      id: `act-${qid.slice(-6)}-${arr.length + 1}`,
      company_id: cid,
      quotation_id: qid,
      event_type: eventType,
      actor_user_id: userId,
      metadata: meta,
      created_at: new Date().toISOString(),
    })
    quotationActivity.set(qid, arr)
  }

  const state: MockBackendState = {
    userId,
    email,
    fullName,
    password,
    companies: new Map(),
    memberships: [],
    customers: [],
    materialCategories: [],
    materialUnits: [],
    materials: [],
    serviceCategories: [],
    services: [],
    quotationNumberConfigs: new Map(),
    quotationSequences: new Map(),
    quotations: [],
    documentTemplates: [],
    storageObjects: new Map(),
    deletedStoragePaths: [],
    lastCompanyHeaders: [],
    failNextCompanyPatch: false,
    forceExpiredSession: false,
    aiPlatformEnabled: true,
    failNextAiPatch: false,
    failNextAiSmokeTest: false,
    aiSettingsByCompany: new Map(),
    aiUsageByCompany: new Map(),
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
        timezone: String(payload.timezone ?? 'Asia/Kolkata'),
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
          timezone: company.timezone ?? 'Asia/Kolkata',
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

    if (pathname.startsWith('/api/v1/ai/')) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      if (!membership) {
        await fulfillJson(route, 403, {
          detail: 'You do not have access to the requested company.',
        })
        return
      }
      let aiSettings = state.aiSettingsByCompany.get(companyId)
      if (!aiSettings) {
        aiSettings = {
          company_id: companyId,
          is_ai_enabled: true,
          monthly_request_limit: 500,
          monthly_token_limit: 2000000,
          max_concurrent_requests: 5,
          updated_at: '2026-12-17T00:00:00Z',
        }
        state.aiSettingsByCompany.set(companyId, aiSettings)
      }
      let aiSummary = state.aiUsageByCompany.get(companyId)
      if (!aiSummary) {
        aiSummary = {
          billing_period_start: '2026-12-01',
          requests_used: 0,
          succeeded_count: 0,
          failed_count: 0,
          active_concurrent_requests: 0,
          reserved_tokens: 0,
          input_tokens: 0,
          output_tokens: 0,
          total_tokens: 0,
          partial_usage_count: 0,
          estimated_cost_usd: null,
        }
        state.aiUsageByCompany.set(companyId, aiSummary)
      }

      if (pathname === '/api/v1/ai/status' && request.method() === 'GET') {
        const companyAvailable = state.aiPlatformEnabled && aiSettings.is_ai_enabled
        await fulfillJson(route, 200, {
          ai_enabled: state.aiPlatformEnabled,
          provider_configured: state.aiPlatformEnabled,
          available: state.aiPlatformEnabled,
          company_available: companyAvailable,
          unavailable_reason: !state.aiPlatformEnabled
            ? 'Platform AI is currently disabled by server configuration (AI_ENABLED=false).'
            : !aiSettings.is_ai_enabled
              ? 'AI features are currently paused for this company.'
              : null,
          provider: 'gemini',
          generation_model: 'gemini-4-hydrogen',
          embedding_model: 'gemini-embedding-001',
          request_timeout_seconds: 30,
          total_timeout_seconds: 90,
          max_retries: 3,
          max_input_tokens: 16384,
          max_output_tokens: 2048,
          max_response_bytes: 65536,
          settings: aiSettings,
        })
        return
      }
      if (pathname === '/api/v1/ai/usage' && request.method() === 'GET') {
        await fulfillJson(route, 200, {
          settings: aiSettings,
          summary: aiSummary,
          recent_logs: [],
        })
        return
      }
      if (pathname === '/api/v1/ai/settings' && request.method() === 'PATCH') {
        if (!['owner', 'admin'].includes(membership.role)) {
          await fulfillJson(route, 403, { detail: 'Insufficient company permissions.' })
          return
        }
        if (state.failNextAiPatch) {
          state.failNextAiPatch = false
          await fulfillJson(route, 503, { detail: 'Simulated AI settings persistence failure.' })
          return
        }
        const patch = request.postDataJSON() as Record<string, unknown>
        const updated = {
          ...aiSettings,
          is_ai_enabled:
            typeof patch.is_ai_enabled === 'boolean' ? patch.is_ai_enabled : aiSettings.is_ai_enabled,
          monthly_request_limit:
            typeof patch.monthly_request_limit === 'number'
              ? patch.monthly_request_limit
              : aiSettings.monthly_request_limit,
          monthly_token_limit: patch.clear_monthly_token_limit
            ? null
            : typeof patch.monthly_token_limit === 'number'
              ? patch.monthly_token_limit
              : aiSettings.monthly_token_limit,
          max_concurrent_requests:
            typeof patch.max_concurrent_requests === 'number'
              ? patch.max_concurrent_requests
              : aiSettings.max_concurrent_requests,
          updated_at: new Date().toISOString(),
        }
        state.aiSettingsByCompany.set(companyId, updated)
        await fulfillJson(route, 200, updated)
        return
      }
      if (pathname === '/api/v1/ai/smoke-test' && request.method() === 'POST') {
        if (!['owner', 'admin'].includes(membership.role)) {
          await fulfillJson(route, 403, { detail: 'Insufficient company permissions.' })
          return
        }
        if (state.failNextAiSmokeTest) {
          state.failNextAiSmokeTest = false
          await fulfillJson(route, 503, {
            detail: 'AI provider is temporarily unavailable. Please retry shortly.',
          })
          return
        }
        aiSummary.requests_used += 1
        aiSummary.succeeded_count += 1
        aiSummary.input_tokens += 45
        aiSummary.output_tokens += 20
        aiSummary.total_tokens += 65
        await fulfillJson(route, 200, {
          status: 'ok',
          provider: 'gemini',
          model: 'gemini-4-hydrogen',
          duration_ms: 420,
          input_tokens: 45,
          output_tokens: 20,
          total_tokens: 65,
          estimated_cost_usd: null,
          parsed: {
            status: 'ok',
            domain: 'electrical_contracting',
            echo_code: 'WQ-PING',
            schema_version: 1,
          },
        })
        return
      }
    }

    if (
      pathname === '/api/v1/historical-documents' ||
      pathname.startsWith('/api/v1/historical-documents/')
    ) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      state.lastCompanyHeaders.push(companyId)
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.user_id === state.userId && m.is_active,
      )
      if (!membership) {
        await fulfillJson(route, 403, { detail: 'Forbidden' })
        return
      }
      const key = `__hist_${companyId}`
      const storeMap = (state.aiUsageByCompany as unknown as Map<string, unknown>)
      let histDocs = storeMap.get(key) as Array<Record<string, unknown>> | undefined
      if (!histDocs) {
        histDocs = [
          {
            id: 'hdoc-1',
            company_id: companyId,
            title: 'Metro Substation 4C 16sqmm Estimate',
            original_filename: 'metro-substation.pdf',
            safe_filename: 'metro-substation.pdf',
            file_extension: 'pdf',
            mime_type: 'application/pdf',
            file_size_bytes: 18400,
            sha256_hash: 'a'.repeat(64),
            document_date: '2026-06-15',
            source_reference: 'ME-2026-14',
            external_ai_authorized: true,
            processing_status: 'completed',
            extraction_status: 'completed',
            review_status: 'unreviewed',
            indexing_status: 'completed',
            page_count: 2,
            ocr_used: false,
            ocr_status: 'not_needed',
            extraction_confidence: '0.910',
            attempt_count: 1,
            last_error_code: null,
            last_error_message: null,
            reviewed_by: null,
            reviewed_at: null,
            review_notes: null,
            is_active: true,
            version: 1,
            created_at: '2026-12-17T00:00:00Z',
            updated_at: '2026-12-17T00:00:00Z',
            _items: [
              {
                id: 'hitem-1',
                company_id: companyId,
                document_id: 'hdoc-1',
                line_index: 0,
                item_category: 'material',
                description: '4 Core 16 sq mm Armoured XLPE Cable',
                brand: 'Polycab',
                model_number: 'XLPE-4C16',
                technical_specs: '1100V copper armoured',
                normalized_spec_tokens: ['4c', '16sqmm', '4c_16sqmm'],
                quantity_normalized: '100.0000',
                unit_normalized: 'Mtr',
                unit_rate_normalized: '450.00',
                line_amount_normalized: '45000.00',
                currency_code: 'INR',
                source_locator: 'Page 1, Table 1, Row 1',
                provenance: 'deterministic',
                needs_review: false,
                missing_value_flags: [],
                is_edited: false,
              },
            ],
          },
        ]
        storeMap.set(key, histDocs)
      }

      const isAdmin = ['owner', 'admin'].includes(membership.role)
      const isReviewer = ['owner', 'admin', 'estimator'].includes(membership.role)

      if (pathname === '/api/v1/historical-documents' && request.method() === 'GET') {
        const statusParam = url.searchParams.get('status') || 'active'
        const searchQ = (url.searchParams.get('search') || '').trim().toLowerCase()
        const filtered = histDocs.filter((d) => {
          if (statusParam === 'active' && !d.is_active) return false
          if (statusParam === 'archived' && d.is_active) return false
          if (searchQ && !String(d.title).toLowerCase().includes(searchQ)) return false
          return true
        })
        await fulfillJson(route, 200, {
          items: filtered,
          total: filtered.length,
          page: 1,
          page_size: 15,
        })
        return
      }
      if (pathname === '/api/v1/historical-documents/bulk' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admins required.' })
          return
        }
        const docId = `hdoc-${histDocs.length + 1}`
        const createdDoc = {
          id: docId,
          company_id: companyId,
          title: 'Uploaded Sample Quotation',
          original_filename: 'uploaded-sample.pdf',
          safe_filename: 'uploaded-sample.pdf',
          file_extension: 'pdf',
          mime_type: 'application/pdf',
          file_size_bytes: 2048,
          sha256_hash: `${histDocs.length}`.padStart(64, 'b'),
          document_date: '2026-12-17',
          source_reference: null,
          external_ai_authorized: false,
          processing_status: 'queued',
          extraction_status: 'pending',
          review_status: 'unreviewed',
          indexing_status: 'pending',
          page_count: null,
          ocr_used: false,
          ocr_status: 'not_needed',
          extraction_confidence: null,
          attempt_count: 0,
          last_error_code: null,
          last_error_message: null,
          reviewed_by: null,
          reviewed_at: null,
          review_notes: null,
          is_active: true,
          version: 1,
          created_at: '2026-12-17T00:00:00Z',
          updated_at: '2026-12-17T00:00:00Z',
          _items: [],
        }
        histDocs.unshift(createdDoc)
        await fulfillJson(route, 200, {
          uploaded_count: 1,
          duplicate_count: 0,
          rejected_count: 0,
          results: [
            {
              filename: 'uploaded-sample.pdf',
              status: 'uploaded',
              document: createdDoc,
              job: null,
              detail: null,
              error_code: null,
            },
          ],
        })
        return
      }
      if (pathname === '/api/v1/historical-documents/search' && request.method() === 'POST') {
        const body = (request.postDataJSON() as Record<string, unknown>) ?? {}
        const q = String(body.query ?? '').toLowerCase()
        const revFilter = body.review_statuses as string[] | null | undefined
        const results: Array<Record<string, unknown>> = []
        for (const d of histDocs) {
          if (!d.is_active || d.review_status === 'rejected') continue
          if (revFilter && !revFilter.includes(String(d.review_status))) continue
          const items = (d._items as Array<Record<string, unknown>>) ?? []
          for (const it of items) {
            if (q && !String(it.description).toLowerCase().includes(q.split(' ')[0])) continue
            const isApproved = d.review_status === 'approved'
            results.push({
              chunk_id: `chunk-${it.id}`,
              document_id: d.id,
              document_title: d.title,
              document_date: d.document_date,
              currency_code: 'INR',
              source_reference: d.source_reference,
              item_id: it.id,
              chunk_type: 'material_item',
              source_locator: it.source_locator ?? 'Page 1, Table 1, Row 1',
              page_number: 1,
              section_title: 'Material',
              normalized_content: `${it.description} | Qty ${it.quantity_normalized} ${it.unit_normalized} | INR ${it.unit_rate_normalized}`,
              exact_codes: it.normalized_spec_tokens ?? [],
              review_status: d.review_status,
              is_trusted_approved: isApproved,
              unreviewed_warning: isApproved
                ? null
                : `Unreviewed historical evidence (${d.review_status}) — verify before quoting.`,
              metadata: {},
              matched_signals: ['exact_spec', 'semantic_vector'],
              vector_similarity: 0.92,
              rrf_score: 0.041,
            })
          }
        }
        await fulfillJson(route, 200, {
          query: String(body.query ?? ''),
          exact_terms: ['4c', '16sqmm'],
          semantic_search_used: Boolean(body.use_semantic ?? true),
          semantic_notice: null,
          embedding_config_version: 'gemini-embedding-001:d1536:l2:v1',
          total: results.length,
          results,
        })
        return
      }

      const parts = pathname.split('/')
      const docId = parts[4] ?? ''
      const action = parts[5] ?? ''
      const docIdx = histDocs.findIndex((d) => d.id === docId)
      if (docIdx === -1) {
        await fulfillJson(route, 404, { detail: 'Historical document not found.' })
        return
      }
      const targetDoc = histDocs[docIdx]
      if (!action && request.method() === 'GET') {
        await fulfillJson(route, 200, {
          document: targetDoc,
          latest_job: null,
          extraction: {
            document_id: targetDoc.id,
            company_id: companyId,
            extraction_method: 'deterministic',
            quotation_reference_raw: targetDoc.source_reference,
            quotation_date_raw: '15-06-2026',
            quotation_date_normalized: targetDoc.document_date,
            currency_raw: 'INR',
            currency_normalized: 'INR',
            quoted_total_raw: '45000',
            quoted_total_normalized: '45000.00',
            tax_rate_normalized: '18.00',
            commercial_terms: [],
            source_locators: {},
            extraction_warnings: [],
            financial_inconsistency_flagged: false,
          },
          items: targetDoc._items ?? [],
          chunk_count: ((targetDoc._items as Array<unknown>) ?? []).length,
        })
        return
      }
      if (action === 'file' && request.method() === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/pdf',
          body: Buffer.from('%PDF-1.4\n%%EOF\n'),
        })
        return
      }
      if (action === 'review' && request.method() === 'PUT') {
        if (!isReviewer) {
          await fulfillJson(route, 403, { detail: 'Forbidden' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        targetDoc.review_status = 'needs_correction'
        targetDoc.version = Number(targetDoc.version) + 1
        targetDoc._items = (body.items as Array<Record<string, unknown>>) ?? []
        await fulfillJson(route, 200, targetDoc)
        return
      }
      if (action === 'decision' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Forbidden' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        targetDoc.review_status = String(body.decision ?? 'approved')
        targetDoc.version = Number(targetDoc.version) + 1
        await fulfillJson(route, 200, targetDoc)
        return
      }
      if (action === 'archive' && request.method() === 'POST') {
        targetDoc.is_active = false
        targetDoc.version = Number(targetDoc.version) + 1
        await fulfillJson(route, 200, targetDoc)
        return
      }
      if (action === 'restore' && request.method() === 'POST') {
        targetDoc.is_active = true
        targetDoc.version = Number(targetDoc.version) + 1
        await fulfillJson(route, 200, targetDoc)
        return
      }
      if (!action && request.method() === 'DELETE') {
        histDocs.splice(docIdx, 1)
        await fulfillJson(route, 200, { deleted_id: docId, storage_cleaned: true })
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

    if (
      pathname === '/api/v1/materials' ||
      pathname.startsWith('/api/v1/materials/')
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
      const canManageCost = ['owner', 'admin'].includes(membership.role)
      const canEdit = ['owner', 'admin', 'estimator'].includes(membership.role)
      const serializeMaterial = (m: MockMaterial) => {
        const cat = state.materialCategories.find((c) => c.id === m.category_id)
        const unit = state.materialUnits.find((u) => u.id === m.unit_id)
        const base = {
          id: m.id,
          company_id: m.company_id,
          category_id: m.category_id,
          category_name: cat?.name ?? null,
          unit_id: m.unit_id,
          unit_name: unit?.name ?? null,
          unit_symbol: unit?.symbol ?? null,
          name: m.name,
          material_code: m.material_code,
          brand: m.brand,
          model_number: m.model_number,
          specifications: m.specifications,
          description: m.description,
          selling_price: m.selling_price,
          gst_rate: m.gst_rate,
          hsn_code: m.hsn_code,
          is_active: m.is_active,
          created_by: m.created_by,
          created_at: m.created_at,
          updated_at: m.updated_at,
        }
        return canManageCost ? { ...base, purchase_price: m.purchase_price } : base
      }

      if (pathname === '/api/v1/materials/bootstrap-defaults' && request.method() === 'POST') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const now = new Date().toISOString()
        let catAdded = 0
        for (const name of ['Cables & Wires', 'Switchgear & MCBs']) {
          if (!state.materialCategories.some((c) => c.company_id === companyId && c.name === name)) {
            categorySeq += 1
            state.materialCategories.push({
              id: `dddddddd-0000-0000-0000-${String(categorySeq).padStart(12, '0')}`,
              company_id: companyId,
              name,
              description: null,
              is_active: true,
              created_by: state.userId,
              created_at: now,
              updated_at: now,
            })
            catAdded += 1
          }
        }
        let unitAdded = 0
        for (const [name, symbol] of [
          ['Piece', 'pcs'],
          ['Meter', 'm'],
        ] as const) {
          if (!state.materialUnits.some((u) => u.company_id === companyId && u.symbol === symbol)) {
            unitSeq += 1
            state.materialUnits.push({
              id: `eeeeeeee-0000-0000-0000-${String(unitSeq).padStart(12, '0')}`,
              company_id: companyId,
              name,
              symbol,
              is_active: true,
              created_by: state.userId,
              created_at: now,
              updated_at: now,
            })
            unitAdded += 1
          }
        }
        await fulfillJson(route, 200, { categories_added: catAdded, units_added: unitAdded })
        return
      }

      if (pathname === '/api/v1/materials/categories') {
        if (request.method() === 'GET') {
          const st = url.searchParams.get('status') ?? 'active'
          const rows = state.materialCategories.filter(
            (c) =>
              c.company_id === companyId &&
              (st === 'all' || (st === 'active' ? c.is_active : !c.is_active)),
          )
          await fulfillJson(route, 200, rows)
          return
        }
        if (request.method() === 'POST') {
          if (!canEdit) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          categorySeq += 1
          const now = new Date().toISOString()
          const cat: MockMaterialCategory = {
            id: `dddddddd-0000-0000-0000-${String(categorySeq).padStart(12, '0')}`,
            company_id: companyId,
            name: String(body.name ?? '').trim(),
            description: (body.description as string | null) ?? null,
            is_active: true,
            created_by: state.userId,
            created_at: now,
            updated_at: now,
          }
          state.materialCategories.push(cat)
          await fulfillJson(route, 201, cat)
          return
        }
      }

      if (pathname.startsWith('/api/v1/materials/categories/')) {
        const parts = pathname.split('/')
        const catId = parts[5] ?? ''
        const action = parts[6] ?? ''
        const idx = state.materialCategories.findIndex(
          (c) => c.id === catId && c.company_id === companyId,
        )
        if (idx === -1) {
          await fulfillJson(route, 404, { detail: 'Category not found.' })
          return
        }
        if (!action && request.method() === 'PATCH') {
          if (!canEdit) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          state.materialCategories[idx] = {
            ...state.materialCategories[idx],
            ...body,
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.materialCategories[idx])
          return
        }
        if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
          if (!canManageCost) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          state.materialCategories[idx] = {
            ...state.materialCategories[idx],
            is_active: action === 'restore',
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.materialCategories[idx])
          return
        }
      }

      if (pathname === '/api/v1/materials/units') {
        if (request.method() === 'GET') {
          const st = url.searchParams.get('status') ?? 'active'
          const rows = state.materialUnits.filter(
            (u) =>
              u.company_id === companyId &&
              (st === 'all' || (st === 'active' ? u.is_active : !u.is_active)),
          )
          await fulfillJson(route, 200, rows)
          return
        }
        if (request.method() === 'POST') {
          if (!canEdit) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          unitSeq += 1
          const now = new Date().toISOString()
          const unit: MockMaterialUnit = {
            id: `eeeeeeee-0000-0000-0000-${String(unitSeq).padStart(12, '0')}`,
            company_id: companyId,
            name: String(body.name ?? '').trim(),
            symbol: String(body.symbol ?? '').trim(),
            is_active: true,
            created_by: state.userId,
            created_at: now,
            updated_at: now,
          }
          state.materialUnits.push(unit)
          await fulfillJson(route, 201, unit)
          return
        }
      }

      if (pathname.startsWith('/api/v1/materials/units/')) {
        const parts = pathname.split('/')
        const unitId = parts[5] ?? ''
        const action = parts[6] ?? ''
        const idx = state.materialUnits.findIndex(
          (u) => u.id === unitId && u.company_id === companyId,
        )
        if (idx === -1) {
          await fulfillJson(route, 404, { detail: 'Unit not found.' })
          return
        }
        if (!action && request.method() === 'PATCH') {
          if (!canEdit) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          state.materialUnits[idx] = {
            ...state.materialUnits[idx],
            ...body,
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.materialUnits[idx])
          return
        }
        if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
          if (!canManageCost) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          state.materialUnits[idx] = {
            ...state.materialUnits[idx],
            is_active: action === 'restore',
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.materialUnits[idx])
          return
        }
      }

      if (pathname === '/api/v1/materials/import/template' && request.method() === 'GET') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        await route.fulfill({
          status: 200,
          contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          headers: { 'Content-Disposition': 'attachment; filename="wirequote-materials-template.xlsx"' },
          body: Buffer.from('PK\x03\x04mock-template'),
        })
        return
      }

      if (pathname === '/api/v1/materials/import/preview' && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const existingMat = state.materials.find((m) => m.company_id === companyId)
        await fulfillJson(route, 200, {
          file_name: 'bulk.xlsx',
          total_rows: existingMat ? 2 : 1,
          valid_count: 1,
          error_count: 0,
          duplicate_count: existingMat ? 1 : 0,
          warnings: existingMat ? ['Duplicate rows detected; existing prices preserved.'] : [],
          rows: [
            {
              row_number: 2,
              status: 'valid',
              errors: [],
              duplicate_reason: null,
              existing_material_id: null,
              category_id: null,
              category_name: null,
              unit_id: null,
              unit_name: null,
              name: 'Imported 40A RCCB',
              material_code: 'IMP-RCCB-40',
              brand: 'Schneider',
              model_number: 'R9R40',
              specifications: '40A 30mA 4P',
              description: null,
              purchase_price: '1240.50',
              selling_price: '1650.00',
              gst_rate: '18.00',
              hsn_code: '8536',
            },
            ...(existingMat
              ? [
                  {
                    row_number: 3,
                    status: 'duplicate_existing',
                    errors: [],
                    duplicate_reason: 'Matching material already exists.',
                    existing_material_id: existingMat.id,
                    category_id: existingMat.category_id,
                    category_name: null,
                    unit_id: existingMat.unit_id,
                    unit_name: null,
                    name: existingMat.name,
                    material_code: existingMat.material_code,
                    brand: existingMat.brand,
                    model_number: existingMat.model_number,
                    specifications: null,
                    description: null,
                    purchase_price: '999.00',
                    selling_price: '999.00',
                    gst_rate: '18.00',
                    hsn_code: null,
                  },
                ]
              : []),
          ],
        })
        return
      }

      if (pathname === '/api/v1/materials/import/confirm' && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as { rows?: Array<Record<string, unknown>> }
        const incoming = body.rows ?? []
        let inserted = 0
        let skipped = 0
        for (const r of incoming) {
          const dup = state.materials.some(
            (m) =>
              m.company_id === companyId &&
              ((m.material_code && r.material_code && m.material_code === r.material_code) ||
                m.name.toLowerCase() === String(r.name ?? '').toLowerCase()),
          )
          if (dup) {
            skipped += 1
            continue
          }
          materialSeq += 1
          const now = new Date().toISOString()
          state.materials.push({
            id: `ffffffff-0000-0000-0000-${String(materialSeq).padStart(12, '0')}`,
            company_id: companyId,
            category_id: (r.category_id as string | null) ?? null,
            unit_id: (r.unit_id as string | null) ?? null,
            name: String(r.name),
            material_code: (r.material_code as string | null) ?? null,
            brand: (r.brand as string | null) ?? null,
            model_number: (r.model_number as string | null) ?? null,
            specifications: (r.specifications as string | null) ?? null,
            description: (r.description as string | null) ?? null,
            purchase_price: (r.purchase_price as string | null) ?? null,
            selling_price: String(r.selling_price ?? '0.00'),
            gst_rate: String(r.gst_rate ?? '18.00'),
            hsn_code: (r.hsn_code as string | null) ?? null,
            is_active: true,
            created_by: state.userId,
            created_at: now,
            updated_at: now,
          })
          inserted += 1
        }
        await fulfillJson(route, 200, {
          inserted_count: inserted,
          skipped_duplicate_count: skipped,
        })
        return
      }

      if (pathname === '/api/v1/materials/export' && request.method() === 'GET') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        await route.fulfill({
          status: 200,
          contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          headers: { 'Content-Disposition': 'attachment; filename="wirequote-materials-export.xlsx"' },
          body: Buffer.from('PK\x03\x04mock-export'),
        })
        return
      }

      if (pathname === '/api/v1/materials' && request.method() === 'GET') {
        const page = Math.max(1, Number(url.searchParams.get('page') ?? '1'))
        const pageSize = Math.max(1, Math.min(100, Number(url.searchParams.get('page_size') ?? '10')))
        const search = (url.searchParams.get('search') ?? '').trim().toLowerCase()
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const catFilter = url.searchParams.get('category_id') ?? ''
        const brandFilter = url.searchParams.get('brand') ?? ''
        const sortBy = url.searchParams.get('sort_by') ?? 'name'
        const sortDir = url.searchParams.get('sort_dir') ?? 'asc'

        const filtered = state.materials.filter((m) => {
          if (m.company_id !== companyId) return false
          if (statusFilter === 'active' && !m.is_active) return false
          if (statusFilter === 'archived' && m.is_active) return false
          if (catFilter && m.category_id !== catFilter) return false
          if (brandFilter && m.brand !== brandFilter) return false
          if (search) {
            const hay = [
              m.name,
              m.material_code ?? '',
              m.brand ?? '',
              m.model_number ?? '',
              m.specifications ?? '',
              m.description ?? '',
              m.hsn_code ?? '',
            ]
              .join(' ')
              .toLowerCase()
            if (!hay.includes(search)) return false
          }
          return true
        })

        filtered.sort((a, b) => {
          if (sortBy === 'selling_price') {
            const cmp = Number(a.selling_price) - Number(b.selling_price)
            return sortDir === 'asc' ? cmp : -cmp
          }
          const av = String((a as unknown as Record<string, unknown>)[sortBy] ?? '').toLowerCase()
          const bv = String((b as unknown as Record<string, unknown>)[sortBy] ?? '').toLowerCase()
          const cmp = av.localeCompare(bv) || a.id.localeCompare(b.id)
          return sortDir === 'asc' ? cmp : -cmp
        })

        const total = filtered.length
        const totalPages = total === 0 ? 0 : Math.ceil(total / pageSize)
        const start = (page - 1) * pageSize
        const brands = Array.from(
          new Set(
            state.materials
              .filter((m) => m.company_id === companyId && m.brand)
              .map((m) => String(m.brand)),
          ),
        ).sort()

        await fulfillJson(route, 200, {
          items: filtered.slice(start, start + pageSize).map(serializeMaterial),
          total,
          page,
          page_size: pageSize,
          total_pages: totalPages,
          available_brands: brands,
        })
        return
      }

      if (pathname === '/api/v1/materials' && request.method() === 'POST') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        if (!canManageCost && 'purchase_price' in body) {
          await fulfillJson(route, 403, {
            detail: 'Only company owners and admins can view or modify purchase prices.',
          })
          return
        }
        materialSeq += 1
        const now = new Date().toISOString()
        const created: MockMaterial = {
          id: `ffffffff-0000-0000-0000-${String(materialSeq).padStart(12, '0')}`,
          company_id: companyId,
          category_id: (body.category_id as string | null) ?? null,
          unit_id: (body.unit_id as string | null) ?? null,
          name: String(body.name ?? '').trim(),
          material_code: (body.material_code as string | null) ?? null,
          brand: (body.brand as string | null) ?? null,
          model_number: (body.model_number as string | null) ?? null,
          specifications: (body.specifications as string | null) ?? null,
          description: (body.description as string | null) ?? null,
          purchase_price: canManageCost ? ((body.purchase_price as string | null) ?? null) : null,
          selling_price: String(body.selling_price ?? '0.00'),
          gst_rate: String(body.gst_rate ?? '18.00'),
          hsn_code: (body.hsn_code as string | null) ?? null,
          is_active: true,
          created_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.materials.push(created)
        await fulfillJson(route, 201, serializeMaterial(created))
        return
      }

      const parts = pathname.split('/')
      const materialId = parts[4] ?? ''
      const action = parts[5] ?? ''
      const idx = state.materials.findIndex(
        (m) => m.id === materialId && m.company_id === companyId,
      )
      if (idx === -1) {
        await fulfillJson(route, 404, { detail: 'Material not found.' })
        return
      }
      if (!action && request.method() === 'GET') {
        await fulfillJson(route, 200, serializeMaterial(state.materials[idx]))
        return
      }
      if (!action && request.method() === 'PATCH') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const updates = request.postDataJSON() as Record<string, unknown>
        if (!canManageCost && 'purchase_price' in updates) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        state.materials[idx] = {
          ...state.materials[idx],
          ...updates,
          company_id: companyId,
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, serializeMaterial(state.materials[idx]))
        return
      }
      if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        state.materials[idx] = {
          ...state.materials[idx],
          is_active: action === 'restore',
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, serializeMaterial(state.materials[idx]))
        return
      }
    }

    if (
      pathname === '/api/v1/services' ||
      pathname.startsWith('/api/v1/services/')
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
      const canManageCost = ['owner', 'admin'].includes(membership.role)
      const canEdit = ['owner', 'admin', 'estimator'].includes(membership.role)
      const serializeService = (s: MockService) => {
        const cat = state.serviceCategories.find((c) => c.id === s.category_id)
        const unit = state.materialUnits.find((u) => u.id === s.unit_id)
        const base = {
          id: s.id,
          company_id: s.company_id,
          category_id: s.category_id,
          category_name: cat?.name ?? null,
          unit_id: s.unit_id,
          unit_name: unit?.name ?? null,
          unit_symbol: unit?.symbol ?? null,
          name: s.name,
          service_code: s.service_code,
          description: s.description,
          selling_price: s.selling_price,
          gst_rate: s.gst_rate,
          sac_code: s.sac_code,
          is_active: s.is_active,
          created_by: s.created_by,
          created_at: s.created_at,
          updated_at: s.updated_at,
        }
        return canManageCost ? { ...base, cost_price: s.cost_price } : base
      }

      if (pathname === '/api/v1/services/bootstrap-defaults' && request.method() === 'POST') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const now = new Date().toISOString()
        let catsAdded = 0
        let unitsAdded = 0
        for (const catName of ['Point Wiring & Cabling', 'Switchgear & DB Installation']) {
          if (!state.serviceCategories.some((c) => c.company_id === companyId && c.name.toLowerCase() === catName.toLowerCase())) {
            serviceCategorySeq += 1
            state.serviceCategories.push({
              id: `sc-${String(serviceCategorySeq).padStart(4, '0')}`,
              company_id: companyId,
              name: catName,
              description: null,
              is_active: true,
              created_by: state.userId,
              created_at: now,
              updated_at: now,
            })
            catsAdded += 1
          }
        }
        for (const [uname, sym] of [
          ['Point', 'pt'],
          ['Hour', 'hr'],
          ['Day', 'day'],
          ['Job', 'job'],
        ]) {
          if (!state.materialUnits.some((u) => u.company_id === companyId && u.symbol.toLowerCase() === sym)) {
            unitSeq += 1
            state.materialUnits.push({
              id: `un-${String(unitSeq).padStart(4, '0')}`,
              company_id: companyId,
              name: uname,
              symbol: sym,
              is_active: true,
              created_by: state.userId,
              created_at: now,
              updated_at: now,
            })
            unitsAdded += 1
          }
        }
        await fulfillJson(route, 200, { categories_added: catsAdded, units_added: unitsAdded })
        return
      }

      if (pathname === '/api/v1/services/categories' && request.method() === 'GET') {
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const rows = state.serviceCategories.filter((c) => {
          if (c.company_id !== companyId) return false
          if (statusFilter === 'active') return c.is_active
          if (statusFilter === 'archived') return !c.is_active
          return true
        })
        await fulfillJson(route, 200, rows)
        return
      }

      if (pathname === '/api/v1/services/categories' && request.method() === 'POST') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as { name: string; description?: string | null }
        serviceCategorySeq += 1
        const now = new Date().toISOString()
        const created: MockServiceCategory = {
          id: `sc-${String(serviceCategorySeq).padStart(4, '0')}`,
          company_id: companyId,
          name: body.name.trim(),
          description: body.description ?? null,
          is_active: true,
          created_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.serviceCategories.push(created)
        await fulfillJson(route, 201, created)
        return
      }

      if (pathname.startsWith('/api/v1/services/categories/')) {
        const parts = pathname.split('/')
        const catId = parts[5] ?? ''
        const action = parts[6] ?? ''
        const idx = state.serviceCategories.findIndex(
          (c) => c.id === catId && c.company_id === companyId,
        )
        if (idx === -1) {
          await fulfillJson(route, 404, { detail: 'Category not found.' })
          return
        }
        if (request.method() === 'PATCH') {
          if (!canEdit) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          state.serviceCategories[idx] = {
            ...state.serviceCategories[idx],
            ...body,
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.serviceCategories[idx])
          return
        }
        if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
          if (!canManageCost) {
            await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
            return
          }
          state.serviceCategories[idx] = {
            ...state.serviceCategories[idx],
            is_active: action === 'restore',
            updated_at: new Date().toISOString(),
          }
          await fulfillJson(route, 200, state.serviceCategories[idx])
          return
        }
      }

      if (pathname === '/api/v1/services/units' && request.method() === 'GET') {
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const rows = state.materialUnits.filter((u) => {
          if (u.company_id !== companyId) return false
          if (statusFilter === 'active') return u.is_active
          if (statusFilter === 'archived') return !u.is_active
          return true
        })
        await fulfillJson(route, 200, rows)
        return
      }

      if (pathname === '/api/v1/services/import/template' && request.method() === 'GET') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        await route.fulfill({
          status: 200,
          contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          headers: { 'Content-Disposition': 'attachment; filename="wirequote-services-template.xlsx"' },
          body: Buffer.from('PK\x03\x04mock-service-template'),
        })
        return
      }

      if (pathname === '/api/v1/services/import/preview' && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const existingSrv = state.services.find((s) => s.company_id === companyId)
        await fulfillJson(route, 200, {
          file_name: 'services-bulk.xlsx',
          total_rows: existingSrv ? 2 : 1,
          valid_count: 1,
          error_count: 0,
          duplicate_count: existingSrv ? 1 : 0,
          warnings: existingSrv ? ['Duplicate rows detected; existing rates preserved.'] : [],
          rows: [
            {
              row_number: 2,
              status: 'valid',
              errors: [],
              duplicate_reason: null,
              existing_service_id: null,
              category_id: null,
              category_name: null,
              unit_id: null,
              unit_name: null,
              name: 'Imported Earthing Pit Commissioning',
              service_code: 'IMP-SRV-01',
              description: 'Earth resistance check & certification',
              cost_price: '1200.00',
              selling_price: '1850.00',
              gst_rate: '18.00',
              sac_code: '995461',
            },
            ...(existingSrv
              ? [
                  {
                    row_number: 3,
                    status: 'duplicate_existing',
                    errors: [],
                    duplicate_reason: 'Matching service already exists.',
                    existing_service_id: existingSrv.id,
                    category_id: existingSrv.category_id,
                    category_name: null,
                    unit_id: existingSrv.unit_id,
                    unit_name: null,
                    name: existingSrv.name,
                    service_code: existingSrv.service_code,
                    description: null,
                    cost_price: '999.00',
                    selling_price: '999.00',
                    gst_rate: '18.00',
                    sac_code: null,
                  },
                ]
              : []),
          ],
        })
        return
      }

      if (pathname === '/api/v1/services/import/confirm' && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as { rows?: Array<Record<string, unknown>> }
        const incoming = body.rows ?? []
        let inserted = 0
        let skipped = 0
        for (const r of incoming) {
          const dup = state.services.some(
            (s) =>
              s.company_id === companyId &&
              ((s.service_code && r.service_code && s.service_code === r.service_code) ||
                s.name.toLowerCase() === String(r.name ?? '').toLowerCase()),
          )
          if (dup) {
            skipped += 1
            continue
          }
          serviceSeq += 1
          const now = new Date().toISOString()
          state.services.push({
            id: `eeeeeeee-0000-0000-0000-${String(serviceSeq).padStart(12, '0')}`,
            company_id: companyId,
            category_id: (r.category_id as string | null) ?? null,
            unit_id: (r.unit_id as string | null) ?? null,
            name: String(r.name),
            service_code: (r.service_code as string | null) ?? null,
            description: (r.description as string | null) ?? null,
            cost_price: (r.cost_price as string | null) ?? null,
            selling_price: String(r.selling_price ?? '0.00'),
            gst_rate: String(r.gst_rate ?? '18.00'),
            sac_code: (r.sac_code as string | null) ?? null,
            is_active: true,
            created_by: state.userId,
            created_at: now,
            updated_at: now,
          })
          inserted += 1
        }
        await fulfillJson(route, 200, {
          inserted_count: inserted,
          skipped_duplicate_count: skipped,
        })
        return
      }

      if (pathname === '/api/v1/services/export' && request.method() === 'GET') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        await route.fulfill({
          status: 200,
          contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          headers: { 'Content-Disposition': 'attachment; filename="wirequote-services-export.xlsx"' },
          body: Buffer.from('PK\x03\x04mock-service-export'),
        })
        return
      }

      if (pathname === '/api/v1/services' && request.method() === 'GET') {
        const page = Math.max(1, Number(url.searchParams.get('page') ?? '1'))
        const pageSize = Math.max(
          1,
          Math.min(100, Number(url.searchParams.get('page_size') ?? '20')),
        )
        const search = (url.searchParams.get('search') ?? '').trim().toLowerCase()
        const statusFilter = url.searchParams.get('status') ?? 'active'
        const categoryId = url.searchParams.get('category_id') ?? ''
        const sortBy = url.searchParams.get('sort_by') ?? 'name'
        const sortDir = url.searchParams.get('sort_dir') ?? 'asc'

        const filtered = state.services.filter((s) => {
          if (s.company_id !== companyId) return false
          if (statusFilter === 'active' && !s.is_active) return false
          if (statusFilter === 'archived' && s.is_active) return false
          if (categoryId && s.category_id !== categoryId) return false
          if (search) {
            const matches = [s.name, s.service_code, s.description, s.sac_code].some(
              (f) => f && f.toLowerCase().includes(search),
            )
            if (!matches) return false
          }
          return true
        })

        filtered.sort((a, b) => {
          let cmp = 0
          if (sortBy === 'selling_price') {
            cmp = Number(a.selling_price) - Number(b.selling_price)
          } else {
            const av = String((a as unknown as Record<string, unknown>)[sortBy] ?? '').toLowerCase()
            const bv = String((b as unknown as Record<string, unknown>)[sortBy] ?? '').toLowerCase()
            cmp = av.localeCompare(bv)
          }
          return sortDir === 'asc' ? cmp : -cmp
        })

        const total = filtered.length
        const totalPages = total === 0 ? 0 : Math.ceil(total / pageSize)
        const start = (page - 1) * pageSize
        await fulfillJson(route, 200, {
          items: filtered.slice(start, start + pageSize).map(serializeService),
          total,
          page,
          page_size: pageSize,
          total_pages: totalPages,
        })
        return
      }

      if (pathname === '/api/v1/services' && request.method() === 'POST') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        if (!canManageCost && 'cost_price' in body) {
          await fulfillJson(route, 403, {
            detail: 'Only company owners and admins can view or modify service internal costs.',
          })
          return
        }
        serviceSeq += 1
        const now = new Date().toISOString()
        const created: MockService = {
          id: `eeeeeeee-0000-0000-0000-${String(serviceSeq).padStart(12, '0')}`,
          company_id: companyId,
          category_id: (body.category_id as string | null) ?? null,
          unit_id: (body.unit_id as string | null) ?? null,
          name: String(body.name ?? '').trim(),
          service_code: (body.service_code as string | null) ?? null,
          description: (body.description as string | null) ?? null,
          cost_price: canManageCost ? ((body.cost_price as string | null) ?? null) : null,
          selling_price: String(body.selling_price ?? '0.00'),
          gst_rate: String(body.gst_rate ?? '18.00'),
          sac_code: (body.sac_code as string | null) ?? null,
          is_active: true,
          created_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.services.push(created)
        await fulfillJson(route, 201, serializeService(created))
        return
      }

      const parts = pathname.split('/')
      const serviceId = parts[4] ?? ''
      const action = parts[5] ?? ''
      const idx = state.services.findIndex(
        (s) => s.id === serviceId && s.company_id === companyId,
      )
      if (idx === -1) {
        await fulfillJson(route, 404, { detail: 'Service not found.' })
        return
      }
      if (!action && request.method() === 'GET') {
        await fulfillJson(route, 200, serializeService(state.services[idx]))
        return
      }
      if (!action && request.method() === 'PATCH') {
        if (!canEdit) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const updates = request.postDataJSON() as Record<string, unknown>
        if (!canManageCost && 'cost_price' in updates) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        state.services[idx] = {
          ...state.services[idx],
          ...updates,
          company_id: companyId,
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, serializeService(state.services[idx]))
        return
      }
      if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
        if (!canManageCost) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        state.services[idx] = {
          ...state.services[idx],
          is_active: action === 'restore',
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, serializeService(state.services[idx]))
        return
      }
    }

    if (
      pathname === '/api/v1/quotations' ||
      pathname.startsWith('/api/v1/quotations/')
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
      const isAdmin = ['owner', 'admin'].includes(membership.role)
      const isEditor = ['owner', 'admin', 'estimator'].includes(membership.role)

      if (pathname === '/api/v1/quotations/nl-generate' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as {
          prompt_text: string
          customer_id?: string | null
          preserve_items?: Array<Record<string, unknown>>
          clarification_answers?: Array<{
            question_id: string
            target_item_index?: number | null
            category: string
            selected_option_id?: string | null
            answer_text: string
          }>
        }
        const custList = state.customers.filter((c) => c.company_id === companyId && c.is_active)
        const selectedCust =
          (body.customer_id ? custList.find((c) => c.id === body.customer_id) : null) ??
          custList[0] ??
          null
        const mat = state.materials.find((m) => m.company_id === companyId && m.is_active) ?? null
        const srv = state.services.find((s) => s.company_id === companyId && s.is_active) ?? null

        const answeredQty = body.clarification_answers?.find((a) => a.category === 'missing_quantity')
        const preserved = body.preserve_items ?? []
        const items =
          preserved.length > 0
            ? preserved.map((p, idx) => {
                const isTarget =
                  answeredQty &&
                  (answeredQty.target_item_index === null ||
                    answeredQty.target_item_index === idx ||
                    answeredQty.target_item_index === Number(p.item_index))
                return {
                  item_index: idx,
                  source_text: String(p.source_text ?? ''),
                  section_key: (p.section_key as string | null) ?? null,
                  item_intent: p.item_type === 'service' ? 'service' : 'material',
                  item_type: String(p.item_type ?? 'custom'),
                  material_id: (p.material_id as string | null) ?? null,
                  service_id: (p.service_id as string | null) ?? null,
                  item_code: (p.item_code as string | null) ?? null,
                  name: String(p.name ?? 'Item'),
                  description: (p.description as string | null) ?? null,
                  hsn_sac_code: (p.hsn_sac_code as string | null) ?? null,
                  unit_name: String(p.unit_name ?? 'Nos'),
                  unit_symbol: (p.unit_symbol as string | null) ?? null,
                  quantity: isTarget ? answeredQty.answer_text.replace(/[^0-9.]/g, '') || '10' : ((p.quantity as string | null) ?? null),
                  unit_price: (p.unit_price as string | null) ?? null,
                  rate_source: String(p.rate_source ?? 'manual_entry'),
                  explicit_rate: null,
                  catalogue_rate: null,
                  discount_type: String(p.discount_type ?? 'none'),
                  discount_value: String(p.discount_value ?? '0.00'),
                  tax_treatment: String(p.tax_treatment ?? 'taxable'),
                  gst_rate: String(p.gst_rate ?? '18.00'),
                  match_status: 'preserved',
                  confidence_level: 'high',
                  requires_confirmation: false,
                  unit_compatibility: 'exact',
                  primary_candidate: null,
                  alternatives: [],
                  matched_specs: [],
                  conflicting_specs: [],
                  missing_fields: [],
                  warnings: [],
                  historical_evidence: [],
                  is_duplicate_of_index: null,
                }
              })
            : [
                {
                  item_index: 0,
                  source_text: '100 metres of 4 Core 16 sq mm XLPE Armoured Cable Polycab',
                  section_key: 'sec-1',
                  item_intent: 'material',
                  item_type: mat ? 'material' : 'custom',
                  material_id: mat?.id ?? null,
                  service_id: null,
                  item_code: mat?.material_code ?? null,
                  name: mat?.name ?? '4 Core 16 sq mm XLPE Armoured Cable',
                  description: mat?.description ?? null,
                  hsn_sac_code: mat?.hsn_code ?? '8544',
                  unit_name: 'Meter',
                  unit_symbol: 'Mtr',
                  quantity: '100.000',
                  unit_price: mat?.selling_price ?? '450.00',
                  rate_source: mat ? 'catalogue' : 'missing',
                  explicit_rate: null,
                  catalogue_rate: mat?.selling_price ?? null,
                  discount_type: 'none',
                  discount_value: '0.00',
                  tax_treatment: 'taxable',
                  gst_rate: mat?.gst_rate ?? '18.00',
                  match_status: mat ? 'matched' : 'unmatched',
                  confidence_level: mat ? 'high' : 'none',
                  requires_confirmation: false,
                  unit_compatibility: 'exact',
                  primary_candidate: null,
                  alternatives: [],
                  matched_specs: ['4C', '16 sq mm'],
                  conflicting_specs: [],
                  missing_fields: [],
                  warnings: [],
                  historical_evidence: [],
                  is_duplicate_of_index: null,
                },
                {
                  item_index: 1,
                  source_text: 'Cable Laying & Termination Labour',
                  section_key: 'sec-1',
                  item_intent: 'service',
                  item_type: srv ? 'service' : 'custom',
                  material_id: null,
                  service_id: srv?.id ?? null,
                  item_code: srv?.service_code ?? null,
                  name: srv?.name ?? 'Cable Laying & Termination Labour',
                  description: srv?.description ?? null,
                  hsn_sac_code: srv?.sac_code ?? '995461',
                  unit_name: 'Meter',
                  unit_symbol: 'Mtr',
                  quantity: answeredQty ? answeredQty.answer_text.replace(/[^0-9.]/g, '') || '100.000' : '100.000',
                  unit_price: srv?.selling_price ?? '125.00',
                  rate_source: srv ? 'catalogue' : 'missing',
                  explicit_rate: null,
                  catalogue_rate: srv?.selling_price ?? null,
                  discount_type: 'none',
                  discount_value: '0.00',
                  tax_treatment: 'taxable',
                  gst_rate: srv?.gst_rate ?? '18.00',
                  match_status: srv ? 'matched' : 'unmatched',
                  confidence_level: srv ? 'high' : 'none',
                  requires_confirmation: false,
                  unit_compatibility: 'exact',
                  primary_candidate: null,
                  alternatives: [],
                  matched_specs: [],
                  conflicting_specs: [],
                  missing_fields: [],
                  warnings: [],
                  historical_evidence: [],
                  is_duplicate_of_index: null,
                },
              ]

        const gross = items.reduce((acc, it) => {
          const q = Number(it.quantity ?? 0)
          const r = Number(it.unit_price ?? 0)
          return acc + q * r
        }, 0)
        const tax = gross * 0.18
        const grand = gross + tax

        await fulfillJson(route, 200, {
          company_id: companyId,
          extraction_mode: 'deterministic_fallback',
          detected_languages: ['en'],
          ai_requests_made: 0,
          ai_total_tokens: 0,
          ai_notice: null,
          historical_context_used: true,
          customer_resolution: {
            mentioned_name: selectedCust?.name ?? null,
            status: selectedCust ? 'resolved' : 'not_mentioned',
            selected_customer: selectedCust
              ? {
                  id: selectedCust.id,
                  name: selectedCust.name,
                  business_name: selectedCust.business_name,
                  city: selectedCust.city,
                  state: selectedCust.state,
                  score: 0.98,
                }
              : null,
            candidates: [],
          },
          commercial_terms: {
            quotation_title: 'Main LT Cable & DB Upgrade',
            project_name: 'Industrial Block A',
            place_of_supply_state: selectedCust?.state ?? 'Maharashtra',
            gst_pricing_mode: 'exclusive',
            tax_mode: 'auto',
            quote_discount_type: 'none',
            quote_discount_value: '0.00',
            requested_advance_type: 'percentage',
            requested_advance_value: '40.00',
            payment_terms: '40% advance, balance on delivery',
            validity_days: 30,
            customer_notes: 'GST extra as applicable.',
            conflicting_instructions: [],
          },
          sections: [
            {
              client_key: 'sec-1',
              title: 'Cable Supply & Laying',
              description: null,
              sort_order: 0,
            },
          ],
          items,
          clarifications: [],
          historical_work_suggestions: [
            {
              document_id: '99999999-9999-4999-8999-000000000001',
              document_title: 'Past LT Upgrade Reference',
              source_reference: 'REF-HIST-01',
              source_locator: 'Page 1, Item 3',
              suggested_scope: 'Include cable gland termination & insulation resistance testing checklist',
              review_status: 'approved',
            },
          ],
          financial_preview: {
            calculable_items_count: items.length,
            incomplete_items_count: 0,
            subtotal_gross: gross.toFixed(2),
            item_discount_total: '0.00',
            quote_discount_amount: '0.00',
            taxable_amount: gross.toFixed(2),
            cgst_amount: (tax / 2).toFixed(2),
            sgst_amount: (tax / 2).toFixed(2),
            igst_amount: '0.00',
            tax_amount: tax.toFixed(2),
            grand_total: grand.toFixed(2),
            requested_advance_amount: (grand * 0.4).toFixed(2),
            amount_in_words: `INR ${grand.toFixed(2)}`,
          },
          warnings: [],
          ready_to_create_draft: Boolean(selectedCust),
          latency_ms: 12.4,
        })
        return
      }

      const getNumCfg = (): MockQuotationNumberConfig =>
        state.quotationNumberConfigs.get(companyId) ?? {
          company_id: companyId,
          prefix: company.quote_prefix || 'WQ-',
          separator: '-',
          use_financial_year: true,
          financial_year_format: 'YY-YY',
          sequence_padding: 4,
          starting_number: 1,
        }

      const computeMockCalc = (body: Record<string, unknown>) => {
        const pricingMode = (body.gst_pricing_mode as 'exclusive' | 'inclusive') ?? 'exclusive'
        const taxMode = (body.tax_mode as 'auto' | 'cgst_sgst' | 'igst') ?? 'auto'
        const cState = String(body.company_state ?? '').trim().toLowerCase()
        const pState = String(body.place_of_supply_state ?? '').trim().toLowerCase()
        const resolvedSupply: 'cgst_sgst' | 'igst' | 'unassigned' =
          taxMode === 'cgst_sgst'
            ? 'cgst_sgst'
            : taxMode === 'igst'
              ? 'igst'
              : cState && pState
                ? cState === pState
                  ? 'cgst_sgst'
                  : 'igst'
                : 'unassigned'

        const rawItems = (body.items as Array<Record<string, unknown>>) ?? []
        const preLines = rawItems.map((it) => {
          const qty = Number(it.quantity ?? 0)
          const price = Number(it.unit_price ?? 0)
          const dType = String(it.discount_type ?? 'none')
          const dVal = Number(it.discount_value ?? 0)
          const gst = it.tax_treatment === 'taxable' ? Number(it.gst_rate ?? 0) : 0
          const ext = Math.round(qty * price * 100) / 100
          const disc =
            dType === 'percentage'
              ? Math.round(ext * (dVal / 100) * 100) / 100
              : dType === 'fixed'
                ? Math.min(ext, Math.round(dVal * 100) / 100)
                : 0
          const netRaw = ext - disc
          if (pricingMode === 'inclusive' && gst > 0) {
            const div = 1 + gst / 100
            const grossEx = Math.round((ext / div) * 100) / 100
            const netEx = Math.round((netRaw / div) * 100) / 100
            return { gross: grossEx, disc: grossEx - netEx, net: netEx, gst, treatment: it.tax_treatment }
          }
          return { gross: ext, disc, net: netRaw, gst, treatment: it.tax_treatment }
        })

        const grossSub = preLines.reduce((a, l) => a + l.gross, 0)
        const itemDisc = preLines.reduce((a, l) => a + l.disc, 0)
        const netSub = preLines.reduce((a, l) => a + l.net, 0)
        const qdType = String(body.discount_type ?? 'none')
        const qdVal = Number(body.discount_value ?? 0)
        const quoteDisc =
          qdType === 'percentage'
            ? Math.round(netSub * (qdVal / 100) * 100) / 100
            : qdType === 'fixed'
              ? Math.min(netSub, Math.round(qdVal * 100) / 100)
              : 0

        const itemsOut = preLines.map((l) => {
          const qShare =
            netSub > 0 ? Math.round((quoteDisc * (l.net / netSub)) * 100) / 100 : 0
          const taxable = Math.max(0, Math.round((l.net - qShare) * 100) / 100)
          const tax =
            l.treatment === 'taxable'
              ? Math.round(taxable * (l.gst / 100) * 100) / 100
              : 0
          return {
            line_gross: l.gross.toFixed(2),
            line_item_discount: l.disc.toFixed(2),
            line_net_amount: l.net.toFixed(2),
            line_quote_discount: qShare.toFixed(2),
            line_taxable_amount: taxable.toFixed(2),
            line_tax_amount: tax.toFixed(2),
            line_total: (taxable + tax).toFixed(2),
          }
        })
        const taxableTotal = itemsOut.reduce((a, l) => a + Number(l.line_taxable_amount), 0)
        const taxTotal = itemsOut.reduce((a, l) => a + Number(l.line_tax_amount), 0)
        const cgst =
          resolvedSupply === 'cgst_sgst' ? Math.round((taxTotal / 2) * 100) / 100 : 0
        const sgst = resolvedSupply === 'cgst_sgst' ? taxTotal - cgst : 0
        const igst = resolvedSupply === 'igst' ? taxTotal : 0
        const grandTotal = taxableTotal + taxTotal
        const advType = (body.requested_advance_type as 'none' | 'percentage' | 'fixed') ?? 'none'
        const advVal = Number(body.requested_advance_value ?? 0)
        const advAmt =
          advType === 'percentage'
            ? Math.round(grandTotal * (advVal / 100) * 100) / 100
            : advType === 'fixed'
              ? Math.min(grandTotal, Math.round(advVal * 100) / 100)
              : 0
        return {
          gst_pricing_mode: pricingMode,
          tax_mode: taxMode,
          resolved_tax_supply: resolvedSupply,
          discount_type: qdType as 'none' | 'percentage' | 'fixed',
          discount_value: qdVal.toFixed(2),
          requested_advance_type: advType,
          requested_advance_value: advVal.toFixed(2),
          requested_advance_amount: advAmt.toFixed(2),
          gross_subtotal: grossSub.toFixed(2),
          item_discount_total: itemDisc.toFixed(2),
          net_before_quote_discount: netSub.toFixed(2),
          quote_discount_amount: quoteDisc.toFixed(2),
          taxable_amount: taxableTotal.toFixed(2),
          tax_amount: taxTotal.toFixed(2),
          cgst_amount: cgst.toFixed(2),
          sgst_amount: sgst.toFixed(2),
          igst_amount: igst.toFixed(2),
          grand_total: grandTotal.toFixed(2),
          items: itemsOut,
        }
      }

      if (pathname === '/api/v1/quotations/dashboard-metrics' && request.method() === 'GET') {
        const companyQuotes = state.quotations.filter(
          (q) => q.company_id === companyId && q.is_active && q.status !== 'superseded',
        )
        const ccy = company.currency_code || 'INR'
        const quoted = companyQuotes.filter((q) => ['sent', 'accepted', 'rejected', 'expired'].includes(q.status))
        const accepted = companyQuotes.filter((q) => q.status === 'accepted')
        const drafts = companyQuotes.filter((q) => q.status === 'draft')
        const sent = companyQuotes.filter((q) => q.status === 'sent')
        const sumField = (arr: MockQuotation[], f: 'grand_total' | 'total_received' | 'outstanding_balance') =>
          arr.reduce((acc, q) => acc + Number(q[f] ?? 0), 0).toFixed(2)
        await fulfillJson(route, 200, {
          business_date: new Date().toISOString().slice(0, 10),
          counts: {
            total_quotations: companyQuotes.length,
            draft_count: drafts.length,
            sent_count: sent.length,
            accepted_count: accepted.length,
            rejected_count: companyQuotes.filter((q) => q.status === 'rejected').length,
            expired_count: companyQuotes.filter((q) => q.status === 'expired').length,
            overdue_sent_count: 0,
            superseded_count: state.quotations.filter((q) => q.company_id === companyId && q.status === 'superseded').length,
            archived_count: state.quotations.filter((q) => q.company_id === companyId && !q.is_active).length,
            acceptance_rate_pct: quoted.length > 0 ? ((accepted.length / quoted.length) * 100).toFixed(1) : null,
          },
          currency_metrics: companyQuotes.length > 0
            ? [
                {
                  currency_code: ccy,
                  quoted_count: quoted.length,
                  quoted_value: sumField(quoted, 'grand_total'),
                  draft_value: sumField(drafts, 'grand_total'),
                  accepted_count: accepted.length,
                  accepted_value: sumField(accepted, 'grand_total'),
                  total_received: sumField(companyQuotes, 'total_received'),
                  outstanding_balance: sumField([...sent, ...accepted], 'outstanding_balance'),
                },
              ]
            : [],
          monthly_trends: [],
          recent_quotations: companyQuotes.slice(0, 5).map((q) => ({
            id: q.id,
            quotation_number: q.quotation_number,
            revision_number: q.revision_number,
            title: q.title,
            customer_name: q.customer_name_snapshot,
            status: q.status,
            quotation_date: q.quotation_date,
            validity_date: q.validity_date,
            currency_code: q.currency_code,
            grand_total: q.grand_total,
            total_received: q.total_received,
            outstanding_balance: q.outstanding_balance,
          })),
          recent_activity: [],
        })
        return
      }

      if (pathname === '/api/v1/quotations/numbering') {
        if (request.method() === 'GET') {
          const cfg = getNumCfg()
          const seqKey = `${companyId}:FY`
          const nextSeq = Math.max((state.quotationSequences.get(seqKey) ?? 0) + 1, cfg.starting_number)
          const fyPart = cfg.use_financial_year ? `26-27${cfg.separator || '-'}` : ''
          await fulfillJson(route, 200, {
            ...cfg,
            next_sequence_number: nextSeq,
            next_number_preview: `${cfg.prefix}${fyPart}${String(nextSeq).padStart(cfg.sequence_padding, '0')}`,
          })
          return
        }
        if (request.method() === 'PATCH') {
          if (!isAdmin) {
            await fulfillJson(route, 403, { detail: 'Admin required.' })
            return
          }
          const body = request.postDataJSON() as Record<string, unknown>
          const updated: MockQuotationNumberConfig = {
            company_id: companyId,
            prefix: String(body.prefix ?? 'WQ-'),
            separator: String(body.separator ?? '-'),
            use_financial_year: Boolean(body.use_financial_year ?? true),
            financial_year_format: (body.financial_year_format as 'YY-YY' | 'YYYY-YY') ?? 'YY-YY',
            sequence_padding: Number(body.sequence_padding ?? 4),
            starting_number: Number(body.starting_number ?? 1),
          }
          state.quotationNumberConfigs.set(companyId, updated)
          const seqKey = `${companyId}:FY`
          const nextSeq = Math.max((state.quotationSequences.get(seqKey) ?? 0) + 1, updated.starting_number)
          const fyPart = updated.use_financial_year ? `26-27${updated.separator || '-'}` : ''
          await fulfillJson(route, 200, {
            ...updated,
            next_sequence_number: nextSeq,
            next_number_preview: `${updated.prefix}${fyPart}${String(nextSeq).padStart(updated.sequence_padding, '0')}`,
          })
          return
        }
      }

      if (pathname === '/api/v1/quotations/calculate' && request.method() === 'POST') {
        const body = request.postDataJSON() as Record<string, unknown>
        await fulfillJson(route, 200, computeMockCalc(body))
        return
      }

      if (pathname === '/api/v1/quotations' && request.method() === 'GET') {
        const st = url.searchParams.get('status') ?? 'active'
        const qSt = url.searchParams.get('quote_status') ?? ''
        const revScope = url.searchParams.get('revision_scope') ?? 'all'
        const search = (url.searchParams.get('search') ?? '').trim().toLowerCase()
        const filtered = state.quotations.filter((q) => {
          if (q.company_id !== companyId) return false
          if (st === 'active' && !q.is_active) return false
          if (st === 'archived' && q.is_active) return false
          if (qSt && q.status !== qSt) return false
          if (revScope === 'latest_only' && !q.is_latest_revision) return false
          if (search) {
            const hay = `${q.quotation_number} ${q.title} ${q.customer_name_snapshot}`.toLowerCase()
            if (!hay.includes(search)) return false
          }
          return true
        })
        await fulfillJson(route, 200, {
          items: filtered,
          total: filtered.length,
          page: 1,
          page_size: 10,
          total_pages: 1,
        })
        return
      }

      if (pathname === '/api/v1/quotations' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        const cust = state.customers.find(
          (c) => c.id === body.customer_id && c.company_id === companyId,
        )
        if (!cust) {
          await fulfillJson(route, 422, { detail: 'Customer not in company.' })
          return
        }
        const cfg = getNumCfg()
        const seqKey = `${companyId}:FY`
        const seqNum = Math.max((state.quotationSequences.get(seqKey) ?? 0) + 1, cfg.starting_number)
        state.quotationSequences.set(seqKey, seqNum)
        const fyPart = cfg.use_financial_year ? `26-27${cfg.separator || '-'}` : ''
        const quoteNumber = `${cfg.prefix}${fyPart}${String(seqNum).padStart(cfg.sequence_padding, '0')}`
        quotationSeq += 1
        const qid = `ffffffff-0000-0000-0000-${String(quotationSeq).padStart(12, '0')}`
        const calc = computeMockCalc(body)
        const now = new Date().toISOString()
        const sectionsIn = ((body.sections as Array<Record<string, unknown>>) ?? []).map((s, idx) => ({
          id: (s.id as string | null) ?? `sec-${quotationSeq}-${idx}`,
          company_id: companyId,
          quotation_id: qid,
          title: String(s.title ?? ''),
          description: (s.description as string | null) ?? null,
          sort_order: idx,
        }))
        const itemsIn = ((body.items as Array<Record<string, unknown>>) ?? []).map((it, idx) => ({
          id: `qit-${quotationSeq}-${idx}`,
          company_id: companyId,
          quotation_id: qid,
          section_id: (it.section_id as string | null) ?? null,
          ...it,
          ...calc.items[idx],
          sort_order: idx,
        }))
        const created: MockQuotation = {
          id: qid,
          company_id: companyId,
          customer_id: cust.id,
          quotation_number: quoteNumber,
          financial_year: cfg.use_financial_year ? '26-27' : null,
          sequence_number: seqNum,
          status: 'draft',
          version: 1,
          revision_number: 1,
          root_quotation_id: qid,
          parent_quotation_id: null,
          superseded_by_quotation_id: null,
          is_latest_revision: true,
          is_finalized: false,
          finalized_at: null,
          title: String(body.title ?? ''),
          project_name: (body.project_name as string | null) ?? null,
          reference_number: (body.reference_number as string | null) ?? null,
          quotation_date: String(body.quotation_date ?? '2026-12-14'),
          validity_date: (body.validity_date as string | null) ?? null,
          currency_code: company.currency_code,
          customer_type_snapshot: cust.customer_type,
          customer_name_snapshot: cust.name,
          customer_business_name_snapshot: cust.business_name,
          customer_state_snapshot: cust.state,
          company_state: (body.company_state as string | null) ?? null,
          place_of_supply_state: (body.place_of_supply_state as string | null) ?? cust.state,
          ...calc,
          total_received: '0.00',
          outstanding_balance: calc.grand_total,
          payment_terms: (body.payment_terms as string | null) ?? null,
          terms_and_conditions: (body.terms_and_conditions as string | null) ?? company.terms_and_conditions,
          customer_notes: (body.customer_notes as string | null) ?? null,
          internal_notes: isEditor ? ((body.internal_notes as string | null) ?? null) : null,
          sections: sectionsIn,
          items: itemsIn,
          is_active: true,
          created_by: state.userId,
          updated_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.quotations.push(created)
        logActivity(companyId, qid, 'quotation_created')
        const resp = isEditor ? created : { ...created, internal_notes: undefined }
        await fulfillJson(route, 201, resp)
        return
      }

      const parts = pathname.split('/')
      const quoteId = parts[4] ?? ''
      const action = parts[5] ?? ''
      const idx = state.quotations.findIndex(
        (q) => q.id === quoteId && q.company_id === companyId,
      )
      if (idx === -1) {
        await fulfillJson(route, 404, { detail: 'Quotation not found.' })
        return
      }
      if (!action && request.method() === 'GET') {
        const q = state.quotations[idx]
        const copy = { ...q }
        if (!isEditor) {
          delete (copy as Partial<MockQuotation>).internal_notes
        }
        await fulfillJson(route, 200, copy)
        return
      }
      if (!action && (request.method() === 'PUT' || request.method() === 'PATCH')) {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const body = request.postDataJSON() as Record<string, unknown>
        if (state.quotations[idx].is_finalized || state.quotations[idx].status !== 'draft') {
          await fulfillJson(route, 409, { detail: 'Issued quotations are immutable.' })
          return
        }
        if (Number(body.expected_version) !== state.quotations[idx].version) {
          await fulfillJson(route, 409, {
            detail: 'This quotation was modified by another session. Reload before saving.',
          })
          return
        }
        const calc = computeMockCalc(body)
        state.quotations[idx] = {
          ...state.quotations[idx],
          version: state.quotations[idx].version + 1,
          title: String(body.title ?? state.quotations[idx].title),
          project_name: (body.project_name as string | null) ?? null,
          company_state: (body.company_state as string | null) ?? null,
          place_of_supply_state: (body.place_of_supply_state as string | null) ?? null,
          ...calc,
          outstanding_balance: (Number(calc.grand_total) - Number(state.quotations[idx].total_received)).toFixed(2),
          internal_notes: (body.internal_notes as string | null) ?? null,
          items: ((body.items as Array<Record<string, unknown>>) ?? []).map((it, i) => ({
            id: `qit-${idx}-${i}`,
            company_id: companyId,
            quotation_id: quoteId,
            ...it,
            ...calc.items[i],
            sort_order: i,
          })),
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, state.quotations[idx])
        return
      }
      if ((action === 'archive' || action === 'restore') && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        state.quotations[idx].is_active = action === 'restore'
        await fulfillJson(route, 200, state.quotations[idx])
        return
      }

      const ensureCompanyTemplates = (cid: string) => {
        const existing = state.documentTemplates.filter((t) => t.company_id === cid)
        if (existing.length > 0) return existing
        const now = new Date().toISOString()
        const starters: Array<[string, 'classic_contractor' | 'modern_professional' | 'detailed_boq', boolean, string, string, string]> = [
          ['Classic Contractor', 'classic_contractor', true, 'QUOTATION', '#1E293B', '#B45309'],
          ['Modern Professional', 'modern_professional', false, 'COMMERCIAL QUOTATION', '#0F172A', '#0284C7'],
          ['Detailed BOQ', 'detailed_boq', false, 'BILL OF QUANTITIES & QUOTATION', '#1E293B', '#047857'],
        ]
        for (const [tIdx, [name, layout_key, is_default, document_title, primary_color, accent_color]] of starters.entries()) {
          state.documentTemplates.push({
            id: `99999999-0000-0000-${cid.slice(0, 4)}-${String(tIdx + 1).padStart(12, '0')}`,
            company_id: cid,
            name,
            layout_key,
            description: `${name} layout`,
            is_default,
            is_active: true,
            template_version: 1,
            document_title,
            paper_size: 'A4',
            primary_color,
            accent_color,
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
            show_customer_signature: layout_key === 'classic_contractor',
            customer_signatory_label:
              layout_key === 'classic_contractor'
                ? 'Customer Signature'
                : 'Customer Acceptance / Signature',
            show_company_address: true,
            show_company_gstin: true,
            show_company_contact: true,
            show_hsn_sac: layout_key !== 'classic_contractor',
            show_item_code: layout_key !== 'classic_contractor',
            show_item_description: true,
            show_discount_column: layout_key !== 'classic_contractor',
            show_gst_column: layout_key !== 'classic_contractor',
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
            created_by: state.userId,
            updated_by: state.userId,
            created_at: now,
            updated_at: now,
          })
        }
        return state.documentTemplates.filter((t) => t.company_id === cid)
      }

      if (action === 'template' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required.' })
          return
        }
        const body = request.postDataJSON() as { template_id?: string; expected_version?: number | null }
        if (
          body.expected_version === undefined ||
          body.expected_version === null ||
          !Number.isInteger(Number(body.expected_version)) ||
          Number(body.expected_version) < 1
        ) {
          await fulfillJson(route, 422, {
            detail: 'expected_version is required to assign a quotation template.',
          })
          return
        }
        if (Number(body.expected_version) !== state.quotations[idx].version) {
          await fulfillJson(route, 409, {
            detail: 'This quotation was modified by another session. Reload before saving.',
          })
          return
        }
        const cidTemplates = ensureCompanyTemplates(companyId)
        const foundTpl = cidTemplates.find((t) => t.id === body.template_id && t.is_active)
        if (!foundTpl) {
          await fulfillJson(route, 404, { detail: 'Template not found.' })
          return
        }
        state.quotations[idx].template_id = foundTpl.id
        state.quotations[idx].version += 1
        await fulfillJson(route, 200, state.quotations[idx])
        return
      }

      if (action === 'finalize' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required.' })
          return
        }
        const q = state.quotations[idx]
        const cidTemplates = ensureCompanyTemplates(companyId)
        const tpl = cidTemplates.find((t) => t.id === q.template_id) ?? cidTemplates[0]
        q.status = 'sent'
        q.is_finalized = true
        q.finalized_at = new Date().toISOString()
        q.version += 1
        const snapDoc = {
          quotation_id: q.id,
          quotation_number: q.quotation_number,
          financial_year: q.financial_year,
          status: 'sent',
          is_active: q.is_active,
          is_draft: false,
          is_finalized: true,
          finalized_at: q.finalized_at,
          document_mode: 'finalized_snapshot',
          version: q.version,
          revision_number: q.revision_number,
          title: q.title,
          project_name: q.project_name,
          reference_number: q.reference_number,
          quotation_date: q.quotation_date,
          validity_date: q.validity_date,
          currency_code: q.currency_code,
          company_state: q.company_state,
          place_of_supply_state: q.place_of_supply_state,
          gst_pricing_mode: q.gst_pricing_mode,
          tax_mode: q.tax_mode,
          resolved_tax_supply: q.resolved_tax_supply,
          discount_type: q.discount_type,
          discount_value: q.discount_value,
          gross_subtotal: q.gross_subtotal,
          item_discount_total: q.item_discount_total,
          net_before_quote_discount: q.net_before_quote_discount,
          quote_discount_amount: q.quote_discount_amount,
          taxable_amount: q.taxable_amount,
          tax_amount: q.tax_amount,
          cgst_amount: q.cgst_amount,
          sgst_amount: q.sgst_amount,
          igst_amount: q.igst_amount,
          grand_total: q.grand_total,
          requested_advance_type: q.requested_advance_type,
          requested_advance_value: q.requested_advance_value,
          requested_advance_amount: q.requested_advance_amount,
          total_received: q.total_received,
          outstanding_balance: q.outstanding_balance,
          amount_in_words: `Rupees ${q.grand_total} Only`,
          payment_terms: q.payment_terms,
          terms_and_conditions: q.terms_and_conditions,
          customer_notes: q.customer_notes,
          non_invoice_notice: 'This document is a Commercial Quotation and not a Tax Invoice.',
          company: { ...company },
          customer: { id: q.customer_id, customer_type: q.customer_type_snapshot, name: q.customer_name_snapshot, business_name: q.customer_business_name_snapshot },
          sections: q.sections,
          items: q.items.map((it, i) => ({ serial_number: i + 1, ...it })),
          template: tpl,
        }
        const pdf = Buffer.from(`%PDF-1.4\n% FROZEN ${q.quotation_number} ${company.name} ${q.grand_total}\n%%EOF\n`, 'utf-8')
        const docx = Buffer.from(`PK\x03\x04FROZEN ${q.quotation_number} ${company.name}`, 'utf-8')
        quotationSnapshots.set(q.id, {
          summary: {
            id: `snap-${q.id}`,
            quotation_id: q.id,
            quotation_version: q.version,
            revision_number: q.revision_number,
            quotation_number: q.quotation_number,
            document_generator_version: '3.6.0',
            pdf_sha256: 'a'.repeat(64),
            pdf_size_bytes: pdf.length,
            docx_sha256: 'b'.repeat(64),
            docx_size_bytes: docx.length,
            finalized_at: q.finalized_at,
            finalized_by: userId,
          },
          doc: snapDoc,
          pdf,
          docx,
        })
        logActivity(companyId, q.id, 'quotation_finalized')
        logActivity(companyId, q.id, 'quotation_sent')
        await fulfillJson(route, 200, q)
        return
      }

      if (action === 'transition' && request.method() === 'POST') {
        const body = request.postDataJSON() as { target_status: string }
        if (['accepted', 'rejected'].includes(body.target_status) && !isAdmin) {
          await fulfillJson(route, 403, { detail: 'Only owners/admins may accept or reject.' })
          return
        }
        const q = state.quotations[idx]
        q.status = body.target_status
        q.version += 1
        logActivity(companyId, q.id, `quotation_${body.target_status}`)
        await fulfillJson(route, 200, q)
        return
      }

      if (action === 'revisions' && request.method() === 'GET') {
        const q = state.quotations[idx]
        const family = state.quotations
          .filter((r) => r.company_id === companyId && r.root_quotation_id === q.root_quotation_id)
          .sort((a, b) => b.revision_number - a.revision_number)
        await fulfillJson(route, 200, { root_quotation_id: q.root_quotation_id, items: family })
        return
      }

      if (action === 'revisions' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required.' })
          return
        }
        const src = state.quotations[idx]
        const nextRev = src.revision_number + 1
        const baseNum = src.quotation_number.split('-R')[0]
        src.is_latest_revision = false
        if (src.status !== 'accepted') {
          src.status = 'superseded'
        }
        src.version += 1
        quotationSeq += 1
        const revId = `ffffffff-0000-0000-0000-${String(quotationSeq).padStart(12, '0')}`
        const revQuote: MockQuotation = {
          ...src,
          id: revId,
          quotation_number: `${baseNum}-R${nextRev}`,
          status: 'draft',
          version: 1,
          revision_number: nextRev,
          parent_quotation_id: src.id,
          superseded_by_quotation_id: null,
          is_latest_revision: true,
          is_finalized: false,
          finalized_at: null,
          total_received: '0.00',
          outstanding_balance: src.grand_total,
          updated_at: new Date().toISOString(),
        }
        state.quotations.push(revQuote)
        logActivity(companyId, revId, 'revision_created')
        await fulfillJson(route, 201, revQuote)
        return
      }

      if (action === 'duplicate' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required.' })
          return
        }
        const src = state.quotations[idx]
        const body = request.postDataJSON() as Record<string, unknown>
        const cfg = getNumCfg()
        const seqKey = `${companyId}:FY`
        const seqNum = Math.max((state.quotationSequences.get(seqKey) ?? 0) + 1, cfg.starting_number)
        state.quotationSequences.set(seqKey, seqNum)
        const fyPart = cfg.use_financial_year ? `26-27${cfg.separator || '-'}` : ''
        const qnum = `${cfg.prefix}${fyPart}${String(seqNum).padStart(cfg.sequence_padding, '0')}`
        quotationSeq += 1
        const dupId = `ffffffff-0000-0000-0000-${String(quotationSeq).padStart(12, '0')}`
        const dup: MockQuotation = {
          ...src,
          id: dupId,
          quotation_number: qnum,
          sequence_number: seqNum,
          title: String(body.title || `${src.title} (Copy)`),
          status: 'draft',
          version: 1,
          revision_number: 1,
          root_quotation_id: dupId,
          parent_quotation_id: null,
          superseded_by_quotation_id: null,
          is_latest_revision: true,
          is_finalized: false,
          finalized_at: null,
          total_received: '0.00',
          outstanding_balance: src.grand_total,
          updated_at: new Date().toISOString(),
        }
        state.quotations.push(dup)
        logActivity(companyId, dupId, 'quotation_created')
        logActivity(companyId, dupId, 'quotation_duplicated')
        await fulfillJson(route, 201, dup)
        return
      }

      if (action === 'payments' && parts[7] === 'reverse' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        const pid = parts[6]
        const q = state.quotations[idx]
        const list = quotationPayments.get(q.id) ?? []
        const target = list.find((p) => p.id === pid && p.entry_type === 'payment')
        if (!target) {
          await fulfillJson(route, 404, { detail: 'Payment not found.' })
          return
        }
        const amt = Number(target.amount)
        q.total_received = Math.max(0, Number(q.total_received) - amt).toFixed(2)
        q.outstanding_balance = (Number(q.grand_total) - Number(q.total_received)).toFixed(2)
        paymentSeq += 1
        const revId = `pay-${paymentSeq}`
        list.unshift({
          id: revId,
          company_id: companyId,
          quotation_id: q.id,
          entry_type: 'reversal',
          reversed_payment_id: pid,
          amount: amt.toFixed(2),
          payment_date: new Date().toISOString().slice(0, 10),
          payment_category: target.payment_category,
          payment_method: target.payment_method,
          reference_number: null,
          notes: 'Reversed',
          recorded_by: userId,
          created_at: new Date().toISOString(),
        })
        quotationPayments.set(q.id, list)
        logActivity(companyId, q.id, 'payment_reversed')
        await fulfillJson(route, 201, {
          quotation_id: q.id,
          reversal_id: revId,
          reversed_payment_id: pid,
          total_received: q.total_received,
          outstanding_balance: q.outstanding_balance,
          idempotent_replay: false,
        })
        return
      }

      if (action === 'payments' && request.method() === 'GET') {
        const q = state.quotations[idx]
        const list = quotationPayments.get(q.id) ?? []
        const safe = isEditor ? list : list.map(({ notes: _n, ...rest }) => rest)
        await fulfillJson(route, 200, {
          quotation_id: q.id,
          grand_total: q.grand_total,
          requested_advance_amount: q.requested_advance_amount,
          total_received: q.total_received,
          outstanding_balance: q.outstanding_balance,
          items: safe,
        })
        return
      }

      if (action === 'payments' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        const q = state.quotations[idx]
        const body = request.postDataJSON() as Record<string, unknown>
        const amt = Number(body.amount ?? 0)
        if (amt > Number(q.outstanding_balance)) {
          await fulfillJson(route, 422, { detail: 'Payment exceeds outstanding balance.' })
          return
        }
        q.total_received = (Number(q.total_received) + amt).toFixed(2)
        q.outstanding_balance = (Number(q.grand_total) - Number(q.total_received)).toFixed(2)
        paymentSeq += 1
        const pid = `pay-${paymentSeq}`
        const list = quotationPayments.get(q.id) ?? []
        list.unshift({
          id: pid,
          company_id: companyId,
          quotation_id: q.id,
          entry_type: 'payment',
          reversed_payment_id: null,
          amount: amt.toFixed(2),
          payment_date: String(body.payment_date || new Date().toISOString().slice(0, 10)),
          payment_category: String(body.payment_category || 'advance'),
          payment_method: String(body.payment_method || 'bank_transfer'),
          reference_number: (body.reference_number as string | null) ?? null,
          notes: (body.notes as string | null) ?? null,
          recorded_by: userId,
          created_at: new Date().toISOString(),
        })
        quotationPayments.set(q.id, list)
        logActivity(companyId, q.id, 'payment_recorded')
        await fulfillJson(route, 201, {
          quotation_id: q.id,
          payment_id: pid,
          total_received: q.total_received,
          outstanding_balance: q.outstanding_balance,
          idempotent_replay: false,
        })
        return
      }

      if (action === 'activity' && request.method() === 'GET') {
        const list = quotationActivity.get(state.quotations[idx].id) ?? []
        await fulfillJson(route, 200, { items: list, total: list.length })
        return
      }

      if (action === 'snapshot' && request.method() === 'GET') {
        const snap = quotationSnapshots.get(state.quotations[idx].id)
        if (!snap) {
          await fulfillJson(route, 404, { detail: 'Snapshot not found.' })
          return
        }
        await fulfillJson(route, 200, snap.summary)
        return
      }

      if (action === 'documents' && parts[6] === 'balance-summary' && request.method() === 'GET') {
        const subFmt = parts[7] ?? ''
        const q = state.quotations[idx]
        const cidTemplates = ensureCompanyTemplates(companyId)
        const tpl = cidTemplates.find((t) => t.id === q.template_id) ?? cidTemplates[0]
        const pays = (quotationPayments.get(q.id) ?? []).map((p) => ({
          entry_type: p.entry_type,
          payment_date: p.payment_date,
          payment_category: p.payment_category,
          payment_method: p.payment_method,
          amount: p.amount,
          reversed_payment_id: p.reversed_payment_id ?? null,
        }))
        if (subFmt === 'preview') {
          await fulfillJson(route, 200, {
            has_logo: false,
            has_letterhead: false,
            has_signature: false,
            logo_data_uri: null,
            letterhead_data_uri: null,
            signature_data_uri: null,
            document: {
              quotation_id: q.id,
              quotation_number: q.quotation_number,
              financial_year: q.financial_year,
              status: q.status,
              is_active: q.is_active,
              is_draft: false,
              is_finalized: q.is_finalized,
              document_mode: 'balance_statement',
              version: q.version,
              revision_number: q.revision_number,
              title: q.title,
              project_name: q.project_name,
              reference_number: q.reference_number,
              quotation_date: q.quotation_date,
              validity_date: q.validity_date,
              currency_code: q.currency_code,
              company_state: q.company_state,
              place_of_supply_state: q.place_of_supply_state,
              gst_pricing_mode: q.gst_pricing_mode,
              tax_mode: q.tax_mode,
              resolved_tax_supply: q.resolved_tax_supply,
              discount_type: q.discount_type,
              discount_value: q.discount_value,
              gross_subtotal: q.gross_subtotal,
              item_discount_total: q.item_discount_total,
              net_before_quote_discount: q.net_before_quote_discount,
              quote_discount_amount: q.quote_discount_amount,
              taxable_amount: q.taxable_amount,
              tax_amount: q.tax_amount,
              cgst_amount: q.cgst_amount,
              sgst_amount: q.sgst_amount,
              igst_amount: q.igst_amount,
              grand_total: q.grand_total,
              requested_advance_type: q.requested_advance_type,
              requested_advance_value: q.requested_advance_value,
              requested_advance_amount: q.requested_advance_amount,
              total_received: q.total_received,
              outstanding_balance: q.outstanding_balance,
              payments: pays,
              amount_in_words: `Rupees ${q.grand_total} Only`,
              payment_terms: q.payment_terms,
              terms_and_conditions: q.terms_and_conditions,
              customer_notes: q.customer_notes,
              non_invoice_notice: 'Commercial Quotation',
              company: { ...company },
              customer: { id: q.customer_id, customer_type: q.customer_type_snapshot, name: q.customer_name_snapshot, business_name: q.customer_business_name_snapshot },
              sections: q.sections,
              items: q.items.map((it, i) => ({ serial_number: i + 1, ...it })),
              template: tpl,
            },
          })
          return
        }
        if (subFmt === 'pdf') {
          await route.fulfill({
            status: 200,
            headers: { 'Content-Type': 'application/pdf', 'Content-Disposition': `attachment; filename="${q.quotation_number}-balance-statement.pdf"` },
            body: Buffer.from(`%PDF-1.4\n% BALANCE ${q.outstanding_balance}\n%%EOF\n`, 'utf-8'),
          })
          return
        }
        if (subFmt === 'docx') {
          await route.fulfill({
            status: 200,
            headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' },
            body: Buffer.from(`PK\x03\x04BALANCE ${q.outstanding_balance}`, 'utf-8'),
          })
          return
        }
      }

      if (action === 'documents' && request.method() === 'GET') {
        const snap = quotationSnapshots.get(state.quotations[idx].id)
        if (state.quotations[idx].is_finalized && snap) {
          const docFormat = parts[6] ?? ''
          if (docFormat === 'preview') {
            await fulfillJson(route, 200, {
              has_logo: false,
              has_letterhead: false,
              has_signature: false,
              logo_data_uri: null,
              letterhead_data_uri: null,
              signature_data_uri: null,
              document: snap.doc,
            })
            return
          }
          if (docFormat === 'pdf') {
            await route.fulfill({ status: 200, headers: { 'Content-Type': 'application/pdf', 'X-Document-Snapshot': 'immutable' }, body: snap.pdf })
            return
          }
          if (docFormat === 'docx') {
            await route.fulfill({ status: 200, headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'X-Document-Snapshot': 'immutable' }, body: snap.docx })
            return
          }
        }
        const docFormat = parts[6] ?? ''
        const q = state.quotations[idx]
        const cidTemplates = ensureCompanyTemplates(companyId)
        const reqTplId = url.searchParams.get('template_id') ?? q.template_id
        const tpl =
          cidTemplates.find((t) => t.id === reqTplId && t.is_active) ??
          cidTemplates.find((t) => t.is_default) ??
          cidTemplates[0]
        if (!tpl) {
          await fulfillJson(route, 404, { detail: 'Template not found.' })
          return
        }

        if (docFormat === 'preview') {
          await fulfillJson(route, 200, {
            has_logo: Boolean(company.logo_path),
            has_letterhead: Boolean(tpl.letterhead_path),
            has_signature: Boolean(tpl.signature_path),
            logo_data_uri: null,
            letterhead_data_uri: null,
            signature_data_uri: null,
            document: {
              quotation_id: q.id,
              quotation_number: q.quotation_number,
              financial_year: q.financial_year,
              status: q.status,
              is_active: q.is_active,
              is_draft: q.status === 'draft',
              version: q.version,
              revision_number: 1,
              title: q.title,
              project_name: q.project_name,
              reference_number: q.reference_number,
              quotation_date: q.quotation_date,
              validity_date: q.validity_date,
              currency_code: q.currency_code,
              company_state: q.company_state,
              place_of_supply_state: q.place_of_supply_state,
              gst_pricing_mode: q.gst_pricing_mode,
              tax_mode: q.tax_mode,
              resolved_tax_supply: q.resolved_tax_supply,
              discount_type: q.discount_type,
              discount_value: q.discount_value,
              gross_subtotal: q.gross_subtotal,
              item_discount_total: q.item_discount_total,
              net_before_quote_discount: q.net_before_quote_discount,
              quote_discount_amount: q.quote_discount_amount,
              taxable_amount: q.taxable_amount,
              tax_amount: q.tax_amount,
              cgst_amount: q.cgst_amount,
              sgst_amount: q.sgst_amount,
              igst_amount: q.igst_amount,
              grand_total: q.grand_total,
              amount_in_words: `Rupees ${q.grand_total} Only`,
              payment_terms: q.payment_terms,
              terms_and_conditions: q.terms_and_conditions,
              customer_notes: q.customer_notes,
              non_invoice_notice: 'This document is a Commercial Quotation and not a Tax Invoice.',
              company: {
                id: company.id,
                name: company.name,
                email: company.email,
                phone: company.phone,
                address: company.address,
                website: company.website,
                tax_id: company.tax_id,
              },
              customer: {
                id: q.customer_id,
                customer_type: q.customer_type_snapshot,
                name: q.customer_name_snapshot,
                business_name: q.customer_business_name_snapshot,
                contact_person: null,
                email: null,
                phone: null,
                billing_address: null,
                site_address: null,
                city: null,
                state: q.customer_state_snapshot,
                postal_code: null,
                country: 'India',
                tax_id: null,
              },
              sections: q.sections,
              items: q.items.map((it, i) => ({ serial_number: i + 1, ...it })),
              template: tpl,
            },
          })
          return
        }

        if (docFormat === 'pdf') {
          const fakePdf = Buffer.from(
            `%PDF-1.4\n% WireQuote Mock PDF ${q.quotation_number} ${q.grand_total}\n%%EOF\n`,
            'utf-8',
          )
          await route.fulfill({
            status: 200,
            headers: {
              'Content-Type': 'application/pdf',
              'Content-Disposition': `attachment; filename="${q.quotation_number}.pdf"`,
            },
            body: fakePdf,
          })
          return
        }

        if (docFormat === 'docx') {
          const fakeDocx = Buffer.from('PK\x03\x04WIREQUOTE-MOCK-DOCX', 'utf-8')
          await route.fulfill({
            status: 200,
            headers: {
              'Content-Type':
                'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
              'Content-Disposition': `attachment; filename="${q.quotation_number}.docx"`,
            },
            body: fakeDocx,
          })
          return
        }
      }
    }

    if (
      pathname === '/api/v1/quotation-templates' ||
      pathname.startsWith('/api/v1/quotation-templates/')
    ) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      if (!membership) {
        await fulfillJson(route, 403, { detail: 'Access denied.' })
        return
      }
      const isAdmin = ['owner', 'admin'].includes(membership.role)

      const ensureList = () => {
        const existing = state.documentTemplates.filter((t) => t.company_id === companyId)
        if (existing.length > 0) return existing
        const now = new Date().toISOString()
        const starters: Array<[string, 'classic_contractor' | 'modern_professional' | 'detailed_boq', boolean, string, string, string]> = [
          ['Classic Contractor', 'classic_contractor', true, 'QUOTATION', '#1E293B', '#B45309'],
          ['Modern Professional', 'modern_professional', false, 'COMMERCIAL QUOTATION', '#0F172A', '#0284C7'],
          ['Detailed BOQ', 'detailed_boq', false, 'BILL OF QUANTITIES & QUOTATION', '#1E293B', '#047857'],
        ]
        for (const [tIdx, [name, layout_key, is_default, document_title, primary_color, accent_color]] of starters.entries()) {
          state.documentTemplates.push({
            id: `99999999-0000-0000-${companyId.slice(0, 4)}-${String(tIdx + 1).padStart(12, '0')}`,
            company_id: companyId,
            name,
            layout_key,
            description: `${name} layout`,
            is_default,
            is_active: true,
            template_version: 1,
            document_title,
            paper_size: 'A4',
            primary_color,
            accent_color,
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
            show_customer_signature: layout_key === 'classic_contractor',
            customer_signatory_label:
              layout_key === 'classic_contractor'
                ? 'Customer Signature'
                : 'Customer Acceptance / Signature',
            show_company_address: true,
            show_company_gstin: true,
            show_company_contact: true,
            show_hsn_sac: layout_key !== 'classic_contractor',
            show_item_code: layout_key !== 'classic_contractor',
            show_item_description: true,
            show_discount_column: layout_key !== 'classic_contractor',
            show_gst_column: layout_key !== 'classic_contractor',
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
            created_by: state.userId,
            updated_by: state.userId,
            created_at: now,
            updated_at: now,
          })
        }
        return state.documentTemplates.filter((t) => t.company_id === companyId)
      }

      if (pathname === '/api/v1/quotation-templates' && request.method() === 'GET') {
        const items = ensureList()
        await fulfillJson(route, 200, { items, total: items.length })
        return
      }
      if (pathname === '/api/v1/quotation-templates' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        ensureList()
        const body = request.postDataJSON() as Record<string, unknown>
        const now = new Date().toISOString()
        const created: MockDocumentTemplate = {
          id: `99999999-0000-0000-${companyId.slice(0, 4)}-${String(state.documentTemplates.length + 10).padStart(12, '0')}`,
          company_id: companyId,
          name: String(body.name ?? 'Custom Template'),
          layout_key: (body.layout_key as MockDocumentTemplate['layout_key']) ?? 'classic_contractor',
          description: (body.description as string | null) ?? null,
          is_default: false,
          is_active: true,
          template_version: 1,
          document_title: String(body.document_title ?? 'QUOTATION'),
          paper_size: (body.paper_size as 'A4' | 'LETTER') ?? 'A4',
          primary_color: String(body.primary_color ?? '#1E293B'),
          accent_color: String(body.accent_color ?? '#B45309'),
          margin_top_mm: String(body.margin_top_mm ?? '16.0'),
          margin_bottom_mm: String(body.margin_bottom_mm ?? '16.0'),
          margin_left_mm: String(body.margin_left_mm ?? '14.0'),
          margin_right_mm: String(body.margin_right_mm ?? '14.0'),
          use_company_logo: Boolean(body.use_company_logo ?? true),
          letterhead_path: null,
          signature_path: null,
          header_text: (body.header_text as string | null) ?? null,
          footer_text: (body.footer_text as string | null) ?? null,
          signatory_label: String(body.signatory_label ?? 'Authorized Signatory'),
          signatory_name: (body.signatory_name as string | null) ?? null,
          show_customer_signature: Boolean(body.show_customer_signature ?? false),
          customer_signatory_label: String(
            body.customer_signatory_label ?? 'Customer Acceptance / Signature',
          ),
          show_company_address: Boolean(body.show_company_address ?? true),
          show_company_gstin: Boolean(body.show_company_gstin ?? true),
          show_company_contact: Boolean(body.show_company_contact ?? true),
          show_hsn_sac: Boolean(body.show_hsn_sac ?? true),
          show_item_code: Boolean(body.show_item_code ?? true),
          show_item_description: Boolean(body.show_item_description ?? true),
          show_discount_column: Boolean(body.show_discount_column ?? true),
          show_gst_column: Boolean(body.show_gst_column ?? true),
          show_gst_breakup: Boolean(body.show_gst_breakup ?? true),
          show_advance_balance: Boolean(body.show_advance_balance ?? true),
          show_amount_in_words: Boolean(body.show_amount_in_words ?? true),
          show_payment_terms: Boolean(body.show_payment_terms ?? true),
          show_terms_and_conditions: Boolean(body.show_terms_and_conditions ?? true),
          show_customer_notes: Boolean(body.show_customer_notes ?? true),
          show_signature_block: Boolean(body.show_signature_block ?? true),
          show_page_numbers: Boolean(body.show_page_numbers ?? true),
          show_draft_watermark: Boolean(body.show_draft_watermark ?? true),
          default_payment_terms: (body.default_payment_terms as string | null) ?? null,
          default_terms_and_conditions: (body.default_terms_and_conditions as string | null) ?? null,
          default_customer_notes: (body.default_customer_notes as string | null) ?? null,
          created_by: state.userId,
          updated_by: state.userId,
          created_at: now,
          updated_at: now,
        }
        state.documentTemplates.push(created)
        await fulfillJson(route, 201, created)
        return
      }

      const parts = pathname.split('/')
      const tid = parts[4] ?? ''
      const tAction = parts[5] ?? ''
      ensureList()
      const idx = state.documentTemplates.findIndex(
        (t) => t.id === tid && t.company_id === companyId,
      )
      if (idx === -1) {
        await fulfillJson(route, 404, { detail: 'Template not found.' })
        return
      }
      if (!tAction && request.method() === 'PATCH') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        const body = request.postDataJSON() as Partial<MockDocumentTemplate>
        state.documentTemplates[idx] = {
          ...state.documentTemplates[idx],
          ...body,
          template_version: state.documentTemplates[idx].template_version + 1,
          updated_at: new Date().toISOString(),
        }
        await fulfillJson(route, 200, state.documentTemplates[idx])
        return
      }
      if (tAction === 'set-default' && request.method() === 'POST') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required.' })
          return
        }
        for (const t of state.documentTemplates) {
          if (t.company_id === companyId) {
            t.is_default = t.id === tid
          }
        }
        await fulfillJson(route, 200, state.documentTemplates[idx])
        return
      }
    }

    if (pathname.startsWith('/api/v1/rates/')) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      if (!membership) {
        await fulfillJson(route, 403, { detail: 'Forbidden' })
        return
      }
      const isAdmin = ['owner', 'admin'].includes(membership.role)
      const isEditor = ['owner', 'admin', 'estimator'].includes(membership.role)

      if (pathname === '/api/v1/rates/settings' && request.method() === 'GET') {
        if (!isAdmin) {
          await fulfillJson(route, 403, { detail: 'Admin required' })
          return
        }
        await fulfillJson(route, 200, {
          company_id: companyId,
          target_gross_margin_pct: '25.00',
          stale_evidence_days: 365,
          updated_at: '2026-12-24T00:00:00Z',
        })
        return
      }

      if (pathname === '/api/v1/rates/feedback' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required' })
          return
        }
        await fulfillJson(route, 201, {
          id: 'fb-00000000-0000-4000-8000-000000000001',
          status: 'recorded',
        })
        return
      }

      if (pathname === '/api/v1/rates/suggest' && request.method() === 'POST') {
        if (!isEditor) {
          await fulfillJson(route, 403, { detail: 'Editor required' })
          return
        }
        const body = request.postDataJSON() as {
          items: Array<{
            query_index: number
            item_type: string
            catalogue_item_id?: string | null
            description: string
            unit?: string | null
            currency_code?: string
            current_rate?: string | null
            scope_confirmed?: boolean
          }>
        }
        const results = (body.items || []).map((it) => {
          const mat = it.catalogue_item_id
            ? state.materials.find((m) => m.id === it.catalogue_item_id)
            : null
          const sug = mat ? '465.00' : '465.00'
          return {
            query_index: it.query_index,
            item_type: it.item_type,
            catalogue_item_id: it.catalogue_item_id ?? null,
            description: it.description,
            currency_code: it.currency_code ?? 'INR',
            normalized_unit: it.unit ?? 'mtr',
            suggested_rate: it.scope_confirmed === false ? null : sug,
            suggested_range_low: it.scope_confirmed === false ? null : '455.00',
            suggested_range_high: it.scope_confirmed === false ? null : '470.00',
            catalogue_rate: mat?.selling_price ?? '450.00',
            current_quotation_rate: it.current_rate ?? null,
            historical_median: it.scope_confirmed === false ? null : '462.50',
            weighted_median: it.scope_confirmed === false ? null : sug,
            latest_comparable_rate: it.scope_confirmed === false ? null : '470.00',
            comparable_evidence_count: it.scope_confirmed === false ? 0 : 3,
            accepted_evidence_count: it.scope_confirmed === false ? 0 : 2,
            outlier_count: 0,
            stale_evidence_count: 0,
            confidence_category:
              it.scope_confirmed === false ? 'insufficient_evidence' : 'high',
            evidence_oldest_date: '2026-09-01',
            evidence_latest_date: '2026-12-01',
            price_movement_pct: '3.30',
            catalogue_vs_historical_pct: '-2.70',
            scope_blocked: it.scope_confirmed === false,
            requires_manual_rate: it.scope_confirmed === false,
            reasons:
              it.scope_confirmed === false
                ? []
                : ['Weighted median of 3 comparable rate(s) (2 accepted quotation(s)).'],
            warnings:
              it.scope_confirmed === false
                ? ['Unresolved scope blocks automatic rate recommendation.']
                : [],
            evidence:
              it.scope_confirmed === false
                ? []
                : [
                    {
                      source_type: 'accepted_quotation',
                      source_id: 'q-mock-1',
                      source_reference: 'WQ-26-27-0010',
                      evidence_date: '2026-12-01',
                      description: it.description,
                      unit: it.unit ?? 'Mtr',
                      quantity: '100',
                      normalized_unit_rate: '470.00',
                      original_unit_rate: '470.00',
                      currency_code: it.currency_code ?? 'INR',
                      status_reliability_label: 'Accepted customer quotation',
                      spec_similarity: 1,
                      recency_weight: 0.92,
                      total_weight: 0.92,
                      is_outlier: false,
                      is_stale: false,
                      notes: [],
                    },
                  ],
            rejected_evidence: [],
            trend_points: [
              {
                evidence_date: '2026-09-01',
                normalized_unit_rate: '455.00',
                source_type: 'issued_quotation',
              },
              {
                evidence_date: '2026-12-01',
                normalized_unit_rate: '470.00',
                source_type: 'accepted_quotation',
              },
            ],
            profitability: isAdmin && mat?.purchase_price
              ? {
                  known_cost: mat.purchase_price,
                  cost_source: 'material_purchase_price',
                  suggested_gross_profit: '255.00',
                  suggested_gross_margin_pct: '54.84',
                  suggested_markup_pct: '121.43',
                  target_gross_margin_pct: '25.00',
                  target_margin_price: '280.00',
                  below_cost_warning: false,
                  current_rate_below_cost_warning: false,
                }
              : null,
          }
        })
        await fulfillJson(route, 200, {
          company_id: companyId,
          total_items: results.length,
          covered_items_count: results.filter((r) => r.suggested_rate !== null).length,
          insufficient_evidence_count: results.filter(
            (r) => r.confidence_category === 'insufficient_evidence',
          ).length,
          scope_blocked_count: results.filter((r) => r.scope_blocked).length,
          db_queries_executed: 4,
          ai_requests_made: 0,
          latency_ms: 4.2,
          results,
        })
        return
      }
    }

    if (pathname.startsWith('/api/v1/catalogue/match')) {
      const companyId = request.headers()['x-company-id']
      if (!companyId) {
        await fulfillJson(route, 400, { detail: 'X-Company-ID required' })
        return
      }
      const membership = state.memberships.find(
        (m) => m.company_id === companyId && m.is_active,
      )
      if (!membership) {
        await fulfillJson(route, 403, {
          detail: 'You do not have access to the requested company.',
        })
        return
      }
      const role = membership.role

      if (pathname === '/api/v1/catalogue/match/status' && request.method() === 'GET') {
        const mats = state.materials.filter((m) => m.company_id === companyId && m.is_active)
        const srvs = state.services.filter((s) => s.company_id === companyId && s.is_active)
        await fulfillJson(route, 200, {
          company_id: companyId,
          active_materials_count: mats.length,
          active_services_count: srvs.length,
          total_active_catalogue_items: mats.length + srvs.length,
          indexed_embeddings_count: mats.length + srvs.length,
          stale_or_unindexed_count: 0,
          embedding_config_version: 'gemini-embedding-001:d1536:l2:v1',
          ai_enabled: true,
          ai_available: true,
        })
        return
      }

      if (pathname === '/api/v1/catalogue/match/reindex' && request.method() === 'POST') {
        if (role === 'viewer') {
          await fulfillJson(route, 403, { detail: 'Insufficient permissions.' })
          return
        }
        const total =
          state.materials.filter((m) => m.company_id === companyId && m.is_active).length +
          state.services.filter((s) => s.company_id === companyId && s.is_active).length
        await fulfillJson(route, 200, {
          company_id: companyId,
          scanned_items: total,
          indexed_count: 0,
          remaining_unindexed: 0,
          ai_requests_made: 0,
          notice: null,
        })
        return
      }

      if (pathname === '/api/v1/catalogue/match' && request.method() === 'POST') {
        const body = request.postDataJSON() as {
          items: Array<{ query_index?: number; raw_text: string }>
        }
        const mats = state.materials.filter((m) => m.company_id === companyId && m.is_active)
        const srvs = state.services.filter((s) => s.company_id === companyId && s.is_active)
        const results = (body.items || []).map((q, idx) => {
          const low = q.raw_text.toLowerCase()
          const matHits = mats.filter(
            (m) =>
              low.includes((m.material_code ?? '').toLowerCase()) ||
              m.name.toLowerCase().split(' ').some((w) => w.length > 3 && low.includes(w)),
          )
          const srvHits = srvs.filter(
            (s) =>
              low.includes((s.service_code ?? '').toLowerCase()) ||
              s.name.toLowerCase().split(' ').some((w) => w.length > 3 && low.includes(w)),
          )
          const combined = [
            ...matHits.map((m) => ({
              item_id: m.id,
              item_type: 'material',
              code: m.material_code,
              name: m.name,
              brand: m.brand,
              model_number: m.model_number,
              specifications: m.specifications,
              description: m.description,
              category_name: 'Materials',
              unit_id: m.unit_id,
              unit_name: m.unit_name,
              unit_symbol: m.unit_symbol,
              hsn_sac_code: m.hsn_code,
              selling_price: m.selling_price,
              gst_rate: m.gst_rate,
              is_active: true,
              score: low.includes('1.5') && !m.name.toLowerCase().includes('1.5') ? 0.41 : 0.92,
              confidence_level:
                low.includes('1.5') && !m.name.toLowerCase().includes('1.5') ? 'low' : 'high',
              matched_signals: ['deterministic'],
              explanation: low.includes('1.5')
                ? 'Cross-section conflict detected'
                : `Matched material ${m.name}`,
              matched_specs: [],
              conflicting_specs: low.includes('1.5')
                ? ['Cross-section mismatch: requested 1.5 sq mm, catalogue differs']
                : [],
              unit_compatibility: 'unknown',
              unit_warning: null,
              historical_hints: [],
            })),
            ...srvHits.map((s) => ({
              item_id: s.id,
              item_type: 'service',
              code: s.service_code,
              name: s.name,
              brand: null,
              model_number: null,
              specifications: null,
              description: s.description,
              category_name: 'Services',
              unit_id: s.unit_id,
              unit_name: s.unit_name,
              unit_symbol: s.unit_symbol,
              hsn_sac_code: s.sac_code,
              selling_price: s.selling_price,
              gst_rate: s.gst_rate,
              is_active: true,
              score: 0.89,
              confidence_level: 'high',
              matched_signals: ['deterministic'],
              explanation: `Matched service ${s.name}`,
              matched_specs: [],
              conflicting_specs: [],
              unit_compatibility: 'unknown',
              unit_warning: null,
              historical_hints: [],
            })),
          ]
          const unmatched = combined.length === 0 || low.includes('1.5')
          return {
            query_index: q.query_index ?? idx,
            raw_text: q.raw_text,
            detected_intent: low.includes('labour') ? 'service' : 'material',
            parsed_unit: null,
            parsed_specs: {},
            match_status: unmatched ? 'unmatched' : combined.length > 1 ? 'ambiguous' : 'matched',
            confidence_level: unmatched ? 'none' : combined.length > 1 ? 'medium' : 'high',
            requires_confirmation: unmatched || combined.length > 1,
            primary_candidate: unmatched ? null : combined[0],
            alternatives: unmatched ? combined : combined.slice(1),
            combined_notice: null,
            historical_evidence: [],
            warnings:
              unmatched && combined[0]?.conflicting_specs ? combined[0].conflicting_specs : [],
            explanation: unmatched ? 'No safe match found' : combined[0].explanation,
          }
        })
        await fulfillJson(route, 200, {
          company_id: companyId,
          total_queries: results.length,
          matched_count: results.filter((r) => r.match_status === 'matched').length,
          ambiguous_count: results.filter((r) => r.match_status === 'ambiguous').length,
          unmatched_count: results.filter((r) => r.match_status === 'unmatched').length,
          deterministic_resolved_count: results.length,
          semantic_search_used: false,
          semantic_notice: null,
          historical_context_used: false,
          ai_requests_made: 0,
          catalogue_items_indexed: 0,
          latency_ms: 8.5,
          results,
        })
        return
      }
    }

    await fulfillJson(route, 404, { detail: 'Not found' })
  })

  return state
}
