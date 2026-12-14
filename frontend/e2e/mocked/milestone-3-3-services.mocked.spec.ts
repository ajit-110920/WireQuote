import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.3 Labour & Services E2E (Chromium Mocked Backend/Supabase)', () => {
  test('redirects unauthenticated /services access to /login', async ({
    page,
  }) => {
    await installMockBackend(page)
    await page.goto('/services')
    await expect(page).toHaveURL(/\/login\?next=/)
    await expect(
      page.getByRole('heading', { name: 'Sign in to WireQuote' }),
    ).toBeVisible()
  })

  test('completes service CRUD, categories/shared units, decimal rates, filters, pagination, archive/restore, Excel import/export, RBAC, and company switching', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)

    const compOwnerId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000001'
    const compEstId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000002'
    const compViewId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000003'
    const now = '2026-12-14T00:00:00Z'

    for (const [id, name, role, prefix] of [
      [compOwnerId, 'Alpha Electrical Owner', 'owner', 'AL-'],
      [compEstId, 'Beta Estimator Co', 'estimator', 'BT-'],
      [compViewId, 'Gamma Viewer Co', 'viewer', 'GM-'],
    ] as const) {
      state.companies.set(id, {
        id,
        name,
        slug: null,
        email: null,
        phone: null,
        address: null,
        website: null,
        tax_id: null,
        currency_code: 'INR',
        default_tax_rate: 18,
        quote_prefix: prefix,
        terms_and_conditions: null,
        logo_path: null,
        created_by: state.userId,
        created_at: now,
        updated_at: now,
      })
      state.memberships.push({
        id: `mem-${id}`,
        company_id: id,
        user_id: state.userId,
        role,
        is_active: true,
        created_at: now,
      })
    }

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(page).toHaveURL(/\/dashboard/)
    await page.getByRole('link', { name: 'Open Services Catalogue' }).click()
    await expect(page).toHaveURL(/\/services/)
    await expect(
      page.getByText('No labour or service items recorded yet'),
    ).toBeVisible()

    // Initialize starter electrical service categories & shared units + custom entries
    await page
      .getByRole('button', { name: 'Add Starter Categories & Units' })
      .click()
    await expect(
      page.getByText(/Starter service metadata initialized/i),
    ).toBeVisible()

    await page.getByRole('tab', { name: /Categories & Units/i }).click()
    await page
      .getByLabel('New service category name')
      .fill('DG Set Commissioning')
    await page.getByRole('button', { name: 'Add Category' }).click()
    await expect(
      page.getByText('Service category "DG Set Commissioning" created.'),
    ).toBeVisible()

    await page.getByLabel('New unit name').fill('Kilowatt')
    await page.getByLabel('New unit symbol').fill('kW')
    await page.getByRole('button', { name: 'Add Unit' }).click()
    await expect(
      page.getByText('Shared measurement unit "Kilowatt (kW)" created.'),
    ).toBeVisible()

    // Return to catalogue & create service with decimal rates
    await page.getByRole('tab', { name: 'Service Catalogue' }).click()
    await page.getByRole('button', { name: 'Add Service' }).first().click()
    await page.getByLabel(/Service name/i).fill('Concealed Light Point Wiring')
    await page.getByLabel(/Service code/i).fill('SRV-PT-01')
    await page.getByLabel(/SAC code/i).fill('995461')
    await page
      .getByLabel(/^Category$/i)
      .selectOption({ label: 'Point Wiring & Cabling' })
    await page
      .getByLabel(/Measurement unit/i)
      .selectOption({ label: 'Point (pt)' })
    await page.getByLabel(/Internal cost/i).fill('280.50')
    await page.getByLabel(/Selling rate/i).fill('450.25')
    await page.getByRole('button', { name: 'Create Service' }).click()

    await expect(
      page.getByText('Service "Concealed Light Point Wiring" added.'),
    ).toBeVisible()
    await expect(page.getByText('INR 280.50')).toBeVisible()

    // Seed 10 extra items for pagination (total 11 -> 2 pages)
    for (let i = 1; i <= 10; i += 1) {
      state.services.push({
        id: `eeeeeeee-0000-0000-0000-seed000000${String(i).padStart(2, '0')}`,
        company_id: compOwnerId,
        category_id: null,
        unit_id: null,
        name: `Seeded DB Labour ${String(i).padStart(2, '0')}`,
        service_code: `SRV-SEED-${i}`,
        description: 'Standard DB termination labour',
        cost_price: '120.00',
        selling_price: '195.00',
        gst_rate: '18.00',
        sac_code: '995461',
        is_active: true,
        created_by: state.userId,
        created_at: now,
        updated_at: now,
      })
    }

    await page.reload()
    await expect(page.getByText('Page 1 of 2')).toBeVisible()
    await page.getByRole('button', { name: 'Next' }).click()
    await expect(page.getByText('Page 2 of 2')).toBeVisible()
    await page.getByRole('button', { name: 'Previous' }).click()

    // Search + category filter + edit
    await page
      .getByLabel(/Filter by category/i)
      .selectOption({ label: 'Point Wiring & Cabling' })
    await page.getByLabel(/Search services/i).fill('SRV-PT-01')
    await expect(
      page.getByRole('button', {
        name: 'Concealed Light Point Wiring',
        exact: true,
      }),
    ).toBeVisible()
    await expect(page.getByText('Seeded DB Labour 01')).not.toBeVisible()

    await page.getByRole('button', { name: 'Edit' }).first().click()
    await page.getByLabel(/Selling rate/i).fill('475.80')
    await page.getByRole('button', { name: 'Save Service' }).click()
    await expect(
      page.getByText('Service "Concealed Light Point Wiring" updated.'),
    ).toBeVisible()
    await expect(page.getByText(/INR 475\.80/)).toBeVisible()

    // Bulk Excel Import modal preview + confirm
    await page.getByRole('button', { name: 'Import Excel' }).click()
    await page
      .getByLabel(/Select Excel workbook/i)
      .setInputFiles({
        name: 'services-bulk.xlsx',
        mimeType:
          'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        buffer: Buffer.from('PK\x03\x04mock'),
      })
    await page.getByRole('button', { name: 'Preview Workbook' }).click()
    await expect(
      page.getByText('Imported Earthing Pit Commissioning'),
    ).toBeVisible()
    await expect(page.getByText('duplicate_existing')).toBeVisible()
    await page.getByRole('button', { name: /Confirm Import/i }).click()
    await expect(
      page.getByText(/Imported 1 service\(s\).*1 existing duplicate\(s\) skipped/i),
    ).toBeVisible()

    // Export Excel trigger
    const downloadPromise = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Export Excel' }).click()
    const download = await downloadPromise
    expect(download.suggestedFilename()).toBe('wirequote-services-export.xlsx')

    // Archive + restore cycle
    await page.getByLabel(/Filter by category/i).selectOption('')
    await page.getByLabel(/Search services/i).fill('SRV-PT-01')
    await page
      .getByRole('button', { name: 'Concealed Light Point Wiring', exact: true })
      .click()
    await page.getByRole('button', { name: 'Archive Service' }).click()
    await page.getByRole('button', { name: 'Confirm Archive' }).click()
    await expect(
      page.getByText('Service "Concealed Light Point Wiring" archived.'),
    ).toBeVisible()

    await page.getByLabel(/Filter by status/i).selectOption('archived')
    await page.getByRole('button', { name: 'View' }).first().click()
    await page.getByRole('button', { name: 'Restore Service' }).click()
    await expect(
      page.getByText('Service "Concealed Light Point Wiring" restored.'),
    ).toBeVisible()

    // Switch to Estimator company -> stale data cleared, internal cost & Import hidden
    await page.getByLabel('Switch company').selectOption(compEstId)
    await expect(
      page.getByText('No labour or service items recorded yet'),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Import Excel' }),
    ).not.toBeVisible()
    await expect(page.getByRole('button', { name: 'Export Excel' })).toBeVisible()

    await page.getByRole('button', { name: 'Add Service' }).first().click()
    await expect(page.getByLabel(/Internal cost/i)).toHaveCount(0)
    await page.getByLabel(/Service name/i).fill('Estimator Only Labour Task')
    await page.getByLabel(/Selling rate/i).fill('350.00')
    await page.getByRole('button', { name: 'Create Service' }).click()
    await expect(
      page.getByRole('button', { name: 'Estimator Only Labour Task', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole('columnheader', { name: 'Internal Cost' }),
    ).toHaveCount(0)

    // Switch to Viewer company -> read-only banner, Add & Export hidden
    await page.getByLabel('Switch company').selectOption(compViewId)
    await expect(page.getByText(/Read-only catalogue access/i)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Add Service' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Export Excel' })).toHaveCount(0)
  })
})
