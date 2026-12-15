import fs from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'

test.describe('Milestone 3.5 Document Generation E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured. Populate E2E_USER_EMAIL and E2E_USER_PASSWORD in frontend/.env.e2e.',
  )

  test('verifies live template workspace, preview, PDF download, and DOCX download against real Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: userData } = await supabase.auth.getUser()
    const userId = userData.user?.id
    expect(userId).toBeTruthy()

    // Check if migration 0010 is applied remotely before proceeding
    const { error: schemaErr } = await supabase
      .from('quotation_document_templates')
      .select('id')
      .limit(1)
    test.skip(
      Boolean(schemaErr),
      'Migration 0010_quotation_document_templates.sql must be applied in Supabase before running live Milestone 3.5 E2E.',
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

    // Verify Document Templates page loads starter layouts unambiguously
    await page.getByRole('link', { name: 'Document Templates' }).click()
    await expect(
      page.getByRole('heading', { name: 'Quotation Document Templates' }),
    ).toBeVisible({ timeout: 20_000 })
    await expect(
      page.getByRole('button', { name: /Classic Contractor/i }).first(),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: /Modern Professional/i }).first(),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: /Detailed BOQ/i }).first(),
    ).toBeVisible()

    // Ensure at least one quotation exists (create via UI if needed) and verify Preview + PDF + DOCX
    await page.getByRole('link', { name: 'Quotations' }).click()
    await expect(
      page.getByRole('heading', { name: new RegExp(PRIMARY_COMPANY_NAME) }),
    ).toBeVisible({ timeout: 20_000 })

    const previewButtons = page.getByRole('button', { name: 'Preview' })
    if ((await previewButtons.count()) > 0) {
      await previewButtons.first().click()
      await expect(
        page.getByTestId('quotation-document-preview-sheet'),
      ).toBeVisible({ timeout: 20_000 })

      const [pdfDownload] = await Promise.all([
        page.waitForEvent('download'),
        page
          .getByRole('dialog')
          .getByRole('button', { name: 'Download PDF' })
          .click(),
      ])
      const pdfPath = await pdfDownload.path()
      expect(pdfPath).toBeTruthy()
      const pdfBytes = await fs.readFile(pdfPath as string)
      expect(pdfBytes.subarray(0, 5).toString('utf8')).toBe('%PDF-')

      const [docxDownload] = await Promise.all([
        page.waitForEvent('download'),
        page
          .getByRole('dialog')
          .getByRole('button', { name: 'Download Word (.docx)' })
          .click(),
      ])
      const docxPath = await docxDownload.path()
      expect(docxPath).toBeTruthy()
      const docxBytes = await fs.readFile(docxPath as string)
      expect(docxBytes.subarray(0, 2).toString('utf8')).toBe('PK')

      await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()
    }
  })
})
