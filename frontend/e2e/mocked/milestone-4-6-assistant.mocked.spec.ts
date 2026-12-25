import { expect, test } from '@playwright/test'
import { installMockBackend } from '../fixtures/mock-backend'

test.describe('Milestone 4.6 Conversational AI Assistant (Mocked Chromium)', () => {
  test('opens /assistant, sends multilingual command, reviews proposal preview, accepts & undoes', async ({
    page,
  }) => {
    test.setTimeout(90_000)
    const state = await installMockBackend(page)
    const now = '2026-12-24T00:00:00Z'
    const companyId = 'aaaaaaaa-0000-0000-0000-000000000046'

    state.companies.set(companyId, {
      id: companyId,
      name: 'WireQuote E2E Electricals',
      slug: null,
      email: null,
      phone: null,
      address: null,
      website: null,
      tax_id: null,
      currency_code: 'INR',
      default_tax_rate: 18,
      quote_prefix: 'WQ-',
      terms_and_conditions: null,
      logo_path: null,
      created_by: state.userId,
      created_at: now,
      updated_at: now,
    })
    state.memberships.push({
      id: 'mem-assistant-1',
      company_id: companyId,
      user_id: state.userId,
      role: 'owner',
      is_active: true,
      created_at: now,
    })

    let convCreated = false
    let proposalStatus: 'pending' | 'accepted' | 'rejected' | 'undone' = 'pending'

    await page.route('**/api/v1/assistant/suggested-prompts*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          prompts: ['Add 10 fan points', 'Is quotation mein 5 percent discount lagao'],
          role: 'owner',
          has_active_quotation: false,
        }),
      })
    })

    await page.route('**/api/v1/assistant/conversations?*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          items: convCreated
            ? [
                {
                  id: 'conv-46-1',
                  company_id: companyId,
                  title: 'New Conversation',
                  preferred_language: 'auto',
                  active_quotation_id: null,
                  context_state: {},
                  message_count: 2,
                  is_archived: false,
                },
              ]
            : [],
          total: convCreated ? 1 : 0,
          page: 1,
          page_size: 20,
        }),
      })
    })

    await page.route('**/api/v1/assistant/conversations', async (route) => {
      if (route.request().method() === 'POST') {
        convCreated = true
        await route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'conv-46-1',
            company_id: companyId,
            title: 'New Conversation',
            preferred_language: 'auto',
            active_quotation_id: null,
            context_state: {},
            message_count: 0,
            is_archived: false,
          }),
        })
        return
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ items: [], total: 0, page: 1, page_size: 20 }),
      })
    })

    await page.route('**/api/v1/assistant/conversations/conv-46-1', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          conversation: {
            id: 'conv-46-1',
            company_id: companyId,
            title: 'New Conversation',
            preferred_language: 'auto',
            active_quotation_id: null,
            context_state: {},
            message_count: 0,
            is_archived: false,
          },
          messages: [],
          pending_proposal: null,
        }),
      })
    })

    await page.route('**/api/v1/assistant/conversations/conv-46-1/messages', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          replayed: false,
          detected_language: 'hinglish',
          intent: 'apply_discount',
          orchestration_mode: 'deterministic',
          user_message: {
            id: 'm-1',
            conversation_id: 'conv-46-1',
            role: 'user',
            content: 'Is quotation mein 5 percent discount lagao',
            structured_payload: {},
            orchestration_mode: 'deterministic',
          },
          assistant_message: {
            id: 'm-2',
            conversation_id: 'conv-46-1',
            role: 'assistant',
            content: 'Maine review ke liye 5% discount ka preview banaya hai.',
            structured_payload: {},
            orchestration_mode: 'deterministic',
          },
          proposal: {
            id: 'prop-46-1',
            conversation_id: 'conv-46-1',
            action_batch: [
              {
                action_type: 'apply_discount',
                summary: 'Apply 5% quotation-level discount.',
                requires_confirmation: true,
                current_value: '0 (none)',
                proposed_value: '5% (percentage)',
              },
            ],
            preview_summary: {
              previous_total: 'INR 10,000.00',
              updated_total: 'INR 9,500.00',
              financial_difference: 'INR -500.00',
              currency_code: 'INR',
              affected_items: [],
              warnings: [],
              assumptions: [],
              preserves_manual_rates: true,
            },
            status: proposalStatus,
          },
          references: [],
          warnings: [],
          ai_requests_made: 0,
          tokens_used: 0,
          latency_ms: 12.4,
        }),
      })
    })

    await page.route('**/api/v1/assistant/proposals/prop-46-1/resolve', async (route) => {
      const body = JSON.parse(route.request().postData() || '{}') as { action?: string }
      proposalStatus =
        body.action === 'undo'
          ? 'undone'
          : body.action === 'reject'
            ? 'rejected'
            : ('saved' as 'accepted')
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          replayed: false,
          proposal_id: 'prop-46-1',
          proposal_status: proposalStatus,
          saved_to_database: body.action !== 'reject',
          updated_grand_total: body.action === 'undo' ? '10000.00' : '9500.00',
          currency_code: 'INR',
          message: `Proposal ${body.action} completed.`,
          warnings: [],
        }),
      })
    })

    await page.goto('/login')
    await page.getByLabel('Work email').fill(state.email)
    await page.getByLabel('Password').fill(state.password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page).toHaveURL(/\/dashboard/)

    await page.goto('/assistant')
    await expect(page.getByRole('heading', { name: 'AI Assistant' })).toBeVisible()

    await page.getByLabel('Assistant message').fill('Is quotation mein 5 percent discount lagao')
    await page.getByRole('button', { name: 'Send' }).click()

    await expect(page.getByTestId('assistant-proposal-card')).toBeVisible()
    await expect(page.getByText(/INR 9,500\.00/)).toBeVisible()

    await page.getByRole('button', { name: 'Accept Changes' }).click()
    await expect(page.getByRole('button', { name: 'Undo Change' })).toBeVisible()

    await page.getByRole('button', { name: 'Undo Change' }).click()
    await expect(page.getByTestId('assistant-proposal-card')).toContainText('undone')
    await expect(page.getByRole('button', { name: 'Redo Change' })).toBeVisible()

    await page.getByRole('button', { name: 'Redo Change' }).click()
    await expect(page.getByTestId('assistant-proposal-card')).toContainText('saved')
  })
})
