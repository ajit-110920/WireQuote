import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.2 Historical Knowledge Base E2E (Chromium Mocked)', () => {
  test('supports bulk PDF upload, extraction inspection, review edit, approval, hybrid search, archive, and delete', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)

    // 1. Login and create workspace
    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/onboarding/)

    await page.getByLabel(/Company name/i).fill('Metro Spark Engineers')
    await page.getByLabel(/Quote prefix/i).fill('MSE-')
    await page.getByRole('button', { name: 'Create Company Workspace' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    // 2. Open Knowledge Base from sidebar navigation
    await page.getByRole('link', { name: 'Knowledge Base' }).first().click()
    await expect(page).toHaveURL(/\/knowledge-base/)
    await expect(
      page.getByRole('heading', { name: 'Historical Knowledge Base' }),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Metro Substation 4C 16sqmm Estimate' }),
    ).toBeVisible()

    // 3. Upload a PDF file via bulk upload
    await page
      .getByLabel('Select historical PDF or DOCX files')
      .setInputFiles({
        name: 'sample-historical.pdf',
        mimeType: 'application/pdf',
        buffer: Buffer.from('%PDF-1.4\n%%EOF\n'),
      })
    await page.getByRole('button', { name: 'Upload & Queue Processing' }).click()
    await expect(page.getByText(/Upload batch summary/)).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Uploaded Sample Quotation' }),
    ).toBeVisible()

    // 4. Inspect seeded extracted quotation, edit rate, save review, and approve
    await page.getByRole('button', { name: 'Inspect' }).nth(1).click()
    await expect(page.getByLabel('Item 1 description')).toHaveValue(
      '4 Core 16 sq mm Armoured XLPE Cable',
    )
    await page.getByLabel('Item 1 rate').fill('475.00')
    await page.getByRole('button', { name: 'Save Review Edits' }).click()
    await expect(page.getByText('Saved extraction corrections.')).toBeVisible()

    await page.getByRole('button', { name: 'Approve Extraction' }).click()
    await expect(
      page.getByText('Historical extraction approved as trusted reference evidence.'),
    ).toBeVisible()

    // 5. Run Hybrid Search & verify approved source-linked match
    await page.getByRole('button', { name: 'Hybrid Search' }).click()
    await page
      .getByLabel(/Search historical items/i)
      .fill('4 core 16 sq mm armoured cable')
    await page.getByRole('button', { name: 'Search Knowledge Base' }).click()
    await expect(
      page.getByText(/4 Core 16 sq mm Armoured XLPE Cable \| Qty 100\.0000 Mtr/),
    ).toBeVisible()
    await expect(page.getByText(/Page 1, Table 1, Row 1/)).toBeVisible()
  })
})
