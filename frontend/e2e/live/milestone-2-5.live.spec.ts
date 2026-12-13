import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'
import {
  createOversizedPngFile,
  createUnsupportedSvgFile,
  createValidPngFile,
} from '../fixtures/test-assets'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'

interface CompanyRow {
  id: string
  name: string
  logo_path: string | null
}

test.describe('Milestone 2.5 E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies auth, onboarding, 12% tax rate, profile edit, private logo replacement/cleanup, multi-company switching, and logout against real Supabase', async ({
    page,
  }) => {
    test.setTimeout(180_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    let primaryCompanyId: string | null = null
    let secondaryCompanyId: string | null = null
    const uploadedPathsToCleanup = new Set<string>()

    try {
      // Discover any existing dedicated E2E companies for repeatability (avoid accumulating new companies on every run)
      const { data: existingCompanies, error: lookupError } = await supabase
        .from('companies')
        .select('id, name, logo_path')
        .in('name', [PRIMARY_COMPANY_NAME, SECONDARY_COMPANY_NAME])

      expect(lookupError).toBeNull()
      const byName = new Map<string, CompanyRow>(
        ((existingCompanies ?? []) as CompanyRow[]).map((c) => [c.name, c]),
      )
      primaryCompanyId = byName.get(PRIMARY_COMPANY_NAME)?.id ?? null
      secondaryCompanyId = byName.get(SECONDARY_COMPANY_NAME)?.id ?? null

      // 1. Protected route enforcement when signed out
      await page.goto('/dashboard')
      await expect(page).toHaveURL(/\/login\?next=/)

      // 2. Sign in with dedicated pre-verified test user
      await signInViaUI(page, liveConfig.email, liveConfig.password)

      // 3. Create Primary E2E company if first run; otherwise verify validation & select Primary
      if (!primaryCompanyId) {
        if (!page.url().includes('/onboarding')) {
          await page.goto('/onboarding')
        }
        await page.getByLabel(/Company name/i).fill(PRIMARY_COMPANY_NAME)
        const taxInput = page.getByLabel(/Default tax rate/i)
        await taxInput.fill('12')
        await taxInput.focus()
        const box = await taxInput.boundingBox()
        if (box) {
          await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
          await page.mouse.wheel(0, 240)
        }
        await expect(taxInput).toHaveValue('12')
        await page.getByLabel(/Quote prefix/i).fill('E2P-')
        await page
          .getByRole('button', { name: 'Create Company Workspace' })
          .click()

        await expect(page).toHaveURL(/\/dashboard/, { timeout: 20_000 })
        await expect(
          page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
        ).toBeVisible()
        await expect(page.getByText('12%')).toBeVisible()

        const { data: createdRows } = await supabase
          .from('companies')
          .select('id')
          .eq('name', PRIMARY_COMPANY_NAME)
          .limit(1)
        primaryCompanyId = createdRows?.[0]?.id ?? null
      } else {
        if (!page.url().includes('/dashboard')) {
          await page.goto('/dashboard')
        }
        await expect(page).toHaveURL(/\/dashboard/, { timeout: 25_000 })
        await expect(page.getByRole('button', { name: 'Sign out' }).first()).toBeVisible({
          timeout: 30_000,
        })
        const switcher = page.getByLabel('Switch company')
        if (await switcher.isVisible()) {
          await switcher.selectOption(primaryCompanyId)
        }
        await expect(
          page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
        ).toBeVisible({ timeout: 30_000 })
      }

      expect(primaryCompanyId).toBeTruthy()
      const companyId = primaryCompanyId as string

      // 4. Edit Primary company profile (including 12% wheel regression) & verify persistence
      await page.getByRole('link', { name: 'Manage Company Settings' }).click()
      await expect(page).toHaveURL(/\/settings\/company/)

      const settingsTaxInput = page.getByLabel(/Default tax rate/i)
      await settingsTaxInput.fill('12')
      await settingsTaxInput.focus()
      await settingsTaxInput.dispatchEvent('wheel', { deltaY: 120 })
      await expect(settingsTaxInput).toHaveValue('12')

      await page.getByLabel(/Phone/i).fill('+1 555 0188')
      await page.getByLabel(/Quote prefix/i).fill('E2P-')
      await page.getByRole('button', { name: 'Save Company Profile' }).click()
      await expect(page.getByText('Company profile updated.')).toBeVisible({
        timeout: 15_000,
      })

      await page.reload()
      await expect(page.getByLabel(/Phone/i)).toHaveValue('+1 555 0188', {
        timeout: 25_000,
      })
      await expect(page.getByLabel(/Default tax rate/i)).toHaveValue('12')

      // 5. Reject unsupported file type & > 2 MB file before storage upload
      const fileInput = page.getByLabel(/Select logo image/i)
      await fileInput.setInputFiles(createUnsupportedSvgFile())
      await expect(
        page.getByText('Logo must be a PNG, JPEG, or WebP image.'),
      ).toBeVisible()

      await fileInput.setInputFiles(createOversizedPngFile())
      await expect(
        page.getByText('Logo file size must not exceed 2 MB.'),
      ).toBeVisible()

      // Clean any leftover objects from an earlier interrupted run before verifying replacement
      const { data: preList } = await supabase.storage
        .from('company-assets')
        .list(`${companyId}/logo`)
      if (preList && preList.length > 0) {
        await supabase.storage
          .from('company-assets')
          .remove(preList.map((f) => `${companyId}/logo/${f.name}`))
      }

      // 6. Upload Logo 1 and verify object exists in private company-assets bucket
      await fileInput.setInputFiles(createValidPngFile('e2e-logo-1.png'))
      await page.getByRole('button', { name: 'Upload Logo' }).click()
      await expect(
        page.getByText('Company logo updated in private storage.'),
      ).toBeVisible({ timeout: 35_000 })

      const { data: listAfterFirst, error: listErr1 } = await supabase.storage
        .from('company-assets')
        .list(`${companyId}/logo`)
      expect(listErr1).toBeNull()
      expect(listAfterFirst?.length).toBe(1)
      const firstLogoFilename = listAfterFirst![0].name
      uploadedPathsToCleanup.add(`${companyId}/logo/${firstLogoFilename}`)

      // 7. Replace with Logo 2 and verify Logo 1 was deleted from Supabase Storage
      await fileInput.setInputFiles(createValidPngFile('e2e-logo-2.png'))
      await page.getByRole('button', { name: 'Upload Logo' }).click()
      await expect(
        page.getByText('Company logo updated in private storage.'),
      ).toBeVisible({ timeout: 35_000 })

      const { data: listAfterSecond, error: listErr2 } = await supabase.storage
        .from('company-assets')
        .list(`${companyId}/logo`)
      expect(listErr2).toBeNull()
      expect(listAfterSecond?.length).toBe(1)
      const secondLogoFilename = listAfterSecond![0].name
      expect(secondLogoFilename).not.toBe(firstLogoFilename)
      uploadedPathsToCleanup.delete(`${companyId}/logo/${firstLogoFilename}`)
      uploadedPathsToCleanup.add(`${companyId}/logo/${secondLogoFilename}`)

      // 8. Remove Logo cleanly via UI and verify bucket directory is empty
      await page.getByRole('button', { name: 'Remove Logo' }).click()
      await expect(page.getByText('Company logo removed.')).toBeVisible({
        timeout: 35_000,
      })

      const { data: listAfterRemove, error: listErr3 } = await supabase.storage
        .from('company-assets')
        .list(`${companyId}/logo`)
      expect(listErr3).toBeNull()
      expect(listAfterRemove?.length ?? 0).toBe(0)
      uploadedPathsToCleanup.delete(`${companyId}/logo/${secondLogoFilename}`)

      // 9. Create Secondary E2E company if needed, then verify multi-company switching
      if (!secondaryCompanyId) {
        await page.getByRole('link', { name: '+ New company' }).click()
        await expect(page).toHaveURL(/\/onboarding/)
        await page.getByLabel(/Company name/i).fill(SECONDARY_COMPANY_NAME)
        await page.getByLabel(/Default tax rate/i).fill('10')
        await page.getByLabel(/Quote prefix/i).fill('E2S-')
        await page
          .getByRole('button', { name: 'Create Company Workspace' })
          .click()

        await expect(page).toHaveURL(/\/dashboard/, { timeout: 20_000 })
        await expect(
          page.getByRole('heading', { name: SECONDARY_COMPANY_NAME }),
        ).toBeVisible()

        const { data: secRows } = await supabase
          .from('companies')
          .select('id')
          .eq('name', SECONDARY_COMPANY_NAME)
          .limit(1)
        secondaryCompanyId = secRows?.[0]?.id ?? null
      } else {
        await page.getByLabel('Switch company').selectOption(secondaryCompanyId)
        await expect(
          page.getByTestId('sidebar-company-name'),
        ).toHaveText(SECONDARY_COMPANY_NAME, { timeout: 15_000 })
        await page.getByRole('link', { name: 'Dashboard' }).click()
        await expect(page).toHaveURL(/\/dashboard/)
        await expect(
          page.getByRole('heading', { name: SECONDARY_COMPANY_NAME }),
        ).toBeVisible({ timeout: 15_000 })
      }

      expect(secondaryCompanyId).toBeTruthy()

      // Switch back to Primary and verify exact 12% tax rate & no stale data
      await page.getByLabel('Switch company').selectOption(companyId)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible({ timeout: 15_000 })
      await expect(page.getByText('12%')).toBeVisible()

      // 10. Logout & verify tenant state cleanup + protected route enforcement
      await page.getByRole('button', { name: 'Sign out' }).first().click()
      await expect(page).toHaveURL(/\/login/, { timeout: 20_000 })

      const remainingStorageKey = await page.evaluate(() => {
        for (let i = 0; i < window.localStorage.length; i += 1) {
          const k = window.localStorage.key(i)
          if (k?.startsWith('sb-')) {
            return k
          }
        }
        return null
      })
      expect(remainingStorageKey).toBeNull()

      await page.goto('/dashboard')
      await expect(page).toHaveURL(/\/login\?next=/)
    } finally {
      if (uploadedPathsToCleanup.size > 0) {
        await supabase.storage
          .from('company-assets')
          .remove(Array.from(uploadedPathsToCleanup))
      }
      if (primaryCompanyId) {
        await supabase
          .from('companies')
          .update({ logo_path: null })
          .eq('id', primaryCompanyId)
      }
      await supabase.auth.signOut()
    }
  })
})
