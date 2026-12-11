import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 2.6 Security & RBAC E2E (Chromium Mocked)', () => {
  test('enforces role-based UI permissions for admin, estimator, and viewer', async ({
    page,
  }) => {
    const state = await installMockBackend(page)
    const now = new Date().toISOString()

    const companyAdminId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000001'
    const companyEstimatorId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000002'
    const companyViewerId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000003'

    for (const [id, name, role, seq] of [
      [companyAdminId, 'Admin Co', 'admin', 1],
      [companyEstimatorId, 'Estimator Co', 'estimator', 2],
      [companyViewerId, 'Viewer Co', 'viewer', 3],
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
        currency_code: 'USD',
        default_tax_rate: 10,
        quote_prefix: 'WQ-',
        terms_and_conditions: null,
        logo_path: null,
        created_by: state.userId,
        created_at: now,
        updated_at: now,
      })
      state.memberships.push({
        id: `mem-rbac-${seq}`,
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

    await page.getByRole('link', { name: 'Manage Company Settings' }).click()
    await expect(page).toHaveURL(/\/settings\/company/)

    // Admin can edit & upload
    await expect(page.getByLabel(/Company name/i)).toBeEnabled()
    await expect(
      page.getByRole('button', { name: 'Save Company Profile' }),
    ).toBeVisible()

    // Estimator is read-only
    await page.getByLabel('Switch company').selectOption(companyEstimatorId)
    await expect(page.getByLabel(/Company name/i)).toHaveValue('Estimator Co')
    await expect(page.getByText(/Read-only access/i)).toBeVisible()
    await expect(page.getByLabel(/Company name/i)).toBeDisabled()
    await expect(
      page.getByRole('button', { name: 'Save Company Profile' }),
    ).toHaveCount(0)

    // Viewer is read-only
    await page.getByLabel('Switch company').selectOption(companyViewerId)
    await expect(page.getByLabel(/Company name/i)).toHaveValue('Viewer Co')
    await expect(page.getByText(/Read-only access/i)).toBeVisible()
    await expect(page.getByLabel(/Company name/i)).toBeDisabled()
    await expect(
      page.getByRole('button', { name: 'Save Company Profile' }),
    ).toHaveCount(0)
  })

  test('signs out and redirects to /login when backend rejects an expired JWT (401)', async ({
    page,
  }) => {
    const state = await installMockBackend(page)
    const now = new Date().toISOString()
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-000000000010'

    state.companies.set(companyId, {
      id: companyId,
      name: 'Session Test Co',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'USD',
      default_tax_rate: 0,
      quote_prefix: 'ST-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-session-1',
      company_id: companyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    // Simulate expired JWT on subsequent refresh / backend auth verification
    state.forceExpiredSession = true
    await page.goto('/account')
    await expect(page).toHaveURL(/\/login/, { timeout: 15_000 })
  })
})
