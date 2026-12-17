import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import { MAX_LOGO_SIZE_BYTES } from '@/lib/storage'
import type { AuthMeResponse, CompanyResponse } from '@/types/auth'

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
    phone: '+1 555 0199',
    address: '100 Circuit Ave',
    website: 'https://example.com',
    tax_id: 'TAX-101',
    currency_code: 'USD',
    default_tax_rate: 10,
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

interface StorageMocks {
  upload?: ReturnType<typeof vi.fn>
  createSignedUrl?: ReturnType<typeof vi.fn>
  remove?: ReturnType<typeof vi.fn>
}

function makeMockSupabase(
  session: Session | null,
  storageMocks: StorageMocks = {},
) {
  let listener: ((event: AuthChangeEvent, s: Session | null) => void) | null =
    null
  const upload =
    storageMocks.upload ?? vi.fn().mockResolvedValue({ data: {}, error: null })
  const createSignedUrl =
    storageMocks.createSignedUrl ??
    vi.fn().mockResolvedValue({
      data: { signedUrl: 'https://signed.example.com/logo.png' },
      error: null,
    })
  const remove =
    storageMocks.remove ?? vi.fn().mockResolvedValue({ data: [], error: null })

  const client = {
    auth: {
      getSession: vi.fn().mockResolvedValue({
        data: { session },
        error: null,
      }),
      onAuthStateChange: vi.fn((cb) => {
        listener = cb
        return { data: { subscription: { unsubscribe: vi.fn() } } }
      }),
      signOut: vi.fn().mockImplementation(async () => {
        listener?.('SIGNED_OUT', null)
        return { error: null }
      }),
    },
    storage: {
      from: vi.fn().mockReturnValue({
        upload,
        createSignedUrl,
        remove,
      }),
    },
  } as unknown as SupabaseClient

  return { client, upload, createSignedUrl, remove }
}

function renderWorkspace(
  initialEntries: string[],
  session: Session | null = makeSession(),
  storageMocks: StorageMocks = {},
) {
  const mock = makeMockSupabase(session, storageMocks)
  render(
    <MemoryRouter initialEntries={initialEntries}>
      <AuthProvider supabaseClient={mock.client}>
        <TenantProvider supabaseClient={mock.client}>
          <AppRoutes />
        </TenantProvider>
      </AuthProvider>
    </MemoryRouter>,
  )
  return mock
}

describe('Milestone 2.5 tenant onboarding, settings, logo, and dashboard', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('redirects unauthenticated users from /onboarding, /dashboard, and /settings/company to /login', async () => {
    for (const path of ['/onboarding', '/dashboard', '/settings/company']) {
      renderWorkspace([path], null)
      expect(
        await screen.findByRole('heading', { name: 'Sign in to WireQuote' }),
      ).toBeInTheDocument()
      cleanup()
    }
  })

  it('redirects authenticated users without a company from /dashboard to /onboarding and creates company atomically', async () => {
    let memberships: AuthMeResponse['memberships'] = []
    const createdCompany = makeCompany(COMPANY_A_ID, 'Apex Wiring Co', 'owner', {
      currency_code: 'AUD',
      quote_prefix: 'AW-',
    })

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/api/v1/auth/me')) {
        return {
          ok: true,
          json: async () => ({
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
            memberships,
          }),
        }
      }
      if (url.endsWith('/api/v1/companies') && init?.method === 'POST') {
        memberships = [
          {
            id: 'mem-1',
            company_id: COMPANY_A_ID,
            role: 'owner',
            is_active: true,
            company: createdCompany,
          },
        ]
        return { ok: true, json: async () => createdCompany }
      }
      if (url.endsWith('/api/v1/companies/current')) {
        return { ok: true, json: async () => createdCompany }
      }
      return { ok: false, status: 404, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)

    renderWorkspace(['/dashboard'])

    expect(
      await screen.findByRole('heading', { name: 'Set up your contracting company' }),
    ).toBeInTheDocument()

    // Validation check
    fireEvent.click(
      screen.getByRole('button', { name: 'Create Company Workspace' }),
    )
    expect(
      await screen.findByText('Company name must be between 2 and 160 characters.'),
    ).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Company name/i), {
      target: { value: 'Apex Wiring Co' },
    })
    fireEvent.change(screen.getByLabelText(/Quote prefix/i), {
      target: { value: 'AW-' },
    })
    fireEvent.change(screen.getByLabelText(/Currency/i), {
      target: { value: 'AUD' },
    })

    fireEvent.click(
      screen.getByRole('button', { name: 'Create Company Workspace' }),
    )

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Apex Wiring Co' },
        { timeout: 4000 },
      ),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open Quotations' })).toBeInTheDocument()
    expect(screen.getByText('AW-')).toBeInTheDocument()
  })

  it('ignores unauthorized persisted company ID, supports switching companies, and enforces role permissions', async () => {
    // Seed tampered/unauthorized company ID in localStorage
    window.localStorage.setItem(
      `wirequote.activeCompanyId.${USER_ID}`,
      '99999999-9999-9999-9999-999999999999',
    )

    const companyA = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'owner', {
      quote_prefix: 'AE-',
    })
    const companyB = makeCompany(COMPANY_B_ID, 'Beta Power', 'estimator', {
      quote_prefix: 'BP-',
    })

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const headers = (init?.headers ?? {}) as Record<string, string>
      const companyHeader = headers['X-Company-ID']

      if (url.endsWith('/api/v1/auth/me')) {
        return {
          ok: true,
          json: async () => ({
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
                id: 'mem-a',
                company_id: COMPANY_A_ID,
                role: 'owner',
                is_active: true,
                company: companyA,
              },
              {
                id: 'mem-b',
                company_id: COMPANY_B_ID,
                role: 'estimator',
                is_active: true,
                company: companyB,
              },
            ],
          }),
        }
      }
      if (url.endsWith('/api/v1/companies/current')) {
        if (companyHeader === COMPANY_A_ID) {
          return { ok: true, json: async () => companyA }
        }
        if (companyHeader === COMPANY_B_ID) {
          return { ok: true, json: async () => companyB }
        }
        return {
          ok: false,
          status: 403,
          json: async () => ({ detail: 'Forbidden' }),
        }
      }
      return { ok: false, status: 404, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)

    renderWorkspace(['/settings/company'])

    // Must fall back to Company A (owner), never send the tampered company ID
    expect(
      await screen.findByDisplayValue('Alpha Electrical', undefined, { timeout: 4000 }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Save Company Profile' }),
    ).toBeEnabled()
    expect(
      window.localStorage.getItem(`wirequote.activeCompanyId.${USER_ID}`),
    ).toBe(COMPANY_A_ID)

    // Switch to Company B (estimator -> read-only)
    fireEvent.change(screen.getByLabelText('Switch company'), {
      target: { value: COMPANY_B_ID },
    })

    expect(await screen.findByDisplayValue('Beta Power')).toBeInTheDocument()
    expect(await screen.findByText(/Read-only access/i)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Save Company Profile' }),
    ).not.toBeInTheDocument()
    expect(screen.getByLabelText(/Company name/i)).toBeDisabled()
  })

  it('updates company profile and uploads/replaces private logo safely without losing old logo on API failure', async () => {
    let companyState = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'owner', {
      logo_path: `${COMPANY_A_ID}/logo/old-logo.png`,
    })
    let failNextPatch = true

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/api/v1/auth/me')) {
        return {
          ok: true,
          json: async () => ({
            user_id: USER_ID,
            email: 'morgan@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [
              {
                id: 'mem-a',
                company_id: COMPANY_A_ID,
                role: 'owner',
                is_active: true,
                company: companyState,
              },
            ],
          }),
        }
      }
      if (url.endsWith('/api/v1/companies/current') && init?.method === 'GET') {
        return { ok: true, json: async () => companyState }
      }
      if (url.endsWith('/api/v1/companies/current') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>
        if (failNextPatch) {
          return {
            ok: false,
            status: 500,
            json: async () => ({ detail: 'Simulated profile update failure' }),
          }
        }
        companyState = {
          ...companyState,
          ...body,
          updated_at: '2026-12-10T01:00:00Z',
        }
        return { ok: true, json: async () => companyState }
      }
      return { ok: false, status: 404, json: async () => ({}) }
    })
    vi.stubGlobal('fetch', fetchMock)

    const removeMock = vi.fn().mockResolvedValue({ data: [], error: null })
    const uploadMock = vi.fn().mockResolvedValue({ data: {}, error: null })

    renderWorkspace(['/settings/company'], makeSession(), {
      upload: uploadMock,
      remove: removeMock,
    })

    expect(await screen.findByDisplayValue('Alpha Electrical')).toBeInTheDocument()

    // 1. Reject invalid file type and >2 MB file before hitting storage
    const fileInput = screen.getByLabelText(/Select logo image/i)
    const badFile = new File(['<svg/>'], 'bad.svg', { type: 'image/svg+xml' })
    fireEvent.change(fileInput, { target: { files: [badFile] } })
    expect(
      await screen.findByText('Logo must be a PNG, JPEG, or WebP image.'),
    ).toBeInTheDocument()
    expect(uploadMock).not.toHaveBeenCalled()

    const oversizedFile = new File(['x'], 'huge.png', { type: 'image/png' })
    Object.defineProperty(oversizedFile, 'size', {
      value: MAX_LOGO_SIZE_BYTES + 1,
    })
    fireEvent.change(fileInput, { target: { files: [oversizedFile] } })
    expect(
      await screen.findByText('Logo file size must not exceed 2 MB.'),
    ).toBeInTheDocument()
    expect(uploadMock).not.toHaveBeenCalled()

    // 2. Upload valid PNG when PATCH fails -> new upload cleaned up, old logo preserved
    const validPng = new File(['png-bytes'], 'new.png', { type: 'image/png' })
    fireEvent.change(fileInput, { target: { files: [validPng] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload Logo' }))

    expect(
      await screen.findByText('Simulated profile update failure'),
    ).toBeInTheDocument()
    const uploadedNewPath = uploadMock.mock.calls[0][0] as string
    expect(removeMock).toHaveBeenCalledWith([uploadedNewPath])
    expect(removeMock).not.toHaveBeenCalledWith([
      `${COMPANY_A_ID}/logo/old-logo.png`,
    ])

    // 3. Retry when PATCH succeeds -> old logo cleaned up only after success
    failNextPatch = false
    fireEvent.change(fileInput, { target: { files: [validPng] } })
    fireEvent.click(screen.getByRole('button', { name: 'Upload Logo' }))

    expect(
      await screen.findByText('Company logo updated in private storage.'),
    ).toBeInTheDocument()
    expect(removeMock).toHaveBeenCalledWith([
      `${COMPANY_A_ID}/logo/old-logo.png`,
    ])

    // 4. Save company name update
    fireEvent.change(screen.getByLabelText(/Company name/i), {
      target: { value: 'Alpha Electrical Group' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: 'Save Company Profile' }),
    )
    expect(await screen.findByText('Company profile updated.')).toBeInTheDocument()
    expect(screen.getByTestId('sidebar-company-name')).toHaveTextContent(
      'Alpha Electrical Group',
    )
  })

  it('prevents stale data on out-of-order company switch, blurs tax rate on wheel, and clears state on logout', async () => {
    const companyA = makeCompany(COMPANY_A_ID, 'Alpha Electrical', 'owner', {
      default_tax_rate: 12,
      quote_prefix: 'AE-',
    })
    const companyB = makeCompany(COMPANY_B_ID, 'Beta Power', 'owner', {
      default_tax_rate: 10,
      quote_prefix: 'BP-',
    })

    const deferredA: { resolve: ((value: unknown) => void) | null } = {
      resolve: null,
    }
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const headers = (init?.headers ?? {}) as Record<string, string>
      const companyHeader = headers['X-Company-ID']

      if (url.endsWith('/api/v1/auth/me')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            user_id: USER_ID,
            email: 'morgan@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [
              {
                id: 'mem-a',
                company_id: COMPANY_A_ID,
                role: 'owner',
                is_active: true,
                company: companyA,
              },
              {
                id: 'mem-b',
                company_id: COMPANY_B_ID,
                role: 'owner',
                is_active: true,
                company: companyB,
              },
            ],
          }),
        })
      }

      if (url.endsWith('/api/v1/companies/current')) {
        if (companyHeader === COMPANY_A_ID) {
          return new Promise((resolve) => {
            deferredA.resolve = resolve
          })
        }
        if (companyHeader === COMPANY_B_ID) {
          return Promise.resolve({
            ok: true,
            json: async () => companyB,
          })
        }
      }

      return Promise.resolve({ ok: false, status: 404, json: async () => ({}) })
    })
    vi.stubGlobal('fetch', fetchMock)

    renderWorkspace(['/dashboard'])

    // While Company A fetch is still pending, switch immediately to Company B
    const switcher = await screen.findByLabelText('Switch company')
    fireEvent.change(switcher, { target: { value: COMPANY_B_ID } })

    // Company B resolves first and displays its exact settings
    expect(
      await screen.findByRole('heading', { name: 'Beta Power' }),
    ).toBeInTheDocument()
    expect(screen.getByText('10%')).toBeInTheDocument()

    // Now resolve the stale Company A response late; Company B must stay active
    deferredA.resolve?.({ ok: true, json: async () => companyA })
    await Promise.resolve()
    expect(
      screen.getByRole('heading', { name: 'Beta Power' }),
    ).toBeInTheDocument()
    expect(screen.queryByText('AE-')).not.toBeInTheDocument()

    // Navigate to Company Settings and verify number input blurs on wheel
    fireEvent.click(
      screen.getByRole('link', { name: 'Manage Company Settings' }),
    )
    const taxInput = await screen.findByLabelText(/Default tax rate/i)
    taxInput.focus()
    expect(document.activeElement).toBe(taxInput)
    fireEvent.wheel(taxInput, { deltaY: 100 })
    expect(document.activeElement).not.toBe(taxInput)

    // Sign out clears tenant UI and redirects to /login
    fireEvent.click(screen.getAllByRole('button', { name: 'Sign out' })[0])
    expect(
      await screen.findByRole('heading', { name: 'Sign in to WireQuote' }),
    ).toBeInTheDocument()
  })
})
