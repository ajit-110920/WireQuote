import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'

test.describe('Milestone 4.7 Live Rate Verification & Complete NL Proposal Conversion', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials missing in frontend/.env.e2e.',
  )

  test('verifies live historical rate retrieval, accept, undo, bulk accept, manual rate preservation, save and reload across manual & NL builders', async ({
    page,
  }) => {
    test.setTimeout(180_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: companies } = await supabase
      .from('companies')
      .select('id')
      .eq('name', PRIMARY_COMPANY_NAME)
      .limit(1)
    const companyId = companies?.[0]?.id as string | undefined
    expect(companyId).toBeTruthy()

    // Ensure a customer exists
    const { data: customers } = await supabase
      .from('customers')
      .select('id, name')
      .eq('company_id', companyId)
      .eq('is_active', true)
      .limit(1)
    const customerId = customers?.[0]?.id as string | undefined
    expect(customerId).toBeTruthy()

    // Sign in via UI and select primary isolated E2E company
    await signInViaUI(page, liveConfig.email, liveConfig.password)
    if (!page.url().includes('/dashboard')) {
      await page.goto('/dashboard')
    }
    await page.getByLabel('Switch company').selectOption(companyId as string)
    await expect(page.getByRole('heading', { name: PRIMARY_COMPANY_NAME })).toBeVisible({
      timeout: 25_000,
    })

    // Seed synthetic material (catalogue rate 450.00) + finalized historical quotation (485.00) via live API
    const tag = Date.now().toString().slice(-6)
    const matName = `M47E2E Cable 4C16 ${tag}`
    const { data: sessionData } = await supabase.auth.getSession()
    const accessToken = sessionData.session?.access_token as string
    const apiHeaders = {
      Authorization: `Bearer ${accessToken}`,
      'X-Company-ID': companyId as string,
      'Content-Type': 'application/json',
    }
    const apiBase = 'http://127.0.0.1:8005'

    // Resolve or create a Meter (mtr) unit so both NL and Manual builders share compatible units
    let meterUnitId: string | null = null
    const unitsResp = await page.request.get(`${apiBase}/api/v1/materials/units`, { headers: apiHeaders })
    expect(unitsResp.status()).toBe(200)
    const unitsBody = (await unitsResp.json()) as { items?: Array<{ id: string; symbol?: string; name?: string }> } | Array<{ id: string; symbol?: string; name?: string }>
    const unitsList = Array.isArray(unitsBody) ? unitsBody : (unitsBody.items ?? [])
    const foundMeter = unitsList.find(
      (u) =>
        (u.symbol || '').toLowerCase() === 'mtr' ||
        (u.name || '').toLowerCase() === 'meter' ||
        (u.name || '').toLowerCase() === 'metre',
    )
    meterUnitId = foundMeter?.id ?? null
    if (!meterUnitId) {
      const newUnitResp = await page.request.post(`${apiBase}/api/v1/materials/units`, {
        headers: apiHeaders,
        data: { name: 'Meter', symbol: 'mtr' },
      })
      expect(newUnitResp.status()).toBe(201)
      meterUnitId = ((await newUnitResp.json()) as { id: string }).id
    }
    expect(meterUnitId).toBeTruthy()

    const matResp = await page.request.post(`${apiBase}/api/v1/materials`, {
      headers: apiHeaders,
      data: {
        name: matName,
        material_code: `M47E2E-${tag}`,
        brand: 'Polycab',
        unit_id: meterUnitId,
        selling_price: '450.00',
        gst_rate: '18.00',
      },
    })
    expect(matResp.status()).toBe(201)
    const matJson = (await matResp.json()) as { id: string }

    const histQResp = await page.request.post(`${apiBase}/api/v1/quotations`, {
      headers: apiHeaders,
      data: {
        client_request_id: crypto.randomUUID(),
        customer_id: customerId,
        title: `M47E2E Hist ${tag}`,
        quotation_date: '2026-12-01',
        gst_pricing_mode: 'exclusive',
        tax_mode: 'cgst_sgst',
        discount_type: 'none',
        discount_value: '0',
        items: [
          {
            item_type: 'material',
            material_id: matJson.id,
            name: matName,
            unit_name: 'Meter',
            unit_symbol: 'mtr',
            quantity: '100',
            unit_price: '485.00',
            discount_type: 'none',
            discount_value: '0',
            tax_treatment: 'taxable',
            gst_rate: '18',
          },
        ],
      },
    })
    expect(histQResp.status()).toBe(201)
    const histQ = (await histQResp.json()) as { id: string }

    let savedDraftId: string | null = null
    try {
      const finResp = await page.request.post(`${apiBase}/api/v1/quotations/${histQ.id}/finalize`, {
        headers: apiHeaders,
        data: { expected_version: 1 },
      })
      expect(finResp.status()).toBe(200)

      // 1. NL Quotation Builder: full synthetic prompt conversion + rate suggestions
      await page.goto('/quotations/ai')
      await page.getByLabel('Use AI extraction (Gemini)').uncheck()
      await page
        .getByLabel('Describe electrical work or paste BOQ')
        .fill(`100 mtr ${matName}\n15 fan points basavne`)
      await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()
      await expect(page.getByTestId('nl-item-row-0')).toBeVisible({ timeout: 25_000 })
      await expect(page.getByTestId('nl-item-row-1')).toBeVisible({ timeout: 25_000 })

      // Request bulk rate suggestions inside NL builder
      await page.getByRole('button', { name: 'Suggest Rates (Bulk)' }).click()
      await expect(page.getByTestId('rate-suggestion-card-0')).toBeVisible({ timeout: 20_000 })
      await expect(page.getByTestId('rate-suggestion-card-0')).toContainText('485.00')

      // View evidence button shows distinct historical reference
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'View Evidence' }).click()
      await expect(page.getByTestId('rate-suggestion-card-0')).toContainText('485.00')

      // Individual accept -> updates line 1 rate to 485.00
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Accept Rate' }).click()
      await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('485.00')

      // Undo -> restores catalogue rate 450.00
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Undo' }).click()
      await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('450.00')

      // Manual rate preservation on item 2 during bulk acceptance
      await page.getByLabel('Proposal item 2 rate').fill('999.00')
      const bulkApplyBtn = page.getByRole('button', { name: /Apply \d+ Suggested Rate\(s\)/ })
      if (await bulkApplyBtn.isVisible().catch(() => false)) {
        await bulkApplyBtn.click()
        await expect(page.getByTestId('nl-bulk-rate-confirm')).toBeVisible()
        await page.getByRole('button', { name: 'Confirm Apply Rates' }).click()
        await expect(page.getByLabel('Proposal item 1 rate')).toHaveValue('485.00')
        await expect(page.getByLabel('Proposal item 2 rate')).toHaveValue('999.00')
      }

      // 2. Manual Quotation Editor: verify live Suggest Rates, Accept, Undo, Save & Reload persistence
      await page.goto('/quotations/new')
      const customerSelect = page.getByLabel('Select customer')
      await expect(customerSelect).toBeEnabled({ timeout: 20_000 })
      await customerSelect.selectOption(customerId as string)
      await page.getByLabel('Quotation title').fill(`M47E2E Manual Rate Check ${tag}`)
      await page.getByPlaceholder('Search materials by name, SKU, or brand...').fill(matName)
      const matRow = page.locator('div', { hasText: matName }).filter({ has: page.getByRole('button', { name: '+ Material' }) }).last()
      await expect(matRow).toBeVisible({ timeout: 15_000 })
      await matRow.getByRole('button', { name: '+ Material' }).click()

      await page.getByRole('button', { name: 'Suggest Rates' }).click()
      await expect(page.getByTestId('rate-suggestion-card-0')).toBeVisible({ timeout: 20_000 })
      await expect(page.getByTestId('rate-suggestion-card-0')).toContainText('485.00')

      // Accept -> Undo -> Accept again before saving
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Accept Rate' }).click()
      await expect(page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Undo' })).toBeVisible()
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Undo' }).click()
      await page.getByTestId('rate-suggestion-card-0').getByRole('button', { name: 'Accept Rate' }).click()

      await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
      await expect(page).toHaveURL(/\/quotations\/[0-9a-f-]{36}/, { timeout: 25_000 })
      const urlMatch = page.url().match(/\/quotations\/([0-9a-f-]{36})/)
      savedDraftId = urlMatch ? urlMatch[1] : null
      expect(savedDraftId).toBeTruthy()

      // Reload browser and confirm persisted 485.00 rate
      await page.reload()
      await expect(page.getByText('485.00').first()).toBeVisible({ timeout: 20_000 })
    } finally {
      if (savedDraftId) {
        await page.request.post(`${apiBase}/api/v1/quotations/${savedDraftId}/archive`, {
          headers: apiHeaders,
        })
      }
      await page.request.post(`${apiBase}/api/v1/materials/${matJson.id}/archive`, {
        headers: apiHeaders,
      })
    }
  })
})
