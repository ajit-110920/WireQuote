import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'

test.describe('Milestone 4.5 Intelligent Rate Suggestions (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials missing in frontend/.env.e2e.',
  )

  test('verifies Suggest Rates inside live NL Quotation Builder after migration 0024', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: companies } = await supabase
      .from('companies')
      .select('id')
      .eq('name', PRIMARY_COMPANY_NAME)
      .limit(1)
    const companyId = companies?.[0]?.id
    expect(companyId).toBeTruthy()

    // Gracefully skip if migration 0024 has not been applied to remote Supabase yet
    const { error: probeErr } = await supabase
      .from('company_rate_settings')
      .select('company_id')
      .limit(1)
    test.skip(Boolean(probeErr), 'Migration 0024 not yet applied to remote Supabase.')

    await signInViaUI(page, liveConfig.email, liveConfig.password)
    if (!page.url().includes('/dashboard')) {
      await page.goto('/dashboard')
    }
    await page.getByLabel('Switch company').selectOption(companyId as string)
    await expect(page.getByRole('heading', { name: PRIMARY_COMPANY_NAME })).toBeVisible({
      timeout: 25_000,
    })

    await page.goto('/quotations/ai')
    await page.getByLabel('Use AI extraction (Gemini)').uncheck()
    await page
      .getByLabel('Describe electrical work or paste BOQ')
      .fill('100 metres of 4 Core 16 sq mm XLPE Armoured Cable Polycab')
    await page.getByRole('button', { name: 'Generate Quotation Proposal' }).click()
    await expect(page.getByTestId('nl-item-row-0')).toBeVisible({ timeout: 25_000 })

    await page.getByRole('button', { name: 'Suggest Rates (Bulk)' }).click()
    await expect(page.getByTestId('rate-suggestion-card-0')).toBeVisible({ timeout: 20_000 })
  })
})
