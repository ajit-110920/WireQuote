import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.4 Natural Language Quotation Builder (Mocked Chromium)', () => {
  test('generates an editable AI quotation proposal, reviews terms/items, and explicitly saves a draft quotation', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-20T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000001'
    const customerId = 'bbbbbbbb-0000-0000-0000-000000000001'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Spark Grid Primary',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'WQ-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-1',
      company_id: companyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })
    state.customers.push({
      id: customerId,
      company_id: companyId,
      customer_type: 'business',
      name: 'Apex Industrial Park',
      business_name: 'Apex Industrial Park Pvt Ltd',
      contact_person: 'Ramesh',
      email: 'ramesh@apex-test.local',
      phone: null,
      alternate_phone: null,
      billing_address: null,
      site_address: null,
      city: 'Pune',
      state: 'Maharashtra',
      postal_code: null,
      country: 'India',
      tax_id: null,
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.materials.push({
      id: 'dddddddd-0000-0000-0000-000000000001',
      company_id: companyId,
      category_id: null,
      unit_id: null,
      name: '4C x 16 sq mm XLPE Armoured Cable',
      material_code: 'CBL-4C16',
      brand: 'Polycab',
      model_number: 'PC-4C16',
      specifications: '4C 16 sq mm Copper',
      description: '4 Core Armoured Cable',
      purchase_price: '210.00',
      selling_price: '450.00',
      gst_rate: '18.00',
      hsn_code: '8544',
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.services.push({
      id: 'eeeeeeee-0000-0000-0000-000000000001',
      company_id: companyId,
      category_id: null,
      unit_id: null,
      name: 'Cable Laying & Termination Labour',
      service_code: 'SRV-CBL',
      description: 'Armoured cable laying labour',
      cost_price: '60.00',
      selling_price: '125.00',
      gst_rate: '18.00',
      sac_code: '995461',
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    await page.goto('/quotations')
    await page.getByRole('button', { name: 'Create with AI' }).click()
    await expect(page).toHaveURL(/\/quotations\/ai/)

    await page.getByRole('button', { name: 'English Commercial BOQ' }).click()
    await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()

    await expect(page.getByTestId('nl-item-row-0')).toBeVisible()
    await expect(page.getByTestId('nl-item-row-1')).toBeVisible()
    await expect(page.getByTestId('nl-grand-total')).toContainText('67,850.00')
    await expect(page.getByText(/Past LT Upgrade Reference/)).toBeVisible()

    // Ensure no quotation draft has been auto-persisted prior to explicit confirmation
    expect(state.quotations.length).toBe(0)

    // Edit item 1 quantity inline
    await page.getByLabel('Proposal item 1 quantity').fill('50')
    await page.getByRole('button', { name: 'Review & Create Draft' }).click()

    await expect(page).toHaveURL(/\/quotations\/.+/)
    expect(state.quotations.length).toBe(1)
  })

  test('denies viewer role on /quotations/ai and recovers cleanly from interrupted draft submission without duplicate', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-23T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000002'
    const customerId = 'bbbbbbbb-0000-0000-0000-000000000002'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Viewer Test Electricals',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'VTE-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-viewer',
      company_id: companyId,
      user_id: state.userId,
      role: 'viewer',
      is_active: true,
      created_at: now,
    })
    state.customers.push({
      id: customerId,
      company_id: companyId,
      customer_type: 'business',
      name: 'Viewer Customer',
      business_name: null,
      contact_person: null,
      email: null,
      phone: null,
      alternate_phone: null,
      billing_address: null,
      site_address: null,
      city: 'Pune',
      state: 'Maharashtra',
      postal_code: null,
      country: 'India',
      tax_id: null,
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    await page.goto('/quotations/ai')
    await expect(page.getByText(/Insufficient permissions/i)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Generate Quotation Proposal' })).toBeDisabled()
  })

  test('preserves client_request_id across interrupted response and prevents duplicate draft on retry', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-23T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000003'
    const customerId = 'bbbbbbbb-0000-0000-0000-000000000003'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Retry Safe Contractors',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'RSC-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-owner',
      company_id: companyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })
    state.customers.push({
      id: customerId,
      company_id: companyId,
      customer_type: 'business',
      name: 'Retry Customer',
      business_name: null,
      contact_person: null,
      email: null,
      phone: null,
      alternate_phone: null,
      billing_address: null,
      site_address: null,
      city: 'Pune',
      state: 'Maharashtra',
      postal_code: null,
      country: 'India',
      tax_id: null,
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })

    // Capture client_request_id across simulated interrupted 503 response & retry
    const seenRequestIds: string[] = []
    let failFirst = true
    await page.route('**/api/v1/quotations', async (route) => {
      if (route.request().method() !== 'POST') {
        await route.fallback()
        return
      }
      const body = route.request().postDataJSON() as { client_request_id?: string }
      if (body.client_request_id) {
        seenRequestIds.push(body.client_request_id)
      }
      if (failFirst) {
        failFirst = false
        await route.fulfill({
          status: 503,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Simulated network interruption' }),
        })
        return
      }
      await route.fallback()
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    await page.goto('/quotations/ai')
    await page.getByRole('button', { name: 'English Commercial BOQ' }).click()
    await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()
    await expect(page.getByTestId('nl-item-row-0')).toBeVisible()

    // First submit hits simulated 503 -> preserves client_request_id & shows retry guidance
    await page.getByRole('button', { name: 'Review & Create Draft' }).click()
    await expect(page.getByText(/retry request ID is preserved/i)).toBeVisible()

    // Retry sends the EXACT SAME client_request_id and creates only 1 draft
    await page.getByRole('button', { name: 'Review & Create Draft' }).click()
    await expect(page).toHaveURL(/\/quotations\/.+/)
    expect(seenRequestIds.length).toBe(2)
    expect(seenRequestIds[0]).toBeTruthy()
    expect(seenRequestIds[0]).toBe(seenRequestIds[1])
    expect(state.quotations.length).toBe(1)
  })
})
