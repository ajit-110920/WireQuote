import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.2 Products & Materials E2E (Chromium Mocked Backend/Supabase)', () => {
  test('redirects unauthenticated /products access to /login', async ({
    page,
  }) => {
    await installMockBackend(page)
    await page.goto('/products')
    await expect(page).toHaveURL(/\/login\?next=/)
    await expect(
      page.getByRole('heading', { name: 'Sign in to WireQuote' }),
    ).toBeVisible()
  })

  test('completes material CRUD, categories/units, decimal prices, filters, pagination, archive/restore, Excel import/export, RBAC, and company switching', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)

    const compOwnerId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000001'
    const compEstId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000002'
    const compViewId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000003'
    const now = '2026-12-13T00:00:00Z'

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
    await page.getByRole('link', { name: 'Open Materials Catalogue' }).click()
    await expect(page).toHaveURL(/\/products/)
    await expect(page.getByText('No materials yet')).toBeVisible()

    // Initialize starter electrical categories & units + custom category/unit
    await page
      .getByRole('button', { name: 'Load Starter Categories & Units' })
      .click()
    await expect(page.getByText(/Loaded starter metadata/i)).toBeVisible()

    await page.getByRole('tab', { name: 'Categories & Units' }).click()
    await page.getByLabel('New category name').fill('Industrial Earthing')
    await page.getByRole('button', { name: 'Add Category' }).click()
    await expect(page.getByText('Category "Industrial Earthing" added.')).toBeVisible()

    await page.getByLabel('New unit name').fill('Drum')
    await page.getByLabel('New unit symbol').fill('drum')
    await page.getByRole('button', { name: 'Add Unit' }).click()
    await expect(page.getByText('Unit "Drum" added.')).toBeVisible()

    // Return to catalogue & create material with decimal prices
    await page.getByRole('tab', { name: 'Materials Catalogue' }).click()
    await page.getByRole('button', { name: 'Add Material' }).first().click()
    await page.getByLabel(/Material name/i).fill('Armoured 4C 16sqmm Cable')
    await page.getByLabel(/SKU \/ Material code/i).fill('ARM-4C-16')
    await page.getByLabel(/^Category$/i).selectOption({ label: 'Cables & Wires' })
    await page.getByLabel(/Unit of measure/i).selectOption({ label: 'Meter (m)' })
    await page.getByLabel(/^Brand$/i).fill('Polycab')
    await page.getByLabel(/Model number/i).fill('PC-ARM-16')
    await page.getByLabel(/Purchase price/i).fill('312.45')
    await page.getByLabel(/Selling price/i).fill('425.80')
    await page.getByRole('button', { name: 'Create Material' }).click()

    await expect(
      page.getByText('Material "Armoured 4C 16sqmm Cable" added.'),
    ).toBeVisible()
    await expect(page.getByText('Cost: INR 312.45')).toBeVisible()

    // Seed 10 extra items for pagination (total 11 -> 2 pages)
    for (let i = 1; i <= 10; i += 1) {
      state.materials.push({
        id: `ffffffff-0000-0000-0000-seed000000${String(i).padStart(2, '0')}`,
        company_id: compOwnerId,
        category_id: null,
        unit_id: null,
        name: `Seeded Switchgear ${String(i).padStart(2, '0')}`,
        material_code: `SWG-${i}`,
        brand: 'Havells',
        model_number: `HV-${i}`,
        specifications: '10kA MCB',
        description: null,
        purchase_price: '90.00',
        selling_price: '125.00',
        gst_rate: '18.00',
        hsn_code: '8536',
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

    // Brand filter + search + edit
    await page.getByLabel(/Filter by brand/i).selectOption('Polycab')
    await page.getByLabel(/Search materials/i).fill('PC-ARM-16')
    await expect(
      page.getByRole('button', { name: 'Armoured 4C 16sqmm Cable', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('Seeded Switchgear 01')).not.toBeVisible()

    await page.getByRole('button', { name: 'Edit' }).first().click()
    await page.getByLabel(/Selling price/i).fill('439.90')
    await page.getByRole('button', { name: 'Save Material' }).click()
    await expect(
      page.getByText('Material "Armoured 4C 16sqmm Cable" updated.'),
    ).toBeVisible()
    await expect(page.getByText(/INR 439\.90/)).toBeVisible()

    // Bulk Excel Import modal preview + confirm
    await page.getByRole('button', { name: 'Import Excel' }).click()
    await page.getByLabel(/Select Excel file/i).setInputFiles({
      name: 'bulk.xlsx',
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      buffer: Buffer.from('PK\x03\x04mock'),
    })
    await page.getByRole('button', { name: 'Preview Import' }).click()
    await expect(page.getByText('Imported 40A RCCB')).toBeVisible()
    await expect(page.getByText('Existing Duplicate')).toBeVisible()
    await page.getByRole('button', { name: 'Confirm Import' }).click()
    await expect(
      page.getByText(/Imported 1 material \(1 existing duplicates skipped\)/i),
    ).toBeVisible()

    // Export Excel trigger
    const downloadPromise = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Export Excel' }).click()
    const download = await downloadPromise
    expect(download.suggestedFilename()).toBe('wirequote-materials-export.xlsx')

    // Archive + restore cycle
    await page
      .getByRole('button', { name: 'Armoured 4C 16sqmm Cable', exact: true })
      .click()
    await page.getByRole('button', { name: 'Archive Material' }).click()
    await page.getByRole('button', { name: 'Confirm Archive' }).click()
    await expect(
      page.getByText('Material "Armoured 4C 16sqmm Cable" archived.'),
    ).toBeVisible()

    await page.getByLabel(/Filter by status/i).selectOption('archived')
    await page.getByRole('button', { name: 'View' }).first().click()
    await page.getByRole('button', { name: 'Restore Material' }).click()
    await expect(
      page.getByText('Material "Armoured 4C 16sqmm Cable" restored.'),
    ).toBeVisible()

    // Switch to Estimator company -> stale data cleared, purchase price & Import hidden
    await page.getByLabel('Switch company').selectOption(compEstId)
    await expect(page.getByText('No materials yet')).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Import Excel' }),
    ).not.toBeVisible()
    await expect(page.getByRole('button', { name: 'Export Excel' })).toBeVisible()

    await page.getByRole('button', { name: 'Add Material' }).first().click()
    await expect(page.getByLabel(/Purchase price/i)).toHaveCount(0)
    await page.getByLabel(/Material name/i).fill('Estimator Only Item')
    await page.getByLabel(/Selling price/i).fill('95.00')
    await page.getByRole('button', { name: 'Create Material' }).click()
    await expect(
      page.getByRole('button', { name: 'Estimator Only Item', exact: true }),
    ).toBeVisible()
    await expect(page.getByText(/Cost:/i)).toHaveCount(0)

    // Switch to Viewer company -> read-only banner, Add & Export hidden
    await page.getByLabel('Switch company').selectOption(compViewId)
    await expect(
      page.getByText(/You have read-only viewer access in Gamma Viewer Co/i),
    ).toBeVisible()
    await expect(page.getByRole('button', { name: 'Add Material' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Export Excel' })).toHaveCount(0)
  })
})
