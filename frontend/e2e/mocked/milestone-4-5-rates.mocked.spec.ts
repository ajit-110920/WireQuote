import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.5 Intelligent Rate Suggestions (Mocked Chromium)', () => {
  test('suggests historical rates inside NL quotation builder, shows evidence & owner profitability, accepts and undoes rate', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-24T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000010'
    const customerId = 'bbbbbbbb-0000-0000-0000-000000000010'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Rate Engine Electricals',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'REE-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-rate-1',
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
    state.materials.push({
      id: 'dddddddd-0000-0000-0000-000000000010',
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

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    await page.goto('/quotations/ai')
    await page.getByRole('button', { name: 'English Commercial BOQ' }).click()
    await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()
    await expect(page.getByTestId('nl-item-row-0')).toBeVisible()

    // Request bulk rate suggestions
    await page.getByRole('button', { name: 'Suggest Rates (Bulk)' }).click()
    await expect(page.getByTestId('rate-suggestion-card-0')).toBeVisible()
    await expect(page.getByTestId('rate-suggestion-card-0')).toContainText('High Confidence')
    await expect(page.getByTestId('rate-profitability-0')).toBeVisible()

    // View evidence
    await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'View Evidence' }).click()
    await expect(page.getByText('WQ-26-27-0010')).toBeVisible()

    // Accept rate -> verify line 1 rate updated to 465.00
    await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Accept Rate' }).click()
    await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('465.00')

    // Undo -> restores original 450.00
    await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Undo' }).click()
    await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('450.00')

    // Bulk acceptance confirmation + financial impact preview preserves manually entered rates
    await page.getByLabel('Proposal item 2 rate').fill('999.00')
    await page.getByRole('button', { name: /Apply 1 Suggested Rate\(s\)/ }).click()
    await expect(page.getByTestId('nl-bulk-rate-confirm')).toBeVisible()
    await expect(page.getByTestId('nl-bulk-rate-confirm')).toContainText('45,000.00')
    await expect(page.getByTestId('nl-bulk-rate-confirm')).toContainText('46,500.00')
    await page.getByRole('button', { name: 'Confirm Apply Rates' }).click()
    await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('465.00')
    await expect(page.getByLabel('Proposal item 2 rate')).toHaveValue('999.00')

    // Manual Quotation Builder (/quotations/new) Suggest Rates -> Accept -> Dismiss
    await page.goto('/quotations/new')
    await page.getByRole('button', { name: 'Add Custom Item' }).click()
    await page.getByLabel('Line 1 name').fill('4C x 16 sq mm XLPE Armoured Cable')
    await page.getByLabel('Line 1 unit price').fill('440.00')
    await page.getByRole('button', { name: 'Suggest Rates' }).click()
    await expect(page.getByTestId('rate-suggestion-card-0')).toBeVisible()
    await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Accept Rate' }).click()
    await expect(page.getByLabel('Line 1 unit price')).toHaveValue('465.00')
    await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Dismiss' }).click()
    await expect(page.getByTestId('rate-suggestion-card-0')).toHaveCount(0)
  })
})
