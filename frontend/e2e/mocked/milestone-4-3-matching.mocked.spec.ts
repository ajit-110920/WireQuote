import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.3 Intelligent Catalogue Matching (Mocked Chromium)', () => {
  test('matches requirements batch inside QuotationEditorPage, enforces conflict warnings, and adds confirmed items', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const state = await installMockBackend(page)
    const now = '2026-12-18T00:00:00Z'
    const primaryCompanyId = 'aaaaaaaa-0000-0000-0000-000000000001'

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
      company_id: primaryCompanyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })
    state.materials.push({
      id: 'dddddddd-0000-0000-0000-000000000001',
      company_id: primaryCompanyId,
      category_id: null,
      unit_id: null,
      unit_name: 'Meter',
      unit_symbol: 'Mtr',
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
      company_id: primaryCompanyId,
      category_id: null,
      unit_id: null,
      name: 'Cable Laying & Termination Labour',
      service_code: 'SRV-CBL',
      description: null,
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

    await page.goto('/quotations/new')
    await expect(page.getByText('Intelligent Catalogue Matcher')).toBeVisible()

    await page.getByRole('button', { name: 'Match Requirements' }).click()
    await expect(page.getByLabel(/Requirements/)).toBeVisible()

    await page
      .getByLabel(/Requirements/)
      .fill('Polycab 4C 16 Armoured Cable\n1.5 sq mm incompatible cable')
    await page.getByRole('button', { name: 'Run Catalogue Match' }).click()

    await expect(page.getByTestId('match-result-row-0')).toBeVisible()
    await expect(page.getByTestId('match-result-row-0')).toContainText('ambiguous')
    await expect(page.getByTestId('match-result-row-1')).toContainText('unmatched')
    await expect(page.getByTestId('match-result-row-1')).toContainText(/Cross-section mismatch/)

    // Ambiguous row requires explicit user confirmation before batch-add
    await page
      .getByTestId('match-result-row-0')
      .getByRole('button', { name: 'Confirm Match' })
      .click()
    // Mark unmatched line as Custom and add both items to the draft quotation
    await page
      .getByTestId('match-result-row-1')
      .getByRole('button', { name: 'Keep Custom' })
      .click()
    await page.getByRole('button', { name: /Add 2 Confirmed Item\(s\) to Quotation/ }).click()

    await expect(page.getByTestId('quote-item-row-0')).toBeVisible()
    await expect(page.getByTestId('quote-item-row-1')).toBeVisible()
  })
})
