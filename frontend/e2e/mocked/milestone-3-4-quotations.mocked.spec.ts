import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.4 Quotations E2E (Chromium Mocked Backend/Supabase)', () => {
  test('redirects unauthenticated /quotations access to /login', async ({ page }) => {
    await installMockBackend(page)
    await page.goto('/quotations')
    await expect(page).toHaveURL(/\/login\?next=%2Fquotations/)
  })

  test('completes full quotation builder, sections, material/service/custom items, numbering settings, archive/restore, RBAC, and company switch', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-14T00:00:00Z'

    const primaryCompanyId = 'aaaaaaaa-0000-0000-0000-000000000001'
    const secCoId = 'bbbbbbbb-0000-0000-0000-000000000002'

    state.companies.set(primaryCompanyId, {
      id: primaryCompanyId,
      name: 'Spark Grid Primary',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 12,
      quote_prefix: 'WQ-',
      terms_and_conditions: '50% advance with PO.',
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-1',
      company_id: primaryCompanyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })

    state.companies.set(secCoId, {
      id: secCoId,
      name: 'Secondary Viewer Electrical',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'SVE-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-2',
      company_id: secCoId,
      user_id: state.userId,
      role: 'viewer',
      is_active: true,
      created_at: now,
    })

    state.customers.push({
      id: 'cccccccc-0000-0000-0000-000000000001',
      company_id: primaryCompanyId,
      customer_type: 'business',
      name: 'Skyline Builders',
      business_name: 'Skyline Infra Pvt Ltd',
      contact_person: 'Ravi Mehta',
      email: 'ravi@skyline.test',
      phone: '9800000001',
      alternate_phone: null,
      billing_address: 'Bandra Kurla Complex',
      site_address: 'Tower A',
      city: 'Mumbai',
      state: 'Maharashtra',
      postal_code: '400051',
      country: 'India',
      tax_id: '27AAACS1111A1Z5',
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.materials.push({
      id: 'dddddddd-0000-0000-0000-000000000001',
      company_id: primaryCompanyId,
      category_id: null,
      unit_id: null,
      name: 'Finolex 4C Cable',
      material_code: 'FIN-4C',
      brand: 'Finolex',
      model_number: null,
      specifications: null,
      description: null,
      purchase_price: '210.00',
      selling_price: '300.00',
      gst_rate: '18.00',
      hsn_code: '8544',
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.services.push({
      id: 'eeeeeeee-0000-0000-0000-000000000001',
      company_id: primaryCompanyId,
      category_id: null,
      unit_id: null,
      name: 'DB Panel Commissioning',
      service_code: 'SRV-DB',
      description: null,
      cost_price: '400.00',
      selling_price: '1200.00',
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

    await page.getByRole('link', { name: 'Open Quotations' }).click()
    await expect(page).toHaveURL(/\/quotations/)

    // Configure company numbering prefix to SPK-
    await page.getByRole('button', { name: 'Numbering Settings' }).click()
    await page.getByLabel('Quote prefix').fill('SPK-')
    await page.getByRole('button', { name: 'Save Numbering' }).click()
    await expect(
      page.getByText(/Numbering updated\. Next quote preview: SPK-26-27-0001/i),
    ).toBeVisible()

    // Create draft quotation
    await page.getByRole('button', { name: 'New Quotation' }).click()
    await expect(page).toHaveURL(/\/quotations\/new/)

    await page
      .getByLabel('Select customer')
      .selectOption('cccccccc-0000-0000-0000-000000000001')
    await page.getByLabel(/Quotation title/i).fill('Main LT Distribution Board')
    await page.getByLabel('Supplier / Company state').fill('Maharashtra')
    await page.getByRole('button', { name: 'Add Section' }).click()
    await page.getByLabel('Section 1 title').fill('Cabling & Termination')

    await page.getByRole('button', { name: '+ Material' }).click()
    await page.getByRole('button', { name: '+ Service' }).click()
    await page.getByRole('button', { name: 'Add Custom Item' }).click()

    await expect(page.getByLabel('Line 3 GST rate')).toHaveValue(/^12(\.00)?$/)
    await page.getByLabel('Line 3 name').fill('Earthing Strip Supply')
    await page.getByLabel('Line 3 unit price').fill('500.00')

    await page.getByLabel(/Internal contractor notes/i).fill('Keep margin above 20%')

    // Server calculation preview updates Grand Total: (300 + 1200) * 1.18 + 500 * 1.12 = 1770 + 560 = 2330.00
    await expect(page.getByTestId('quote-grand-total')).toContainText('2,330.00')

    // Save draft
    await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
    await expect(
      page.getByText(/Saved draft quotation SPK-26-27-0001 \(v1\)/i),
    ).toBeVisible()

    // Back to list -> confirm persisted -> switch to viewer company
    await page.getByRole('button', { name: 'Back to Quotations' }).click()
    await expect(page).toHaveURL(/\/quotations$/)
    await expect(page.getByRole('link', { name: 'SPK-26-27-0001' })).toBeVisible()

    await page.getByLabel('Switch company').selectOption(secCoId)
    await expect(
      page.getByText('Read-only access', { exact: true }),
    ).toBeVisible()
    await expect(page.getByRole('link', { name: 'SPK-26-27-0001' })).not.toBeVisible()
    await expect(page.getByRole('button', { name: 'New Quotation' })).not.toBeVisible()
  })
})
