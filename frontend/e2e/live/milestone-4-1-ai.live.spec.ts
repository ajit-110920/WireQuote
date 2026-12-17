import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  getSecondLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const secondConfig = getSecondLiveE2EConfig()
const M41_COMPANY_NAME = 'WireQuote E2E M41 AI Isolation'

test.describe('Milestone 4.1 AI Settings E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured in frontend/.env.e2e.',
  )

  test('verifies live AI availability, usage telemetry, owner updates, estimator read-only restriction, and zero secret exposure', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const ownerSupabase = await createAuthenticatedTestClient(liveConfig)
    const secondSupabase = secondConfig.ready
      ? await createAuthenticatedTestClient(secondConfig)
      : null

    let m41CompanyId: string | null = null
    let secondUserId: string | null = null
    let restoreLimitValue: string | null = null
    const capturedAiResponses: string[] = []

    page.on('response', async (resp) => {
      if (resp.url().includes('/api/v1/ai/')) {
        try {
          capturedAiResponses.push(await resp.text())
        } catch {
          // Ignore stream/redirect responses without body
        }
      }
    })

    try {
      // 1. Discover WireQuote E2E Primary (or M41 Isolation) owned by User A
      const { data: companies, error: compErr } = await ownerSupabase
        .from('companies')
        .select('id, name')
        .in('name', [M41_COMPANY_NAME, 'WireQuote E2E Primary'])

      expect(compErr).toBeNull()
      const targetCompany =
        companies?.find((c) => c.name === M41_COMPANY_NAME) ?? companies?.[0]
      expect(targetCompany?.id).toBeTruthy()
      const activeCompanyId = targetCompany!.id as string
      if (targetCompany?.name === M41_COMPANY_NAME) {
        m41CompanyId = activeCompanyId
      }

      // 2. Owner signs in cleanly via UI & inspects /settings/company AI section
      await signInViaUI(page, liveConfig.email, liveConfig.password)
      const switcher = page.getByLabel('Switch company')
      if (await switcher.isVisible()) {
        await switcher.selectOption(activeCompanyId)
      }

      await page.getByRole('link', { name: 'Company Settings' }).first().click()
      await expect(page).toHaveURL(/\/settings\/company/)
      await expect(
        page.getByRole('heading', { name: 'AI Infrastructure & Usage Controls' }),
      ).toBeVisible({ timeout: 20_000 })

      await expect(page.getByTestId('ai-availability-badge')).toHaveText(
        /Available|Paused for Company|Disabled \/ Unavailable/,
        { timeout: 15_000 },
      )
      await expect(page.getByTestId('ai-requests-used')).toBeVisible()
      await expect(page.getByTestId('ai-tokens-used')).toBeVisible()
      await expect(page.getByTestId('ai-concurrency-used')).toBeVisible()

      // 3. Owner updates Monthly Request Limit cleanly (never runs paid Gemini call in suite) & restores it
      const reqInput = page.getByLabel('Monthly request limit')
      restoreLimitValue = await reqInput.inputValue()
      const nextLimit = restoreLimitValue === '4999' ? '4998' : '4999'
      await reqInput.fill(nextLimit)
      await page.getByRole('button', { name: 'Save AI Settings' }).click()
      await expect(
        page.getByText('Company AI usage controls updated.'),
      ).toBeVisible({ timeout: 15_000 })

      await reqInput.fill(restoreLimitValue)
      await page.getByRole('button', { name: 'Save AI Settings' }).click()
      await expect(
        page.getByText('Company AI usage controls updated.'),
      ).toBeVisible({ timeout: 15_000 })
      restoreLimitValue = null

      // 4. Verify zero secret leakage in AI API payloads and rendered DOM
      const renderedHtml = await page.content()
      const combined = `${renderedHtml}\n${capturedAiResponses.join('\n')}`
      expect(combined).not.toMatch(/AIza[0-9A-Za-z_-]{16,}/)
      expect(combined).not.toMatch(/ai_usage_attestation_secret/i)
      expect(combined).not.toMatch(/gemini_api_key/i)

      // 5. Verify unauthorized user / estimator cannot modify settings in live browser
      if (secondSupabase && m41CompanyId) {
        const { data: userBData } = await secondSupabase.auth.getUser()
        secondUserId = userBData.user?.id ?? null
        expect(secondUserId).toBeTruthy()

        const { error: addEstErr } = await ownerSupabase
          .from('company_members')
          .insert({
            company_id: m41CompanyId,
            user_id: secondUserId,
            role: 'estimator',
          })
        expect(addEstErr).toBeNull()

        // Sign out User A and sign in User B -> confirm read-only AI controls in live UI
        await page.getByRole('button', { name: 'Sign out' }).first().click()
        await expect(page).toHaveURL(/\/login/, { timeout: 20_000 })

        await signInViaUI(page, secondConfig.email, secondConfig.password)
        const bSwitcher = page.getByLabel('Switch company')
        await expect(bSwitcher).toBeVisible({ timeout: 15_000 })
        await bSwitcher.selectOption(m41CompanyId)
        await page.getByRole('link', { name: 'Company Settings' }).first().click()
        await expect(
          page.getByText(/has read-only visibility into AI limits and usage/i),
        ).toBeVisible({ timeout: 20_000 })
        await expect(page.getByLabel('Monthly request limit')).toBeDisabled()
        await expect(
          page.getByRole('button', { name: 'Save AI Settings' }),
        ).toHaveCount(0)
        await expect(
          page.getByRole('button', { name: 'Run Connectivity Check' }),
        ).toHaveCount(0)
      }
    } finally {
      if (m41CompanyId && secondUserId) {
        await ownerSupabase
          .from('company_members')
          .delete()
          .eq('company_id', m41CompanyId)
          .eq('user_id', secondUserId)
      }
      if (restoreLimitValue !== null) {
        const { data: sess } = await ownerSupabase.auth.getSession()
        const tok = sess.session?.access_token
        const cid = m41CompanyId
        if (tok && cid) {
          await page.request.patch('/api/v1/ai/settings', {
            headers: {
              Authorization: `Bearer ${tok}`,
              'X-Company-ID': cid,
            },
            data: { monthly_request_limit: Number(restoreLimitValue) || 500 },
          })
        }
      }
      await ownerSupabase.auth.signOut()
      if (secondSupabase) {
        await secondSupabase.auth.signOut()
      }
    }
  })
})
