import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'
const DEDICATED_BROWSER_MATERIAL = 'WireQuote E2E Browser Material'
const DEDICATED_BROWSER_MATERIAL_EDITED = 'WireQuote E2E Browser Material Edited'
const DEDICATED_SKU = 'WQ-E2E-BROWSER-MAT'
const PAGINATE_MAT_NAMES = Array.from(
  { length: 10 },
  (_, index) => `WireQuote E2E Paginate Mat ${String(index + 1).padStart(2, '0')}`,
)

test.describe('Milestone 3.2 Products & Materials E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies live materials CRUD/reuse, Decimal precision, search, filters, pagination, archive/restore, and multi-company isolation against real Supabase', async ({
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
    const runSellingPrice = `499.${centsA}${centsB}`
    let dedicatedMaterialId: string | null = null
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

      // Ensure starter categories & units exist (idempotent RPC, zero fabricated materials)
      const { error: bootErr } = await supabase.rpc(
        'seed_default_material_catalog_metadata',
        { p_company_id: primaryCompanyId },
      )
      expect(bootErr).toBeNull()

      // Ensure deterministic reusable pagination records exist
      const { data: existingPaginate } = await supabase
        .from('materials')
        .select('id, name')
        .eq('company_id', primaryCompanyId)
        .in('name', PAGINATE_MAT_NAMES)

      const existingNames = new Set(
        (existingPaginate ?? []).map((r: { name: string }) => r.name),
      )
      const missingRows = PAGINATE_MAT_NAMES.filter(
        (name) => !existingNames.has(name),
      ).map((name, idx) => ({
        company_id: primaryCompanyId,
        name,
        brand: idx % 2 === 0 ? 'E2E-Havells' : 'E2E-Polycab',
        selling_price: '125.00',
        gst_rate: '18.00',
        created_by: userId,
      }))

      if (missingRows.length > 0) {
        const { error: insertErr } = await supabase
          .from('materials')
          .insert(missingRows)
        expect(insertErr).toBeNull()
      }

      const { data: dedicatedRows } = await supabase
        .from('materials')
        .select('id, name, is_active')
        .eq('company_id', primaryCompanyId)
        .eq('material_code', DEDICATED_SKU)
        .limit(1)

      if (dedicatedRows && dedicatedRows.length > 0) {
        dedicatedMaterialId = dedicatedRows[0].id
        await supabase
          .from('materials')
          .update({
            name: DEDICATED_BROWSER_MATERIAL,
            brand: 'E2E-Polycab',
            selling_price: '450.00',
            is_active: true,
          })
          .eq('id', dedicatedMaterialId)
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

      await page.getByRole('link', { name: 'Open Materials Catalogue' }).click()
      await expect(page).toHaveURL(/\/products/)

      if (!dedicatedMaterialId) {
        await page.getByRole('button', { name: 'Add Material' }).first().click()
        await page.getByLabel(/Material name/i).fill(DEDICATED_BROWSER_MATERIAL)
        await page.getByLabel(/SKU \/ Material code/i).fill(DEDICATED_SKU)
        await page.getByLabel(/^Brand$/i).fill('E2E-Polycab')
        await page.getByLabel(/Purchase price/i).fill('320.25')
        await page.getByLabel(/Selling price/i).fill('450.00')
        await page.getByRole('button', { name: 'Create Material' }).click()
        await expect(
          page.getByText(`Material "${DEDICATED_BROWSER_MATERIAL}" added.`),
        ).toBeVisible({ timeout: 20_000 })

        const { data: createdRows } = await supabase
          .from('materials')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('material_code', DEDICATED_SKU)
          .limit(1)
        dedicatedMaterialId = createdRows?.[0]?.id ?? null
        expect(dedicatedMaterialId).toBeTruthy()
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

      // Filter by brand + search SKU + edit price
      await page.getByLabel(/Filter by brand/i).selectOption('E2E-Polycab')
      await page.getByLabel(/Search materials/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', { name: DEDICATED_BROWSER_MATERIAL, exact: true }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'Edit' }).first().click()
      await page
        .getByLabel(/Material name/i)
        .fill(DEDICATED_BROWSER_MATERIAL_EDITED)
      await page.getByLabel(/Selling price/i).fill(runSellingPrice)
      await page.getByRole('button', { name: 'Save Material' }).click()
      await expect(
        page.getByText(`Material "${DEDICATED_BROWSER_MATERIAL_EDITED}" updated.`),
      ).toBeVisible({ timeout: 20_000 })

      // Persistence after reload
      await page.reload()
      await page.getByLabel(/Search materials/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_MATERIAL_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await expect(page.getByText(new RegExp(runSellingPrice))).toBeVisible({
        timeout: 20_000,
      })

      // Switch to Secondary company -> Primary's material must not appear
      await page
        .getByLabel('Switch company')
        .selectOption(secondaryCompanyId as string)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_MATERIAL_EDITED,
          exact: true,
        }),
      ).not.toBeVisible({ timeout: 20_000 })

      // Switch back, archive, verify Archived filter, restore
      await page
        .getByLabel('Switch company')
        .selectOption(primaryCompanyId as string)
      await page.getByLabel(/Search materials/i).fill(DEDICATED_SKU)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_MATERIAL_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Archive Material' }).click()
      await page.getByRole('button', { name: 'Confirm Archive' }).click()
      await expect(
        page.getByText(`Material "${DEDICATED_BROWSER_MATERIAL_EDITED}" archived.`),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByLabel(/Filter by status/i).selectOption('archived')
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_MATERIAL_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Restore Material' }).click()
      await expect(
        page.getByText(`Material "${DEDICATED_BROWSER_MATERIAL_EDITED}" restored.`),
      ).toBeVisible({ timeout: 20_000 })
    } finally {
      if (dedicatedMaterialId && primaryCompanyId) {
        await supabase
          .from('materials')
          .update({
            name: DEDICATED_BROWSER_MATERIAL,
            selling_price: '450.00',
            is_active: true,
          })
          .eq('id', dedicatedMaterialId)
          .eq('company_id', primaryCompanyId)
      }
    }
  })
})
