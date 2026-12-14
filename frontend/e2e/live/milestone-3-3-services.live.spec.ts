import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'
const DEDICATED_BROWSER_SERVICE = 'WireQuote E2E Browser Service'
const DEDICATED_BROWSER_SERVICE_EDITED = 'WireQuote E2E Browser Service Edited'
const DEDICATED_SKU = 'WQ-E2E-BROWSER-SRV'
const PAGINATE_SRV_NAMES = Array.from(
  { length: 10 },
  (_, index) => `WireQuote E2E Paginate Srv ${String(index + 1).padStart(2, '0')}`,
)

test.describe('Milestone 3.3 Labour & Services E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies live services CRUD/reuse, Decimal precision, search, filters, pagination, archive/restore, and multi-company isolation against real Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: userData } = await supabase.auth.getUser()
    const userId = userData.user?.id
    expect(userId).toBeTruthy()

    const nowMs = Date.now()
    const centsA = (Math.floor(nowMs / 10) % 9) + 1
    const centsB = (nowMs % 8) + 1
    const runSellingPrice = `540.${centsA}${centsB}`
    let dedicatedServiceId: string | null = null
    let primaryCompanyId: string | null = null
    let secondaryCompanyId: string | null = null

    try {
      const { data: companies, error: lookupError } = await supabase
        .from('companies')
        .select('id, name')
        .in('name', [PRIMARY_COMPANY_NAME, SECONDARY_COMPANY_NAME])

      expect(lookupError).toBeNull()
      const byName = new Map(
        (companies ?? []).map((c: { id: string; name: string }) => [c.name, c.id]),
      )
      primaryCompanyId = byName.get(PRIMARY_COMPANY_NAME) ?? null
      secondaryCompanyId = byName.get(SECONDARY_COMPANY_NAME) ?? null

      expect(primaryCompanyId).toBeTruthy()
      expect(secondaryCompanyId).toBeTruthy()

      // Ensure starter service categories & shared units exist (zero fabricated services)
      const { error: bootErr } = await supabase.rpc(
        'seed_default_service_catalog_metadata',
        { p_company_id: primaryCompanyId },
      )
      expect(bootErr).toBeNull()

      // Ensure deterministic reusable pagination records exist
      const { data: existingPaginate } = await supabase
        .from('services')
        .select('id, name')
        .eq('company_id', primaryCompanyId)
        .in('name', PAGINATE_SRV_NAMES)

      const existingNames = new Set(
        (existingPaginate ?? []).map((r: { name: string }) => r.name),
      )
      const missingRows = PAGINATE_SRV_NAMES.filter(
        (name) => !existingNames.has(name),
      ).map((name) => ({
        company_id: primaryCompanyId,
        name,
        selling_price: '250.00',
        gst_rate: '18.00',
        created_by: userId,
      }))

      if (missingRows.length > 0) {
        const { error: insertErr } = await supabase
          .from('services')
          .insert(missingRows)
        expect(insertErr).toBeNull()
      }

      const { data: dedicatedRows } = await supabase
        .from('services')
        .select('id, name, is_active')
        .eq('company_id', primaryCompanyId)
        .eq('service_code', DEDICATED_SKU)
        .limit(1)

      if (dedicatedRows && dedicatedRows.length > 0) {
        dedicatedServiceId = dedicatedRows[0].id
        await supabase
          .from('services')
          .update({
            name: DEDICATED_BROWSER_SERVICE,
            selling_price: '450.00',
            is_active: true,
          })
          .eq('id', dedicatedServiceId)
          .eq('company_id', primaryCompanyId)
      }

      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }

      await page
        .getByLabel('Switch company')
        .selectOption(primaryCompanyId as string)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible({ timeout: 25_000 })

      await page.getByRole('link', { name: 'Open Services Catalogue' }).click()
      await expect(page).toHaveURL(/\/services/)

      if (!dedicatedServiceId) {
        await page.getByRole('button', { name: 'Add Service' }).first().click()
        await page.getByLabel(/Service name/i).fill(DEDICATED_BROWSER_SERVICE)
        await page.getByLabel(/Service code/i).fill(DEDICATED_SKU)
        await page.getByLabel(/Internal cost/i).fill('290.25')
        await page.getByLabel(/Selling rate/i).fill('450.00')
        await page.getByRole('button', { name: 'Create Service' }).click()
        await expect(
          page.getByText(`Service "${DEDICATED_BROWSER_SERVICE}" added.`),
        ).toBeVisible({ timeout: 20_000 })

        const { data: createdRows } = await supabase
          .from('services')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('service_code', DEDICATED_SKU)
          .limit(1)
        dedicatedServiceId = createdRows?.[0]?.id ?? null
        expect(dedicatedServiceId).toBeTruthy()
      }

      // Verify pagination (>= 11 rows)
      await expect(page.getByText(/Page 1 of [2-9]\d*/)).toBeVisible({
        timeout: 20_000,
      })
      await page.getByRole('button', { name: 'Next' }).click()
      await expect(page.getByText(/Page 2 of [2-9]\d*/)).toBeVisible({
        timeout: 20_000,
      })
      await page.getByRole('button', { name: 'Previous' }).click()

      // Search service code + edit rate
      await page.getByLabel(/Search services/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', { name: DEDICATED_BROWSER_SERVICE, exact: true }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'Edit' }).first().click()
      await page
        .getByLabel(/Service name/i)
        .fill(DEDICATED_BROWSER_SERVICE_EDITED)
      await page.getByLabel(/Selling rate/i).fill(runSellingPrice)
      await page.getByRole('button', { name: 'Save Service' }).click()
      await expect(
        page.getByText(`Service "${DEDICATED_BROWSER_SERVICE_EDITED}" updated.`),
      ).toBeVisible({ timeout: 20_000 })

      // Persistence after reload
      await page.reload()
      await page.getByLabel(/Search services/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_SERVICE_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await expect(page.getByText(new RegExp(runSellingPrice))).toBeVisible({
        timeout: 20_000,
      })

      // Switch to Secondary company -> Primary's service must not appear
      await page
        .getByLabel('Switch company')
        .selectOption(secondaryCompanyId as string)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_SERVICE_EDITED,
          exact: true,
        }),
      ).not.toBeVisible({ timeout: 20_000 })

      // Switch back, archive, verify Archived filter, restore
      await page
        .getByLabel('Switch company')
        .selectOption(primaryCompanyId as string)
      await page.getByLabel(/Search services/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_SERVICE_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Archive Service' }).click()
      await page.getByRole('button', { name: 'Confirm Archive' }).click()
      await expect(
        page.getByText(`Service "${DEDICATED_BROWSER_SERVICE_EDITED}" archived.`),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByLabel(/Filter by status/i).selectOption('archived')
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_SERVICE_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Restore Service' }).click()
      await expect(
        page.getByText(`Service "${DEDICATED_BROWSER_SERVICE_EDITED}" restored.`),
      ).toBeVisible({ timeout: 20_000 })
    } finally {
      if (dedicatedServiceId && primaryCompanyId) {
        await supabase
          .from('services')
          .update({
            name: DEDICATED_BROWSER_SERVICE,
            selling_price: '450.00',
            is_active: true,
          })
          .eq('id', dedicatedServiceId)
          .eq('company_id', primaryCompanyId)
      }
    }
  })
})
