import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'

test.describe('Milestone 4.4 Natural Language Quotation Builder (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials missing in frontend/.env.e2e.',
  )

  test('generates deterministic NL proposal, persists explicit draft, survives reload, and archives test draft cleanly', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    let primaryCompanyId: string | null = null
    let createdQuotationId: string | null = null

    try {
      const { data: companies, error: lookupErr } = await supabase
        .from('companies')
        .select('id, name')
        .eq('name', PRIMARY_COMPANY_NAME)
        .limit(1)
      expect(lookupErr).toBeNull()
      primaryCompanyId = companies?.[0]?.id ?? null
      expect(primaryCompanyId).toBeTruthy()

      const { data: custList } = await supabase
        .from('customers')
        .select('id, name')
        .eq('company_id', primaryCompanyId)
        .eq('is_active', true)
        .limit(1)
      const customerId = custList?.[0]?.id
      expect(customerId).toBeTruthy()

      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }

      await page.getByLabel('Switch company').selectOption(primaryCompanyId as string)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible({ timeout: 25_000 })

      await page.goto('/quotations/ai')
      await expect(
        page.getByRole('heading', { name: /Create Quotation with AI/i }),
      ).toBeVisible({ timeout: 20_000 })

      // Keep automated Playwright E2E free of paid Gemini calls
      await page.getByLabel('Use AI extraction (Gemini)').uncheck()

      await page
        .getByLabel('Describe electrical work or paste BOQ')
        .fill(
          '100 metres of 4 Core 16 sq mm XLPE Armoured Cable Polycab\n' +
            '5 units of 32A SP MCB C-Curve 10kA Schneider\n' +
            '40% advance, valid for 30 days, GST extra',
        )
      await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()

      await expect(page.getByTestId('nl-item-row-0')).toBeVisible({ timeout: 25_000 })
      await page.getByLabel('Customer *', { exact: false }).selectOption(customerId as string)

      // Fill missing rates if any item is unmatched in live catalogue
      const itemCount = await page.locator('[data-testid^="nl-item-row-"]').count()
      for (let i = 0; i < itemCount; i += 1) {
        const rateInput = page.getByLabel(`Proposal item ${i + 1} rate`)
        const currentVal = await rateInput.inputValue()
        if (!currentVal) {
          await rateInput.fill('450.00')
        }
      }

      // Simulate one interrupted 503 submission -> verify client_request_id preserved on retry
      const seenReqIds: string[] = []
      let failOnce = true
      await page.route('**/api/v1/quotations', async (route) => {
        if (route.request().method() !== 'POST') {
          await route.fallback()
          return
        }
        const body = route.request().postDataJSON() as { client_request_id?: string }
        if (body.client_request_id) seenReqIds.push(body.client_request_id)
        if (failOnce) {
          failOnce = false
          await route.fulfill({
            status: 503,
            contentType: 'application/json',
            body: JSON.stringify({ detail: 'Simulated network interruption' }),
          })
          return
        }
        await route.fallback()
      })

      await page.getByRole('button', { name: 'Review & Create Draft' }).click()
      await expect(page.getByText(/retry request ID is preserved/i)).toBeVisible({ timeout: 15_000 })

      await page.getByRole('button', { name: 'Review & Create Draft' }).click()
      await expect(page).toHaveURL(/\/quotations\/[0-9a-f-]{36}/i, { timeout: 25_000 })
      expect(seenReqIds.length).toBe(2)
      expect(seenReqIds[0]).toBeTruthy()
      expect(seenReqIds[0]).toBe(seenReqIds[1])

      const match = page.url().match(/\/quotations\/([0-9a-f-]{36})/i)
      createdQuotationId = match?.[1] ?? null
      expect(createdQuotationId).toBeTruthy()

      await page.reload()
      await expect(page.getByTestId('quote-item-row-0')).toBeVisible({ timeout: 20_000 })

      // Verify PDF and DOCX exports work directly from the AI-generated draft
      const pdfPromise = page.waitForEvent('download', { timeout: 30_000 })
      await page.getByRole('button', { name: /Download PDF/i }).first().click()
      const pdfDl = await pdfPromise
      expect(pdfDl.suggestedFilename().toLowerCase()).toMatch(/\.pdf$/)

      const docxPromise = page.waitForEvent('download', { timeout: 30_000 })
      await page.getByRole('button', { name: /Download Word/i }).first().click()
      const docxDl = await docxPromise
      expect(docxDl.suggestedFilename().toLowerCase()).toMatch(/\.docx$/)
    } finally {
      if (createdQuotationId && primaryCompanyId) {
        await supabase.rpc('set_quotation_active_state', {
          p_company_id: primaryCompanyId,
          p_quotation_id: createdQuotationId,
          p_is_active: false,
        })
      }
    }
  })
})
