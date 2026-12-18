import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'
import {
  createOversizedPngFile,
  createUnsupportedSvgFile,
  createValidPngFile,
} from '../fixtures/test-assets'

test.describe('Milestone 2.5 E2E (Chromium Mocked Backend/Supabase)', () => {
  test('enforces protected routes when unauthenticated', async ({ page }) => {
    test.setTimeout(60_000)
    await installMockBackend(page)

    for (const protectedPath of [
      '/dashboard',
      '/onboarding',
      '/settings/company',
      '/account',
    ]) {
      await page.goto(protectedPath)
      await expect(page).toHaveURL(/\/login\?next=/)
      await expect(
        page.getByRole('heading', { name: 'Sign in to WireQuote' }),
      ).toBeVisible()
    }
  })

  test('covers full onboarding, tax-rate wheel regression, profile update, logo lifecycle, multi-company switching, and logout cleanup', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)

    // 1. Login -> redirects user with 0 companies to /onboarding
    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(page).toHaveURL(/\/onboarding/)
    await expect(
      page.getByRole('heading', { name: 'Set up your contracting company' }),
    ).toBeVisible()

    // 2. Onboarding with 12% tax rate + mouse-wheel scroll regression check
    await page.getByLabel(/Company name/i).fill('Apex Electrical Contractors')
    await page.getByLabel(/Business email/i).fill('quotes@apexelectrical.test')
    const onboardingTaxInput = page.getByLabel(/Default tax rate/i)
    await onboardingTaxInput.fill('12')
    await onboardingTaxInput.focus()
    const box = await onboardingTaxInput.boundingBox()
    if (box) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
      await page.mouse.wheel(0, 240)
    }
    await expect(onboardingTaxInput).toHaveValue('12')
    await page.getByLabel(/Quote prefix/i).fill('AE-')
    await page
      .getByRole('button', { name: 'Create Company Workspace' })
      .click()

    await expect(page).toHaveURL(/\/dashboard/)
    await expect(
      page.getByRole('heading', { name: 'Apex Electrical Contractors' }),
    ).toBeVisible()
    await expect(page.getByText('12%')).toBeVisible()
    await expect(page.getByText('AE-')).toBeVisible()

    // 3. Navigate to Company Settings and edit profile + verify wheel regression on edit form
    await page.getByRole('link', { name: 'Manage Company Settings' }).click()
    await expect(page).toHaveURL(/\/settings\/company/)

    const settingsTaxInput = page.getByLabel(/Default tax rate/i)
    await settingsTaxInput.fill('12')
    await settingsTaxInput.focus()
    await settingsTaxInput.dispatchEvent('wheel', { deltaY: 120 })
    await expect(settingsTaxInput).toHaveValue('12')

    await page.getByLabel(/Phone/i).fill('+1 555 0144')
    await page.getByLabel(/Quote prefix/i).fill('APEX-')
    await page.getByRole('button', { name: 'Save Company Profile' }).click()
    await expect(page.getByText('Company profile updated.')).toBeVisible()

    await page.reload()
    await expect(page.getByLabel(/Phone/i)).toHaveValue('+1 555 0144')
    await expect(page.getByLabel(/Default tax rate/i)).toHaveValue('12')

    // 4. Unsupported file rejection & > 2 MB file rejection
    const fileInput = page.getByLabel(/Select logo image/i)
    await fileInput.setInputFiles(createUnsupportedSvgFile())
    await expect(
      page.getByText('Logo must be a PNG, JPEG, or WebP image.'),
    ).toBeVisible()
    expect(state.storageObjects.size).toBe(0)

    await fileInput.setInputFiles(createOversizedPngFile())
    await expect(
      page.getByText('Logo file size must not exceed 2 MB.'),
    ).toBeVisible()
    expect(state.storageObjects.size).toBe(0)

    // 5. Upload Logo 1
    await fileInput.setInputFiles(createValidPngFile('logo-1.png'))
    await page.getByRole('button', { name: 'Upload Logo' }).click()
    await expect(
      page.getByText('Company logo updated in private storage.'),
    ).toBeVisible()
    expect(state.storageObjects.size).toBe(1)
    const [firstLogoPath] = Array.from(state.storageObjects.keys())

    const previewImage = page.getByAltText('Apex Electrical Contractors logo preview')
    await expect(previewImage).toBeVisible()

    // 6. Failed PATCH during logo replacement preserves Logo 1 and cleans up failed upload
    state.failNextCompanyPatch = true
    await fileInput.setInputFiles(createValidPngFile('logo-fail.png'))
    await page.getByRole('button', { name: 'Upload Logo' }).click()
    await expect(
      page.getByText('Simulated backend update failure'),
    ).toBeVisible()
    expect(state.storageObjects.has(firstLogoPath)).toBe(true)
    expect(state.storageObjects.size).toBe(1)

    // 7. Successful Logo 2 replacement deletes Logo 1 cleanly
    await fileInput.setInputFiles(createValidPngFile('logo-2.png'))
    await page.getByRole('button', { name: 'Upload Logo' }).click()
    await expect(
      page.getByText('Company logo updated in private storage.'),
    ).toBeVisible()
    expect(state.storageObjects.has(firstLogoPath)).toBe(false)
    expect(state.deletedStoragePaths).toContain(firstLogoPath)
    expect(state.storageObjects.size).toBe(1)

    // 8. Create second company & verify multi-company switching + unauthorized localStorage rejection
    await page.getByRole('link', { name: '+ New company' }).click()
    await expect(page).toHaveURL(/\/onboarding/)
    await expect(
      page.getByRole('heading', { name: 'Set up your contracting company' }),
    ).toBeVisible()
    await page.getByLabel(/Company name/i).fill('Beta Wiring Solutions')
    await page.getByLabel(/Default tax rate/i).fill('10')
    await page.getByLabel(/Quote prefix/i).fill('BETA-')
    await page
      .getByRole('button', { name: 'Create Company Workspace' })
      .click()

    await expect(page).toHaveURL(/\/dashboard/)
    await expect(
      page.getByRole('heading', { name: 'Beta Wiring Solutions' }),
    ).toBeVisible()

    const switcher = page.getByLabel('Switch company')
    await expect(switcher).toBeVisible()
    const firstCompanyId = Array.from(state.companies.keys())[0]
    await switcher.selectOption(firstCompanyId)

    await expect(
      page.getByRole('heading', { name: 'Apex Electrical Contractors' }),
    ).toBeVisible()
    await expect(page.getByText('12%')).toBeVisible()
    expect(state.lastCompanyHeaders).toContain(firstCompanyId)

    // Tamper localStorage with an unauthorized company ID and reload -> must fall back safely
    await page.evaluate((uid) => {
      window.localStorage.setItem(
        `wirequote.activeCompanyId.${uid}`,
        '99999999-9999-9999-9999-999999999999',
      )
    }, state.userId)
    await page.reload()
    await expect(
      page.getByRole('heading', { name: 'Apex Electrical Contractors' }),
    ).toBeVisible()

    // 9. Logout clears tenant state and blocks protected routes
    await page.getByRole('button', { name: 'Sign out' }).first().click()
    await expect(page).toHaveURL(/\/login/)

    await page.goto('/dashboard')
    await expect(page).toHaveURL(/\/login\?next=/)
  })
})
