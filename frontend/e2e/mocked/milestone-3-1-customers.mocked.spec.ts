import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 3.1 Customers E2E (Chromium Mocked Backend/Supabase)', () => {
  test('redirects unauthenticated /customers access to /login', async ({
    page,
  }) => {
    await installMockBackend(page)
    await page.goto('/customers')
    await expect(page).toHaveURL(/\/login\?next=/)
    await expect(
      page.getByRole('heading', { name: 'Sign in to WireQuote' }),
    ).toBeVisible()
  })

  test('completes full customer CRUD, search, filter, pagination, archive/restore, and company switching', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)

    // Pre-seed two companies for User A so switching and pagination are tested cleanly
    const compAId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000001'
    const compBId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000002'
    const now = '2026-12-10T00:00:00Z'

    state.companies.set(compAId, {
      id: compAId,
      name: 'Alpha Wiring Co',
      slug: null,
      email: 'alpha@wirequote.test',
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'AL-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.companies.set(compBId, {
      id: compBId,
      name: 'Beta Power Estimator Co',
      slug: null,
      email: 'beta@wirequote.test',
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'BT-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push(
      {
        id: 'mem-a',
        company_id: compAId,
        user_id: state.userId,
        role: 'owner',
        is_active: true,
        created_at: now,
      },
      {
        id: 'mem-b',
        company_id: compBId,
        user_id: state.userId,
        role: 'estimator',
        is_active: true,
        created_at: now,
      },
    )

    // Sign in -> Dashboard shows Customers as Active
    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()

    await expect(page).toHaveURL(/\/dashboard/)
    await expect(page.getByRole('link', { name: 'Open Customers' })).toBeVisible()
    await page.getByRole('link', { name: 'Open Customers' }).click()
    await expect(page).toHaveURL(/\/customers/)
    await expect(page.getByText('No customers yet')).toBeVisible()

    // Create Business customer via UI (including copy billing -> site address)
    await page.getByRole('button', { name: 'Add Customer' }).first().click()
    await page.getByRole('button', { name: 'business' }).click()
    await page
      .getByLabel(/Primary customer \/ display name/i)
      .fill('Orion Builders')
    await page.getByLabel(/Business name/i).fill('Orion Commercial Infra LLP')
    await page.getByLabel(/Contact person/i).fill('Neha Kapoor')
    await page.getByLabel(/^Email$/i).fill('neha@orion.test')
    await page.getByLabel(/^Phone$/i).fill('+91 98111 22334')
    await page.getByLabel(/Billing address/i).fill('Plot 45, Whitefield')
    await page
      .getByRole('button', { name: 'Copy from billing address' })
      .click()
    await expect(page.getByLabel(/Site address/i)).toHaveValue(
      'Plot 45, Whitefield',
    )
    await page.getByLabel(/^City$/i).fill('Bengaluru')
    await page.getByRole('button', { name: 'Create Customer' }).click()

    await expect(page.getByText('Customer "Orion Builders" added.')).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Orion Builders', exact: true }),
    ).toBeVisible()

    // Create a duplicate-named individual customer (duplicate names permitted)
    await page.getByRole('button', { name: 'Add Customer' }).click()
    await page.getByLabel(/Customer name/i).fill('Orion Builders')
    await page.getByRole('button', { name: 'Create Customer' }).click()
    await expect(page.getByText('Customer "Orion Builders" added.')).toBeVisible()

    // Seed 9 more customers into Alpha Wiring Co so total = 11 (2 pages)
    for (let i = 1; i <= 9; i += 1) {
      state.customers.push({
        id: `cccccccc-cccc-cccc-cccc-seed0000000${i}`,
        company_id: compAId,
        customer_type: 'individual',
        name: `Seeded Homeowner ${String(i).padStart(2, '0')}`,
        business_name: null,
        contact_person: null,
        email: `seed${i}@wirequote.test`,
        phone: `+91 90000 0000${i}`,
        alternate_phone: null,
        billing_address: null,
        site_address: null,
        city: 'Pune',
        state: 'Maharashtra',
        postal_code: null,
        country: 'India',
        tax_id: null,
        notes: null,
        is_active: true,
        created_by: state.userId,
        created_at: `2026-12-0${Math.min(9, i)}T10:00:00Z`,
        updated_at: `2026-12-0${Math.min(9, i)}T10:00:00Z`,
      })
    }

    await page.reload()
    await expect(page.getByText('Page 1 of 2')).toBeVisible()
    await page.getByRole('button', { name: 'Next' }).click()
    await expect(page.getByText('Page 2 of 2')).toBeVisible()
    await page.getByRole('button', { name: 'Previous' }).click()
    await expect(page.getByText('Page 1 of 2')).toBeVisible()

    // Filter by business type + search by contact/business name
    await page.getByLabel(/Filter by customer type/i).selectOption('business')
    await page.getByLabel(/Search customers/i).fill('Orion Commercial')
    await expect(
      page.getByRole('button', { name: 'Orion Builders', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('Seeded Homeowner 01')).not.toBeVisible()

    // Edit customer and verify persistence across reload
    await page.getByRole('button', { name: 'Edit' }).first().click()
    await page
      .getByLabel(/Primary customer \/ display name/i)
      .fill('Orion Builders Tower 2')
    await page.getByRole('button', { name: 'Save Customer' }).click()
    await expect(
      page.getByText('Customer "Orion Builders Tower 2" updated.'),
    ).toBeVisible()

    await page.reload()
    await expect(
      page.getByRole('button', { name: 'Orion Builders Tower 2', exact: true }),
    ).toBeVisible()

    // Archive with confirmation and restore from Archived filter
    await page.getByRole('button', { name: 'Orion Builders Tower 2' }).click()
    await page.getByRole('button', { name: 'Archive Customer' }).click()
    await expect(
      page.getByText(/Archived customers are hidden from active lists/i),
    ).toBeVisible()
    await page.getByRole('button', { name: 'Confirm Archive' }).click()
    await expect(
      page.getByText('Customer "Orion Builders Tower 2" archived.'),
    ).toBeVisible()

    await page.getByLabel(/Filter by status/i).selectOption('archived')
    await expect(
      page.getByRole('button', { name: 'Orion Builders Tower 2', exact: true }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'View' }).first().click()
    await page.getByRole('button', { name: 'Restore Customer' }).click()
    await expect(
      page.getByText('Customer "Orion Builders Tower 2" restored.'),
    ).toBeVisible()

    // Switch to Beta Power Estimator Co -> stale Alpha customers vanish, estimator role hides Archive
    await page.getByLabel('Switch company').selectOption(compBId)
    await expect(page.getByText('No customers yet')).toBeVisible()
    await expect(page.getByText('Orion Builders Tower 2')).not.toBeVisible()

    await page.getByRole('button', { name: 'Add Customer' }).first().click()
    await page.getByLabel(/Customer name/i).fill('Beta Client Only')
    await page.getByRole('button', { name: 'Create Customer' }).click()
    await expect(
      page.getByRole('button', { name: 'Beta Client Only', exact: true }),
    ).toBeVisible()
    await page.getByRole('button', { name: 'View' }).first().click()
    await expect(
      page.getByRole('button', { name: 'Edit Customer' }),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Archive Customer' }),
    ).not.toBeVisible()
    await page.getByRole('button', { name: 'Done' }).click()

    // Switch to a Viewer company to verify read-only UI in browser
    const compCId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000003'
    state.companies.set(compCId, {
      id: compCId,
      name: 'Gamma ReadOnly Co',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'GM-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-c',
      company_id: compCId,
      user_id: state.userId,
      role: 'viewer',
      is_active: true,
      created_at: now,
    })

    await page.reload()
    await page.getByLabel('Switch company').selectOption(compCId)
    await expect(
      page.getByText(/You have read-only viewer access in Gamma ReadOnly Co/i),
    ).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Add Customer' }),
    ).not.toBeVisible()
  })
})
