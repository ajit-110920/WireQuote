import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  getSecondLiveE2EConfig,
  getUnassignedLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const primaryConfig = getLiveE2EConfig()
const secondaryConfig = getSecondLiveE2EConfig()
const unassignedConfig = getUnassignedLiveE2EConfig()

test.describe('Milestone 2.6 Multi-Tenant Isolation E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !primaryConfig.ready || !secondaryConfig.ready,
    'Set E2E_USER_EMAIL/PASSWORD and E2E_SECOND_USER_EMAIL/PASSWORD in frontend/.env.e2e to run live multi-tenant browser isolation tests.',
  )

  test('isolates Tenant A and Tenant B across separate user sessions and enforces read-only UI for estimator role', async ({
    page,
  }) => {
    test.setTimeout(120_000)

    const supabaseA = await createAuthenticatedTestClient(primaryConfig)
    const supabaseB = await createAuthenticatedTestClient(secondaryConfig)
    const { data: userBData } = await supabaseB.auth.getUser()
    const userBId = userBData.user?.id
    expect(userBId).toBeTruthy()

    const { data: companyARows } = await supabaseA
      .from('companies')
      .select('id, name')
      .eq('name', 'WireQuote E2E Primary')
      .limit(1)
    expect(companyARows?.length).toBe(1)
    const companyAId = companyARows![0].id as string

    try {
      // Ensure User B is NOT a member of Company A initially
      await supabaseA
        .from('company_members')
        .delete()
        .eq('company_id', companyAId)
        .eq('user_id', userBId!)

      // 1. User B signs in and onboards Tenant B if needed, never seeing Tenant A
      await signInViaUI(page, secondaryConfig.email, secondaryConfig.password)

      if (page.url().includes('/onboarding')) {
        await page.getByLabel(/Company name/i).fill('WireQuote E2E Tenant B')
        await page.getByLabel(/Quote prefix/i).fill('E2TB-')
        await page
          .getByRole('button', { name: 'Create Company Workspace' })
          .click()
        await expect(page).toHaveURL(/\/dashboard/, { timeout: 20_000 })
      }

      await expect(
        page.getByRole('heading', { name: 'WireQuote E2E Tenant B' }),
      ).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('WireQuote E2E Primary')).toHaveCount(0)

      // 2. Tamper User B's localStorage with Company A ID and reload -> must stay on Tenant B
      await page.evaluate(
        ({ uid, targetId }) => {
          window.localStorage.setItem(
            `wirequote.activeCompanyId.${uid}`,
            targetId,
          )
        },
        { uid: userBId!, targetId: companyAId },
      )
      await page.reload()
      await expect(
        page.getByRole('heading', { name: 'WireQuote E2E Tenant B' }),
      ).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('WireQuote E2E Primary')).toHaveCount(0)

      // 3. Temporarily grant User B estimator role on Company A -> verify read-only UI on Company A
      const { error: addRoleError } = await supabaseA
        .from('company_members')
        .insert({
          company_id: companyAId,
          user_id: userBId!,
          role: 'estimator',
          is_active: true,
        })
      expect(addRoleError).toBeNull()

      await page.reload()
      await page.getByLabel('Switch company').selectOption(companyAId)
      await expect(
        page.getByRole('heading', { name: 'WireQuote E2E Primary' }),
      ).toBeVisible({ timeout: 15_000 })

      await page.getByRole('link', { name: 'View Company Profile' }).click()
      await expect(page).toHaveURL(/\/settings\/company/)
      await expect(page.getByText(/Read-only access/i)).toBeVisible({
        timeout: 15_000,
      })
      await expect(page.getByLabel(/Company name/i)).toBeDisabled()
      await expect(
        page.getByRole('button', { name: 'Save Company Profile' }),
      ).toHaveCount(0)

      // Logout cleanly
      await page.getByRole('button', { name: 'Sign out' }).first().click()
      await expect(page).toHaveURL(/\/login/, { timeout: 20_000 })
    } finally {
      await supabaseA
        .from('company_members')
        .delete()
        .eq('company_id', companyAId)
        .eq('user_id', userBId!)
      await supabaseA.auth.signOut()
      await supabaseB.auth.signOut()
    }
  })

  test('redirects valid authenticated user with zero memberships to /onboarding', async ({
    page,
  }) => {
    test.skip(
      !unassignedConfig.ready,
      'Optional unassigned user E2E_UNASSIGNED_USER_EMAIL/PASSWORD not configured in frontend/.env.e2e.',
    )

    await signInViaUI(page, unassignedConfig.email, unassignedConfig.password)
    await page.goto('/dashboard')
    await expect(page).toHaveURL(/\/onboarding/, { timeout: 15_000 })
  })
})
