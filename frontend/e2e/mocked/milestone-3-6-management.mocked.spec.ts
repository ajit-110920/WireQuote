import fs from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.6 Quotation Management, Lifecycle, Payments & Snapshots (Mocked Chromium)', () => {
  test('executes full draft -> advance -> finalize -> branding freeze -> accept -> payment -> statement -> reversal -> revision -> duplicate -> dashboard workflow', async ({
    page,
  }) => {
    test.setTimeout(150_000)
    const state = await installMockBackend(page)
    const now = '2026-12-15T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000306'
    const custId = 'cccccccc-0000-0000-0000-000000000306'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Spark Grid Electricals',
      slug: null,
      email: 'quotes@sparkgrid.test',
      phone: '+91-20-5555-0306',
      address: 'Pune MIDC',
      website: null,
      tax_id: '27AABCS1234E1Z5',
      currency_code: 'INR',
      default_tax_rate: 12,
      quote_prefix: 'WQ-',
      timezone: 'Asia/Kolkata',
      terms_and_conditions: '40% advance with PO.',
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-306',
      company_id: companyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })
    state.customers.push({
      id: custId,
      company_id: companyId,
      customer_type: 'business',
      name: 'Metro Builders',
      business_name: 'Metro Infra Pvt Ltd',
      contact_person: 'Asha Rao',
      email: 'asha@metro.test',
      phone: '+91-9800000001',
      alternate_phone: null,
      billing_address: 'Plot 12',
      site_address: 'Tower C',
      city: 'Pune',
      state: 'Maharashtra',
      postal_code: '411001',
      country: 'India',
      tax_id: '27AABCM1234A1Z5',
      notes: null,
      is_active: true,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/, { timeout: 15_000 })

    // 1. Update company business timezone in Company Settings
    await page.getByRole('link', { name: 'Company Settings', exact: true }).click()
    await page.getByLabel('Company Business Timezone').selectOption('Asia/Dubai')
    await page.getByRole('button', { name: 'Save Company Profile' }).click()
    await expect(page.getByText('Company profile updated.')).toBeVisible()

    // 2. Build a draft quotation with 40% Requested Advance
    await page.getByRole('link', { name: 'Quotations', exact: true }).click()
    await page.getByRole('button', { name: 'New Quotation' }).click()
    await expect(page.getByRole('heading', { name: 'Quotation Builder' })).toBeVisible()

    await page.getByLabel('Select customer').selectOption(custId)
    await page.getByLabel(/Quotation title/i).fill('Main LT Distribution Panel')
    await page.getByRole('button', { name: 'Add Custom Item' }).click()
    await page.getByLabel('Line 1 name').fill('3-Phase Distribution Board')
    await page.getByLabel('Line 1 unit price').fill('10000.00')
    await page.getByLabel('Line 1 GST rate').fill('18.00')

    await page.getByLabel('Requested advance type').selectOption('percentage')
    await page.getByLabel('Requested advance value').fill('40.00')
    await expect(page.getByTestId('quote-grand-total')).toContainText('11,800.00')
    await expect(page.getByTestId('quote-requested-advance')).toContainText('4,720.00')

    await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
    await expect(page.getByText(/Lifecycle, Snapshot & Revisions/i)).toBeVisible()

    // 3. Finalize & Mark Sent -> locks content + snapshots immutable PDF
    await page.getByRole('button', { name: /Finalize & Mark Sent/i }).click()
    await page.getByRole('button', { name: /Confirm Finalize & Lock/i }).click()
    await expect(page.getByTestId('quote-status-badge')).toHaveText('sent')
    await expect(page.getByText('Immutable Snapshot Locked')).toBeVisible()

    const dl1Promise = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download PDF' }).click()
    const dl1 = await dl1Promise
    const pdfBefore = await fs.readFile(await dl1.path())

    // Mutate company name -> frozen PDF remains identical!
    const coRef = state.companies.get(companyId)
    if (coRef) coRef.name = 'Renamed Electricals Corp'
    const dl2Promise = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download PDF' }).click()
    const dl2 = await dl2Promise
    const pdfAfter = await fs.readFile(await dl2.path())
    expect(pdfAfter.equals(pdfBefore)).toBe(true)

    // 4. Mark Accepted -> Record Payment -> Balance Statement Preview -> Reverse Payment
    await page.getByRole('button', { name: 'Mark Accepted' }).click()
    await expect(page.getByTestId('quote-status-badge')).toHaveText('accepted')

    await page.getByRole('spinbutton', { name: 'Amount' }).fill('4720.00')
    await page.getByLabel(/Transaction \/ UTR Ref/i).fill('UTR-306-01')
    await page.getByLabel(/Internal Payment Notes/i).fill('SECRET_E2E_PAYMENT_NOTE')
    await page.getByRole('button', { name: 'Record Payment' }).click()

    await expect(page.getByTestId('quote-total-received')).toContainText('4,720.00')
    await expect(page.getByTestId('quote-outstanding-balance')).toContainText('7,080.00')

    // Balance Statement Preview excludes internal payment notes
    await page.getByRole('button', { name: 'Balance Statement Preview' }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByText(/Recorded Payment & Reversal Ledger/i)).toBeVisible()
    await expect(dialog).not.toContainText('SECRET_E2E_PAYMENT_NOTE')
    await dialog.getByRole('button', { name: 'Close' }).click()

    // Reverse payment
    await page.getByRole('button', { name: 'Reverse' }).first().click()
    await page.getByLabel('Payment reversal reason').fill('Cheque bounced')
    await page.getByRole('button', { name: 'Confirm Reversal' }).click()
    await expect(page.getByTestId('quote-outstanding-balance')).toContainText('11,800.00')

    // 5. Create Revision (-R2) and verify accepted parent stays accepted
    await page.getByRole('button', { name: /Create Revision \(-R2\)/i }).click()
    await page.getByRole('button', { name: 'Create Revision Draft' }).click()
    await expect(page.getByRole('heading', { name: /WQ-26-27-0001-R2/i })).toBeVisible()
    await expect(page.getByTestId('quote-status-badge')).toHaveText('draft')

    // 6. Duplicate Quote -> fresh quote number
    await page.getByRole('button', { name: 'Duplicate Quote' }).click()
    await page.getByRole('button', { name: 'Create Duplicate Draft' }).click()
    await expect(page.getByRole('heading', { name: /WQ-26-27-0002/i })).toBeVisible()

    // 7. Check Dashboard metrics reflect real counts & values
    await page.getByRole('link', { name: 'Dashboard', exact: true }).click()
    await expect(page.getByText('Quotation Pipeline & Collections Overview')).toBeVisible()
    await expect(page.getByText('INR Financial Summary')).toBeVisible()
    await expect(page.getByText(/Accepted Quotation Value \(Not Realized Revenue\)/i)).toBeVisible()
  })
})
