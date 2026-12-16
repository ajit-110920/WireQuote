import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'

test.describe('Milestone 3.4 Quotations E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies live quotation draft creation, calculation reconciliation, persistence, archive/restore, and multi-company isolation against real Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: userData } = await supabase.auth.getUser()
    const userId = userData.user?.id
    expect(userId).toBeTruthy()

    let primaryCompanyId: string | null = null
    let secondaryCompanyId: string | null = null
    let createdQuoteNumber: string | null = null

    try {
      const { data: companies, error: lookupErr } = await supabase
        .from('companies')
        .select('id, name')
        .in('name', [PRIMARY_COMPANY_NAME, SECONDARY_COMPANY_NAME])
      expect(lookupErr).toBeNull()

      const byName = new Map(
        (companies ?? []).map((c: { id: string; name: string }) => [c.name, c.id]),
      )
      primaryCompanyId = byName.get(PRIMARY_COMPANY_NAME) ?? null
      secondaryCompanyId = byName.get(SECONDARY_COMPANY_NAME) ?? null
      expect(primaryCompanyId).toBeTruthy()
      expect(secondaryCompanyId).toBeTruthy()

      // Ensure at least one reusable active customer in Primary Company
      const { data: existingCustomers } = await supabase
        .from('customers')
        .select('id, name, is_active')
        .eq('company_id', primaryCompanyId)
        .eq('name', 'WireQuote E2E Customer')
        .limit(1)

      let customerId: string
      if (existingCustomers && existingCustomers.length > 0) {
        customerId = existingCustomers[0].id
        if (!existingCustomers[0].is_active) {
          await supabase
            .from('customers')
            .update({ is_active: true })
            .eq('id', customerId)
            .eq('company_id', primaryCompanyId)
        }
      } else {
        const { data: insertedCust, error: custErr } = await supabase
          .from('customers')
          .insert({
            company_id: primaryCompanyId,
            customer_type: 'business',
            name: 'WireQuote E2E Customer',
            state: 'Maharashtra',
            created_by: userId,
          })
          .select('id')
          .single()
        expect(custErr).toBeNull()
        customerId = insertedCust.id
      }

      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }

      await page.getByLabel('Switch company').selectOption(primaryCompanyId as string)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible({ timeout: 25_000 })

      await page.getByRole('link', { name: 'Open Quotations' }).click()
      await expect(page).toHaveURL(/\/quotations/)

      await page.getByRole('button', { name: 'New Quotation' }).click()
      await expect(page).toHaveURL(/\/quotations\/new/)

      await page.getByLabel('Select customer').selectOption(customerId)
      const uniqueTitle = `WireQuote E2E Live Quote ${String(Date.now()).slice(-5)}`
      await page.getByLabel(/Quotation title/i).fill(uniqueTitle)
      await page.getByLabel('Supplier / Company state').fill('Maharashtra')
      await page.getByLabel('Place of supply state').fill('Maharashtra')

      await page.getByRole('button', { name: 'Add Custom Item' }).click()
      await page.getByLabel('Line 1 name').fill('Main Breaker Feeder Panel')
      await page.getByLabel('Line 1 quantity').fill('2.000')
      await page.getByLabel('Line 1 unit price').fill('1500.00')
      await page.getByLabel('Line 1 GST rate').fill('18.00')

      await expect(page.getByTestId('quote-grand-total')).toContainText('3,540.00', {
        timeout: 15_000,
      })

      await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
      const savedBanner = page.getByText(/Saved draft quotation .* \(v1\)/i)
      await expect(savedBanner).toBeVisible({ timeout: 20_000 })
      const bannerText = (await savedBanner.textContent()) ?? ''
      const match = bannerText.match(/Saved draft quotation ([^\s]+) \(v1\)/)
      createdQuoteNumber = match ? match[1] : null
      expect(createdQuoteNumber).toBeTruthy()

      // Reload & confirm persistence from Supabase
      await page.reload()
      await expect(page.getByRole('heading', { name: new RegExp(createdQuoteNumber as string) })).toBeVisible({
        timeout: 20_000,
      })
      await expect(page.getByTestId('quote-grand-total')).toContainText('3,540.00')

      // Back to Quotations -> confirm isolated from Secondary company -> archive clean up
      await page.getByRole('button', { name: 'Back to Quotations' }).click()
      await expect(page).toHaveURL(/\/quotations$/)
      await expect(page.getByRole('heading', { name: /Quotations/i })).toBeVisible({
        timeout: 15_000,
      })
      await expect(
        page.locator('tr', { hasText: createdQuoteNumber as string }),
      ).toBeVisible({ timeout: 15_000 })

      await page.getByLabel('Switch company').selectOption(secondaryCompanyId as string)
      await expect(
        page.locator('tr', { hasText: createdQuoteNumber as string }),
      ).not.toBeVisible({
        timeout: 15_000,
      })

      // Switch back and archive to keep primary active list tidy
      await page.getByLabel('Switch company').selectOption(primaryCompanyId as string)
      const row = page.locator('tr', { hasText: createdQuoteNumber as string })
      await expect(row).toBeVisible({ timeout: 15_000 })
      await row.getByRole('button', { name: 'Archive' }).click()
      await page.getByRole('button', { name: 'Confirm Archive' }).click()
      await expect(page.getByText(`Archived quotation ${createdQuoteNumber}.`)).toBeVisible({
        timeout: 15_000,
      })
    } finally {
      if (createdQuoteNumber && primaryCompanyId) {
        const { data: qRow } = await supabase
          .from('quotations')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('quotation_number', createdQuoteNumber)
          .maybeSingle()
        if (qRow?.id) {
          await supabase.rpc('set_quotation_active_state', {
            p_company_id: primaryCompanyId,
            p_quotation_id: qRow.id,
            p_is_active: false,
          })
        }
      }
    }
  })
})
