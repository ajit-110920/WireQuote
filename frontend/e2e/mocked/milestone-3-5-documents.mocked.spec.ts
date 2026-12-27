import fs from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.5 Document Generation E2E (Chromium Mocked Backend/Supabase)', () => {
  test('creates quotation, configures template, previews document, downloads PDF & DOCX, blocks stale export when dirty, and verifies viewer RBAC', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)
    const now = '2026-12-14T00:00:00Z'

    const primaryCompanyId = 'aaaaaaaa-0000-0000-0000-000000000001'
    const secondaryCompanyId = 'bbbbbbbb-0000-0000-0000-000000000002'

    state.companies.set(primaryCompanyId, {
      id: primaryCompanyId,
      name: 'Spark Grid Primary',
      slug: null,
      email: 'quotes@sparkgrid.test',
      phone: '+91-20-5555-0100',
      address: 'Pune MIDC',
      website: null,
      tax_id: '27AABCS1234E1Z5',
      currency_code: 'INR',
      default_tax_rate: 12,
      quote_prefix: 'WQ-',
      terms_and_conditions: '50% advance with PO.',
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-1',
      company_id: primaryCompanyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })

    state.companies.set(secondaryCompanyId, {
      id: secondaryCompanyId,
      name: 'Viewer Tenant Systems',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'VTS-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-2',
      company_id: secondaryCompanyId,
      user_id: state.userId,
      role: 'viewer',
      is_active: true,
      created_at: now,
    })

    state.customers.push({
      id: 'cccccccc-0000-0000-0000-000000000001',
      company_id: primaryCompanyId,
      customer_type: 'business',
      name: 'Skyline Builders',
      business_name: 'Skyline Infra Pvt Ltd',
      contact_person: 'Ravi Mehta',
      email: 'ravi@skyline.test',
      phone: '9800000001',
      alternate_phone: null,
      billing_address: 'Bandra Kurla Complex',
      site_address: 'Tower A',
      city: 'Mumbai',
      state: 'Maharashtra',
      postal_code: '400051',
      country: 'India',
      tax_id: '27AABCS9999A1Z5',
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })

    // Log in cleanly
    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/, { timeout: 15_000 })

    // 1. Navigate to Document Templates & set Modern Professional as default
    await page.getByRole('link', { name: 'Document Templates' }).click()
    await expect(page).toHaveURL(/\/settings\/document-templates/)
    await expect(
      page.getByRole('heading', { name: 'Quotation Document Templates' }),
    ).toBeVisible()

    await page.getByRole('button', { name: /Modern Professional/i }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Set as Default' }).click()
    await expect(
      page.getByText(/is now the default quotation template/i),
    ).toBeVisible()

    // 2. Create & save a quotation
    await page.getByRole('link', { name: 'Quotations' }).click()
    await page.getByRole('button', { name: 'New Quotation' }).click()
    await page
      .getByLabel('Select customer')
      .selectOption('cccccccc-0000-0000-0000-000000000001')
    await page.getByLabel(/Quotation title/i).fill('LT Panel & Busbar Installation')
    await page.getByRole('button', { name: 'Add Custom Item' }).click()
    await page.getByLabel('Line 1 name').fill('Main Distribution Panel')
    await page.getByLabel('Line 1 unit price').fill('15000')
    await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
    await expect(page.getByText(/Saved draft quotation WQ-26-27-0001/i)).toBeVisible()

    // 3. Preview modal -> verify content & template selection -> download PDF and DOCX
    await page.getByRole('button', { name: 'Preview Document' }).click()
    await expect(page.getByTestId('quotation-document-preview-sheet')).toBeVisible()
    await expect(
      page.getByTestId('quotation-document-preview-sheet'),
    ).toContainText('COMMERCIAL QUOTATION')
    await expect(
      page.getByTestId('quotation-document-preview-sheet'),
    ).toContainText('This document is a Commercial Quotation and not a Tax Invoice.')

    const [pdfDownload] = await Promise.all([
      page.waitForEvent('download'),
      page
        .getByRole('dialog')
        .getByRole('button', { name: 'Download PDF' })
        .click(),
    ])
    expect(pdfDownload.suggestedFilename()).toBe('WQ-26-27-0001.pdf')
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
    expect(docxDownload.suggestedFilename()).toBe('WQ-26-27-0001.docx')
    const docxPath = await docxDownload.path()
    expect(docxPath).toBeTruthy()
    const docxBytes = await fs.readFile(docxPath as string)
    expect(docxBytes.subarray(0, 2).toString('utf8')).toBe('PK')

    await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()

    // 4. Verify unsaved changes block downloads cleanly
    await page.getByLabel(/Quotation Title/i).fill('Modified Unsaved Title')
    await expect(page.getByRole('button', { name: 'Download PDF' })).toBeDisabled()
    await expect(page.getByRole('button', { name: 'Download Word' })).toBeDisabled()

    // 5. Switch to Viewer company and verify read-only template enforcement
    await page.getByRole('button', { name: 'Back to Quotations' }).click()
    await page.getByRole('button', { name: 'Discard & Leave' }).click()
    await page.getByLabel('Switch company').selectOption(secondaryCompanyId)
    await page.getByRole('link', { name: 'Document Templates' }).click()
    await expect(page.getByText(/Read-only template configuration/i)).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Save Template Settings' }),
    ).toHaveCount(0)
  })
})
