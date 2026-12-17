import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.1 AI Settings E2E (Chromium Mocked)', () => {
  test('displays AI availability, usage, reserved tokens, owner updates, error handling, role restriction, and zero secret exposure', async ({
    page,
  }) => {
    test.setTimeout(60_000)
    const state = await installMockBackend(page)
    const aiResponses: string[] = []
    page.on('response', async (resp) => {
      if (resp.url().includes('/api/v1/ai/')) {
        try {
          aiResponses.push(await resp.text())
        } catch {
          // Ignore aborted responses
        }
      }
    })

    // 1. Login and create a workspace
    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/onboarding/)

    await page.getByLabel(/Company name/i).fill('VoltAI Electrical Pvt Ltd')
    await page.getByLabel(/Quote prefix/i).fill('VAI-')
    await page.getByRole('button', { name: 'Create Company Workspace' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    const companyId = Array.from(state.companies.keys())[0]
    state.aiUsageByCompany.set(companyId, {
      billing_period_start: '2026-12-01',
      requests_used: 4,
      succeeded_count: 3,
      failed_count: 1,
      active_concurrent_requests: 1,
      reserved_tokens: 240,
      input_tokens: 320,
      output_tokens: 180,
      total_tokens: 500,
      partial_usage_count: 0,
      estimated_cost_usd: null,
    })

    // 2. Navigate to Company Settings and inspect AI Infrastructure section
    await page.getByRole('link', { name: 'Manage Company Settings' }).click()
    await expect(page).toHaveURL(/\/settings\/company/)
    await expect(
      page.getByRole('heading', { name: 'AI Infrastructure & Usage Controls' }),
    ).toBeVisible()
    await expect(page.getByTestId('ai-availability-badge')).toHaveText('Available')
    await expect(page.getByTestId('ai-requests-used')).toHaveText('4 / 500')
    await expect(page.getByTestId('ai-tokens-used')).toHaveText('500')
    await expect(page.getByText(/240 reserved/)).toBeVisible()
    await expect(page.getByTestId('ai-concurrency-used')).toHaveText('1 / 5')

    // 3. Owner updates configuration & verifies persistence
    await page.getByLabel('Monthly request limit').fill('750')
    await page.getByLabel('Monthly token limit (optional)').fill('1500000')
    await page.getByLabel('Max concurrent AI requests').fill('3')
    await page.getByRole('button', { name: 'Save AI Settings' }).click()
    await expect(page.getByText('Company AI usage controls updated.')).toBeVisible()

    await page.reload()
    await expect(page.getByLabel('Monthly request limit')).toHaveValue('750')
    await expect(page.getByLabel('Monthly token limit (optional)')).toHaveValue('1500000')
    await expect(page.getByLabel('Max concurrent AI requests')).toHaveValue('3')

    // 4. Company-level pause updates badge and keeps inputs graceful
    const toggle = page.getByLabel('Enable AI features for this company')
    await toggle.uncheck()
    await page.getByRole('button', { name: 'Save AI Settings' }).click()
    await expect(page.getByTestId('ai-availability-badge')).toHaveText(
      'Paused for Company',
    )
    await expect(
      page.getByRole('button', { name: 'Run Connectivity Check' }),
    ).toBeDisabled()

    await toggle.check()
    await page.getByRole('button', { name: 'Save AI Settings' }).click()
    await expect(page.getByTestId('ai-availability-badge')).toHaveText('Available')

    // 5. Graceful error handling on save failure & provider smoke failure
    state.failNextAiPatch = true
    await page.getByRole('button', { name: 'Save AI Settings' }).click()
    await expect(
      page.getByText('Simulated AI settings persistence failure.'),
    ).toBeVisible()

    state.failNextAiSmokeTest = true
    await page.getByRole('button', { name: 'Run Connectivity Check' }).click()
    await expect(
      page.getByText('AI provider is temporarily unavailable. Please retry shortly.'),
    ).toBeVisible()

    // 6. Platform-disabled state renders disabled badge and notice
    state.aiPlatformEnabled = false
    await page.reload()
    await expect(page.getByTestId('ai-availability-badge')).toHaveText(
      'Disabled / Unavailable',
    )
    await expect(
      page.getByText(/Platform AI is currently disabled by server configuration/),
    ).toBeVisible()
    state.aiPlatformEnabled = true

    // 7. Unauthorized non-admin role (estimator) gets read-only UI
    state.memberships[0].role = 'estimator'
    await page.reload()
    await expect(
      page.getByText(/has read-only visibility into AI limits and usage/i),
    ).toBeVisible()
    await expect(page.getByLabel('Monthly request limit')).toBeDisabled()
    await expect(page.getByRole('button', { name: 'Save AI Settings' })).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Run Connectivity Check' }),
    ).toHaveCount(0)

    // 8. Verify zero API keys or signing secrets leaked in browser responses or DOM
    const html = await page.content()
    const combined = `${html}\n${aiResponses.join('\n')}`
    expect(combined).not.toMatch(/AIza[0-9A-Za-z_-]{16,}/)
    expect(combined).not.toMatch(/ai_usage_attestation_secret/i)
    expect(combined).not.toMatch(/gemini_api_key/i)
  })
})
