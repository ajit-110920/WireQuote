import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'

test.describe('Milestone 3.6 Quotation Management & Lifecycle E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies dashboard metrics, finalize immutable snapshot, payment balance statement, and revision against live Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)

    // Skip clearly until remote migrations 0012 and 0013 are applied
    const [{ error: err12 }, { error: err13 }] = await Promise.all([
      supabase.from('quotation_payments').select('id').limit(1),
      supabase.from('quotation_document_snapshots').select('id').limit(1),
    ])
    test.skip(
      Boolean(err12 || err13),
      'Migrations 0012 and 0013 must be applied in Supabase before running live Milestone 3.6 E2E.',
    )

    const { data: companies } = await supabase
      .from('companies')
      .select('id, name')
      .eq('name', PRIMARY_COMPANY_NAME)
      .limit(1)
    const companyId = companies?.[0]?.id
    expect(companyId).toBeTruthy()

    await signInViaUI(page, liveConfig.email, liveConfig.password)
    if (!page.url().includes('/dashboard')) {
      await page.goto('/dashboard')
    }

    await page.getByLabel('Switch company').selectOption(companyId as string)
    await expect(
      page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
    ).toBeVisible({ timeout: 25_000 })

    // Verify Dashboard real quotation metrics section
    await expect(
      page.getByText('Quotation Pipeline & Collections Overview'),
    ).toBeVisible({ timeout: 20_000 })

    // Verify Company Settings timezone control
    await page.getByRole('link', { name: 'Company Settings', exact: true }).click()
    await expect(page.getByLabel('Company Business Timezone')).toBeVisible()

    // Navigate to Quotations & create a live quotation with Requested Advance -> Finalize -> Payment
    await page.getByRole('link', { name: 'Quotations', exact: true }).click()
    await page.getByRole('button', { name: 'New Quotation' }).click()
    await expect(page.getByRole('heading', { name: 'Quotation Builder' })).toBeVisible()

    const custSelect = page.getByLabel('Select customer')
    await expect(custSelect).toBeEnabled({ timeout: 15_000 })
    const custVal = await custSelect.evaluate((el) => {
      const sel = el as HTMLSelectElement
      return sel.options.length > 1 ? sel.options[1].value : ''
    })
    expect(custVal).toBeTruthy()
    await custSelect.selectOption(custVal)

    await page.getByLabel(/Quotation title/i).fill(`Live M36 Workflow ${Date.now()}`)
    await page.getByRole('button', { name: 'Add Custom Item' }).click()
    await page.getByLabel('Line 1 name').fill('Modular Panel Distribution Board')
    await page.getByLabel('Line 1 unit price').fill('1000.00')
    await page.getByLabel('Requested advance type').selectOption('percentage')
    await page.getByLabel('Requested advance value').fill('40.00')

    await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
    await expect(page.getByText(/Lifecycle, Snapshot & Revisions/i)).toBeVisible({
      timeout: 20_000,
    })

    await page.getByRole('button', { name: /Finalize & Mark Sent/i }).click()
    await page.getByRole('button', { name: /Confirm Finalize & Lock/i }).click()
    await expect(page.getByTestId('quote-status-badge')).toHaveText('sent', {
      timeout: 25_000,
    })
    await expect(page.getByText('Immutable Snapshot Locked')).toBeVisible()

    await page.getByRole('spinbutton', { name: 'Amount' }).fill('400.00')
    await page.getByRole('button', { name: 'Record Payment' }).click()
    await expect(page.getByTestId('quote-total-received')).toContainText('400.00', {
      timeout: 15_000,
    })

    await page.getByRole('button', { name: 'Balance Statement Preview' }).click()
    await expect(
      page.getByRole('dialog').getByText(/Recorded Payment & Reversal Ledger/i),
    ).toBeVisible({ timeout: 15_000 })
    await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()
  })
})
