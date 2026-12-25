import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'

test.describe('Milestone 4.6 Conversational AI Assistant (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials missing in frontend/.env.e2e.',
  )

  test('executes full draft quantity change, accept, refresh persistence, undo, redo, PDF/DOCX download & company switch', async ({
    page,
  }) => {
    test.setTimeout(150_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: companies } = await supabase
      .from('companies')
      .select('id, name')
      .in('name', [PRIMARY_COMPANY_NAME, SECONDARY_COMPANY_NAME])

    const primaryCo = companies?.find((c) => c.name === PRIMARY_COMPANY_NAME)
    const secondaryCo = companies?.find((c) => c.name === SECONDARY_COMPANY_NAME)
    expect(primaryCo?.id).toBeTruthy()
    expect(secondaryCo?.id).toBeTruthy()
    const companyId = primaryCo!.id as string

    const { error: probeErr } = await supabase
      .from('assistant_conversations')
      .select('id')
      .limit(1)
    test.skip(Boolean(probeErr), 'Migration 0025 not yet applied to remote Supabase.')

    // Clean up any leftover test conversations on Primary
    const { data: existingConvs } = await supabase
      .from('assistant_conversations')
      .select('id')
      .eq('company_id', companyId)
    for (const row of existingConvs ?? []) {
      await supabase.rpc('delete_assistant_conversation', {
        p_company_id: companyId,
        p_conversation_id: row.id as string,
      })
    }

    // Ensure a customer exists on Primary
    const { data: custRows } = await supabase
      .from('customers')
      .select('id')
      .eq('company_id', companyId)
      .limit(1)
    let customerId = custRows?.[0]?.id as string | undefined
    if (!customerId) {
      const { data: createdCust, error: custErr } = await supabase
        .from('customers')
        .insert({
          company_id: companyId,
          customer_type: 'business',
          name: 'WireQuote E2E M46 Browser Customer',
        })
        .select('id')
        .single()
      expect(custErr).toBeNull()
      customerId = createdCust!.id as string
    }

    // Create a clean synthetic draft quotation: 100 mtr x 50.00 + 18% GST = 5,900.00
    const { data: draft, error: draftErr } = await supabase.rpc('save_quotation_draft', {
      p_company_id: companyId,
      p_quotation_id: null,
      p_expected_version: null,
      p_header: {
        customer_id: customerId,
        title: 'M46 Live Browser Draft',
        quotation_date: '2026-12-25',
        gst_pricing_mode: 'exclusive',
        tax_mode: 'cgst_sgst',
        discount_type: 'none',
        discount_value: '0',
      },
      p_sections: [],
      p_items: [
        {
          item_type: 'custom',
          name: '2.5 sq mm Copper Wire',
          unit_name: 'Meter',
          unit_symbol: 'mtr',
          quantity: '100',
          unit_price: '50.00',
          discount_type: 'none',
          discount_value: '0',
          tax_treatment: 'taxable',
          gst_rate: '18',
        },
      ],
      p_internal_notes: 'M46 browser internal note',
    })
    expect(draftErr).toBeNull()
    const quotationId = (draft as { id: string }).id

    try {
      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }
      await page.getByLabel('Switch company').selectOption(companyId)
      await expect(page.getByRole('heading', { name: PRIMARY_COMPANY_NAME })).toBeVisible({
        timeout: 25_000,
      })

      const contextPanel = page.locator('aside').filter({ hasText: 'Active Quotation Context' })

      // 1. Open existing draft quotation -> click Ask AI Assistant
      await page.goto(`/quotations/${quotationId}`)
      await expect(page.getByRole('button', { name: 'Ask AI Assistant' })).toBeVisible({
        timeout: 25_000,
      })
      await page.getByRole('button', { name: 'Ask AI Assistant' }).click()
      await expect(page).toHaveURL(new RegExp(`/assistant\\?quotationId=${quotationId}`))
      await expect(contextPanel.getByText('M46 Live Browser Draft')).toBeVisible({ timeout: 25_000 })
      await expect(contextPanel.getByText(/5,?900\.0/)).toBeVisible({ timeout: 15_000 })

      // 2. Request quantity modification 100 -> 150
      await page.getByRole('button', { name: 'New Chat' }).click()
      await expect(page.getByRole('button', { name: 'Quotation Assistant', exact: true })).toBeVisible({
        timeout: 15_000,
      })
      await page.getByLabel('Assistant message').fill('Change quantity of copper wire to 150')
      await page.getByRole('button', { name: 'Send' }).click()
      await expect(page.getByTestId('assistant-proposal-card')).toBeVisible({ timeout: 25_000 })

      // 3 & 4. Accept proposal -> verify saved, qty 150, total 8850.00
      await page.getByRole('button', { name: 'Accept Changes' }).click()
      await expect(page.getByTestId('assistant-proposal-card')).toContainText('saved', {
        timeout: 25_000,
      })
      await expect(contextPanel.getByText(/8,?850\.0/)).toBeVisible({ timeout: 20_000 })

      // 5. Refresh browser and confirm persistence
      await page.reload()
      await expect(page.getByText('Change quantity of copper wire to 150')).toBeVisible({
        timeout: 25_000,
      })
      await expect(contextPanel.getByText(/8,?850\.0/)).toBeVisible({ timeout: 20_000 })

      // 6. Undo -> verify undone & original total 5900.00 restored
      await page.getByRole('button', { name: 'Undo Change' }).click()
      await expect(page.getByTestId('assistant-proposal-card')).toContainText('undone', {
        timeout: 25_000,
      })
      await expect(contextPanel.getByText(/5,?900\.0/)).toBeVisible({ timeout: 20_000 })

      // 7. Redo -> verify saved & updated total 8850.00 restored
      await page.getByRole('button', { name: 'Redo Change' }).click()
      await expect(page.getByTestId('assistant-proposal-card')).toContainText('saved', {
        timeout: 25_000,
      })
      await expect(contextPanel.getByText(/8,?850\.0/)).toBeVisible({ timeout: 20_000 })

      // 8. Open saved quotation -> verify PDF & DOCX downloads return 200 OK
      await page.getByRole('link', { name: 'Open in Quotation Editor' }).click()
      await expect(page).toHaveURL(new RegExp(`/quotations/${quotationId}`))
      await expect(page.getByText(/8,850\.00/).first()).toBeVisible({ timeout: 25_000 })

      const [pdfResp] = await Promise.all([
        page.waitForResponse(
          (r) => r.url().includes(`/quotations/${quotationId}/documents/pdf`) && r.status() === 200,
          { timeout: 30_000 },
        ),
        page.getByRole('button', { name: 'Download PDF' }).click(),
      ])
      expect((await pdfResp.body()).length).toBeGreaterThan(500)

      const [docxResp] = await Promise.all([
        page.waitForResponse(
          (r) => r.url().includes(`/quotations/${quotationId}/documents/docx`) && r.status() === 200,
          { timeout: 30_000 },
        ),
        page.getByRole('button', { name: 'Download Word' }).click(),
      ])
      expect((await docxResp.body()).length).toBeGreaterThan(500)

      // 9. Switch company on /assistant -> verify quotation context cleared
      await page.goto(`/assistant?quotationId=${quotationId}`)
      await expect(page.getByText('M46 Live Browser Draft')).toBeVisible({ timeout: 20_000 })
      await page.getByLabel('Switch company').selectOption(secondaryCo!.id as string)
      await expect(page.getByText(/No quotation linked/i)).toBeVisible({ timeout: 20_000 })
    } finally {
      // Clean up test conversations & archive test quotation
      const { data: cleanupConvs } = await supabase
        .from('assistant_conversations')
        .select('id')
        .eq('company_id', companyId)
      for (const row of cleanupConvs ?? []) {
        await supabase.rpc('delete_assistant_conversation', {
          p_company_id: companyId,
          p_conversation_id: row.id as string,
        })
      }
      await supabase.rpc('set_quotation_active_state', {
        p_company_id: companyId,
        p_quotation_id: quotationId,
        p_is_active: false,
      })
    }
  })
})
