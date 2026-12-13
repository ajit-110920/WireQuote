import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'
const DEDICATED_BROWSER_CUSTOMER = 'WireQuote E2E Browser Customer'
const DEDICATED_BROWSER_CUSTOMER_EDITED = 'WireQuote E2E Browser Customer Edited'
const PAGINATE_NAMES = Array.from(
  { length: 10 },
  (_, index) => `WireQuote E2E Paginate ${String(index + 1).padStart(2, '0')}`,
)

test.describe('Milestone 3.1 Customers E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies live customer CRUD/reuse, search, filtering, pagination, archive/restore, persistence, and multi-company isolation against real Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: userData } = await supabase.auth.getUser()
    const userId = userData.user?.id
    expect(userId).toBeTruthy()

    const runCity = `City-${String(Date.now()).slice(-4)}`
    let dedicatedCustomerId: string | null = null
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

      // Ensure deterministic reusable pagination records exist (created once, reused across runs)
      const { data: existingPaginate, error: paginateLookupError } = await supabase
        .from('customers')
        .select('id, name, is_active')
        .eq('company_id', primaryCompanyId)
        .in('name', PAGINATE_NAMES)
      expect(paginateLookupError).toBeNull()

      const existingPaginateMap = new Map(
        (existingPaginate ?? []).map(
          (row: { id: string; name: string; is_active: boolean }) => [row.name, row],
        ),
      )

      const missingPaginateRows = PAGINATE_NAMES.filter(
        (name) => !existingPaginateMap.has(name),
      ).map((name, idx) => ({
        company_id: primaryCompanyId,
        customer_type: idx % 2 === 0 ? 'individual' : 'business',
        name,
        city: 'Pune',
        country: 'India',
        created_by: userId,
      }))

      if (missingPaginateRows.length > 0) {
        const { error: insertPaginateError } = await supabase
          .from('customers')
          .insert(missingPaginateRows)
        expect(insertPaginateError).toBeNull()
      }

      // Ensure reusable dedicated browser customer is active and normalized if it already exists
      const { data: dedicatedRows, error: dedicatedLookupError } = await supabase
        .from('customers')
        .select('id, name, is_active')
        .eq('company_id', primaryCompanyId)
        .in('name', [DEDICATED_BROWSER_CUSTOMER, DEDICATED_BROWSER_CUSTOMER_EDITED])
        .limit(1)
      expect(dedicatedLookupError).toBeNull()

      if (dedicatedRows && dedicatedRows.length > 0) {
        dedicatedCustomerId = dedicatedRows[0].id
        const { error: resetError } = await supabase
          .from('customers')
          .update({
            name: DEDICATED_BROWSER_CUSTOMER,
            customer_type: 'business',
            business_name: 'E2E Electrical Infra',
            city: 'Bengaluru',
            is_active: true,
          })
          .eq('id', dedicatedCustomerId)
          .eq('company_id', primaryCompanyId)
        expect(resetError).toBeNull()
      }

      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }

      // Select Primary E2E company explicitly so personal companies are never touched
      await page
        .getByLabel('Switch company')
        .selectOption(primaryCompanyId as string)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible()

      await page.getByRole('link', { name: 'Open Customers' }).click()
      await expect(page).toHaveURL(/\/customers/)

      // Verify pagination (>= 11 total customers in Primary E2E company once created/seeded)
      if (!dedicatedCustomerId) {
        // First run: create the dedicated browser customer via UI
        await page.getByRole('button', { name: 'Add Customer' }).first().click()
        await page.getByRole('button', { name: 'business' }).click()
        await page
          .getByLabel(/Primary customer \/ display name/i)
          .fill(DEDICATED_BROWSER_CUSTOMER)
        await page.getByLabel(/Business name/i).fill('E2E Electrical Infra')
        await page.getByLabel(/City/i).fill('Bengaluru')
        await page.getByRole('button', { name: 'Create Customer' }).click()

        await expect(
          page.getByText(`Customer "${DEDICATED_BROWSER_CUSTOMER}" added.`),
        ).toBeVisible({ timeout: 15_000 })

        const { data: createdRows, error: createdLookupError } = await supabase
          .from('customers')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('name', DEDICATED_BROWSER_CUSTOMER)
          .limit(1)
        expect(createdLookupError).toBeNull()
        dedicatedCustomerId = createdRows?.[0]?.id ?? null
        expect(dedicatedCustomerId).toBeTruthy()
      } else {
        // Verify validation guard on Add Customer modal without accumulating extra records
        await page.getByRole('button', { name: 'Add Customer' }).first().click()
        await page.getByRole('button', { name: 'Create Customer' }).click()
        await expect(
          page.getByText('Customer name is required (max 160 characters).'),
        ).toBeVisible()
        await page.getByRole('button', { name: 'Cancel' }).click()
      }

      // Pagination across real Supabase rows
      await expect(page.getByText(/Page 1 of [2-9]\d*/)).toBeVisible({
        timeout: 20_000,
      })
      await page.getByRole('button', { name: 'Next' }).click()
      await expect(page.getByText(/Page 2 of [2-9]\d*/)).toBeVisible({
        timeout: 20_000,
      })
      await page.getByRole('button', { name: 'Previous' }).click()
      await expect(page.getByText(/Page 1 of [2-9]\d*/)).toBeVisible({
        timeout: 20_000,
      })

      // Filter by business type + search dedicated record & edit
      await page.getByLabel(/Filter by customer type/i).selectOption('business')
      await page
        .getByLabel(/Search customers/i)
        .fill(DEDICATED_BROWSER_CUSTOMER)
      await expect(
        page.getByRole('button', { name: DEDICATED_BROWSER_CUSTOMER, exact: true }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'Edit' }).first().click()
      await page
        .getByLabel(/Primary customer \/ display name/i)
        .fill(DEDICATED_BROWSER_CUSTOMER_EDITED)
      await page.getByLabel(/^City$/i).fill(runCity)
      await page.getByRole('button', { name: 'Save Customer' }).click()
      await expect(
        page.getByText(`Customer "${DEDICATED_BROWSER_CUSTOMER_EDITED}" updated.`),
      ).toBeVisible({ timeout: 20_000 })

      // Persistence check after reload
      await page.reload()
      await page
        .getByLabel(/Search customers/i)
        .fill(DEDICATED_BROWSER_CUSTOMER_EDITED)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_CUSTOMER_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await expect(page.getByText(runCity)).toBeVisible({ timeout: 20_000 })

      // Switch to Secondary E2E company -> Primary's customer must not appear
      await page
        .getByLabel('Switch company')
        .selectOption(secondaryCompanyId as string)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_CUSTOMER_EDITED,
          exact: true,
        }),
      ).not.toBeVisible({ timeout: 20_000 })

      // Switch back to Primary E2E company, archive, verify under Archived, and restore
      await page
        .getByLabel('Switch company')
        .selectOption(primaryCompanyId as string)
      await page
        .getByLabel(/Search customers/i)
        .fill(DEDICATED_BROWSER_CUSTOMER_EDITED)
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_CUSTOMER_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Archive Customer' }).click()
      await page.getByRole('button', { name: 'Confirm Archive' }).click()
      await expect(
        page.getByText(
          `Customer "${DEDICATED_BROWSER_CUSTOMER_EDITED}" archived.`,
        ),
      ).toBeVisible({ timeout: 20_000 })

      await page.getByLabel(/Filter by status/i).selectOption('archived')
      await expect(
        page.getByRole('button', {
          name: DEDICATED_BROWSER_CUSTOMER_EDITED,
          exact: true,
        }),
      ).toBeVisible({ timeout: 20_000 })
      await page.getByRole('button', { name: 'View' }).first().click()
      await page.getByRole('button', { name: 'Restore Customer' }).click()
      await expect(
        page.getByText(
          `Customer "${DEDICATED_BROWSER_CUSTOMER_EDITED}" restored.`,
        ),
      ).toBeVisible({ timeout: 20_000 })
    } finally {
      // Restore normalized name/city on the dedicated test record so repeated runs start cleanly without accumulating rows
      if (dedicatedCustomerId && primaryCompanyId) {
        await supabase
          .from('customers')
          .update({
            name: DEDICATED_BROWSER_CUSTOMER,
            city: 'Bengaluru',
            is_active: true,
          })
          .eq('id', dedicatedCustomerId)
          .eq('company_id', primaryCompanyId)
      }
    }
  })
})
