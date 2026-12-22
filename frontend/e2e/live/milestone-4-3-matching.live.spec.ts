import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const PRIMARY_COMPANY_NAME = 'WireQuote E2E Primary'
const SECONDARY_COMPANY_NAME = 'WireQuote E2E Secondary'

test.describe('Milestone 4.3 Intelligent Catalogue Matching (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials missing in frontend/.env.e2e.',
  )

  test('executes full matching workflow, ambiguity confirmation, manual fallback, combined intent, draft persistence, and clean company switching against live Supabase', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const supabase = await createAuthenticatedTestClient(liveConfig)
    const { data: userData } = await supabase.auth.getUser()
    const userId = userData.user?.id
    expect(userId).toBeTruthy()

    let primaryCompanyId: string | null = null
    let secondaryCompanyId: string | null = null
    let createdQuoteNumber: string | null = null

    try {
      const { data: companies, error: lookupErr } = await supabase
        .from('companies')
        .select('id, name')
        .in('name', [PRIMARY_COMPANY_NAME, SECONDARY_COMPANY_NAME])
      expect(lookupErr).toBeNull()

      const byName = new Map(
        (companies ?? []).map((c: { id: string; name: string }) => [c.name, c.id]),
      )
      primaryCompanyId = byName.get(PRIMARY_COMPANY_NAME) ?? null
      secondaryCompanyId = byName.get(SECONDARY_COMPANY_NAME) ?? null
      expect(primaryCompanyId).toBeTruthy()
      expect(secondaryCompanyId).toBeTruthy()

      // Ensure Customer in Primary Company
      const { data: custList } = await supabase
        .from('customers')
        .select('id, is_active')
        .eq('company_id', primaryCompanyId)
        .eq('name', 'WireQuote E2E Customer')
        .limit(1)
      let customerId: string
      if (custList && custList.length > 0) {
        customerId = custList[0].id
        if (!custList[0].is_active) {
          await supabase.from('customers').update({ is_active: true }).eq('id', customerId)
        }
      } else {
        const { data: insCust, error: custErr } = await supabase
          .from('customers')
          .insert({
            company_id: primaryCompanyId,
            customer_type: 'business',
            name: 'WireQuote E2E Customer',
            state: 'Maharashtra',
            created_by: userId,
          })
          .select('id')
          .single()
        expect(custErr).toBeNull()
        customerId = insCust.id
      }

      // Helper to upsert reusable active catalogue fixtures in isolated Primary E2E company
      const ensureMaterial = async (fields: {
        material_code: string
        name: string
        brand: string
        model_number: string
        specifications: string
        selling_price: string
        gst_rate: string
      }) => {
        const { data: found } = await supabase
          .from('materials')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('material_code', fields.material_code)
          .maybeSingle()
        if (found?.id) {
          await supabase
            .from('materials')
            .update({ ...fields, is_active: true })
            .eq('id', found.id)
          return
        }
        const { error: insErr } = await supabase.from('materials').insert({
          company_id: primaryCompanyId,
          ...fields,
          is_active: true,
          created_by: userId,
        })
        expect(insErr).toBeNull()
      }

      const ensureService = async (fields: {
        service_code: string
        name: string
        description: string
        selling_price: string
        gst_rate: string
      }) => {
        const { data: found } = await supabase
          .from('services')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('service_code', fields.service_code)
          .maybeSingle()
        if (found?.id) {
          await supabase
            .from('services')
            .update({ ...fields, is_active: true })
            .eq('id', found.id)
          return
        }
        const { error: insErr } = await supabase.from('services').insert({
          company_id: primaryCompanyId,
          ...fields,
          is_active: true,
          created_by: userId,
        })
        expect(insErr).toBeNull()
      }

      await ensureMaterial({
        material_code: 'M43-E2E-4C16',
        name: '4 Core 16 sq mm XLPE Armoured Cable',
        brand: 'Polycab',
        model_number: 'PC-4C16-E2E',
        specifications: '4C x 16 sq mm Copper XLPE Armoured',
        selling_price: '450.00',
        gst_rate: '18.00',
      })
      await ensureMaterial({
        material_code: 'M43-E2E-32SC',
        name: '32A SP MCB C-Curve 10kA',
        brand: 'Schneider',
        model_number: 'A9N32SP',
        specifications: '32A 1P C-curve 10kA MCB',
        selling_price: '385.00',
        gst_rate: '18.00',
      })
      await ensureMaterial({
        material_code: 'M43-E2E-32HV',
        name: '32A SP MCB C-Curve 10kA (Havells)',
        brand: 'Havells',
        model_number: 'HV-32SP',
        specifications: '32A 1P C-curve 10kA MCB',
        selling_price: '340.00',
        gst_rate: '18.00',
      })
      await ensureMaterial({
        material_code: 'M43-E2E-CND25',
        name: '25mm Heavy Duty PVC Conduit Pipe',
        brand: 'Precision',
        model_number: 'PR-25PVC',
        specifications: '25mm PVC Electrical Conduit',
        selling_price: '52.00',
        gst_rate: '18.00',
      })
      await ensureService({
        service_code: 'M43-E2E-SRV-CBL',
        name: 'Armoured Cable Laying & Termination Labour',
        description: 'Trench laying and cable glanding work',
        selling_price: '125.00',
        gst_rate: '18.00',
      })

      await signInViaUI(page, liveConfig.email, liveConfig.password)
      if (!page.url().includes('/dashboard')) {
        await page.goto('/dashboard')
      }

      await page.getByLabel('Switch company').selectOption(primaryCompanyId as string)
      await expect(
        page.getByRole('heading', { name: PRIMARY_COMPANY_NAME }),
      ).toBeVisible({ timeout: 25_000 })

      await page.goto('/quotations/new')
      await expect(page.getByText('Intelligent Catalogue Matcher')).toBeVisible({ timeout: 20_000 })

      await page.getByLabel('Select customer').selectOption(customerId)
      const uniqueTitle = `M43 Matching Live Quote ${String(Date.now()).slice(-5)}`
      await page.getByLabel(/Quotation title/i).fill(uniqueTitle)
      await page.getByLabel('Supplier / Company state').fill('Maharashtra')
      await page.getByLabel('Place of supply state').fill('Maharashtra')

      await page.getByRole('button', { name: 'Match Requirements' }).click()
      await expect(page.getByLabel(/Requirements/)).toBeVisible()

      // Keep automated Playwright E2E deterministic & free of external paid Gemini calls
      await page.getByLabel('Use AI semantic fallback').uncheck()

      // Multi-line batch testing: exact code, ambiguous multi-brand, combined supply+labour, incompatible 1.5 sq mm, manual fallback
      await page.getByLabel(/Requirements/).fill(
        [
          'M43-E2E-4C16 | 10',
          '32A SP MCB',
          'Supply and installation of 4C 16 sq mm XLPE armoured cable',
          '1.5 sq mm Copper Wire',
          'Special Concealed Conduit Raceway XYZ',
        ].join('\n'),
      )

      await page.getByRole('button', { name: 'Run Catalogue Match' }).click()

      const row0 = page.getByTestId('match-result-row-0')
      const row1 = page.getByTestId('match-result-row-1')
      const row2 = page.getByTestId('match-result-row-2')
      const row3 = page.getByTestId('match-result-row-3')
      const row4 = page.getByTestId('match-result-row-4')

      await expect(row0).toBeVisible({ timeout: 25_000 })
      await expect(row0).toContainText('M43-E2E-4C16')

      // Row 1: Ambiguous 32A SP MCB -> select alternative & confirm
      await expect(row1).toContainText('ambiguous')
      await row1.getByRole('button', { name: 'Select & Confirm' }).first().click()

      // Row 2: Combined supply + installation -> confirm notice + companion service & reject duplicate
      await expect(row2).toContainText(/Combined supply & installation requirement detected/i)
      await expect(row2).toContainText(/Armoured Cable Laying & Termination Labour/i)
      await row2.getByRole('button', { name: 'Reject' }).click()

      // Row 3: Incompatible 1.5 sq mm -> must be unmatched with cross-section warning -> Keep Custom
      await expect(row3).toContainText('unmatched')
      await expect(row3).toContainText(/Cross-section mismatch/i)
      await row3.getByRole('button', { name: 'Keep Custom' }).click()

      // Row 4: Manual search selection of M43-E2E-CND25 on unmatched item
      const manualInput = row4.getByPlaceholder('Search active company materials & services...')
      await expect(manualInput).toBeVisible()
      await manualInput.fill('M43-E2E-CND25')
      await row4.getByRole('button', { name: 'Search', exact: true }).click()
      await expect(row4.getByRole('button', { name: /25mm Heavy Duty PVC Conduit Pipe/i })).toBeVisible({
        timeout: 15_000,
      })
      await row4.getByRole('button', { name: /25mm Heavy Duty PVC Conduit Pipe/i }).click()

      await page.getByRole('button', { name: /Add 4 Confirmed Item\(s\) to Quotation/ }).click()

      await expect(page.getByTestId('quote-item-row-0')).toBeVisible()
      await expect(page.getByTestId('quote-item-row-3')).toBeVisible()
      await expect(page.getByLabel('Line 1 quantity')).toHaveValue('10.000')
      await expect(page.getByLabel('Line 1 unit price')).toHaveValue('450.00')
      await expect(page.getByLabel('Line 1 GST rate')).toHaveValue('18.00')

      // Save draft & verify persistence across reload
      await page.getByRole('button', { name: 'Create & Save Draft' }).first().click()
      const savedBanner = page.getByText(/Saved draft quotation .* \(v1\)/i)
      await expect(savedBanner).toBeVisible({ timeout: 25_000 })
      const bannerText = (await savedBanner.textContent()) ?? ''
      const m = bannerText.match(/Saved draft quotation ([^\s]+) \(v1\)/)
      createdQuoteNumber = m ? m[1] : null
      expect(createdQuoteNumber).toBeTruthy()

      await page.reload()
      await expect(page.getByRole('heading', { name: new RegExp(createdQuoteNumber as string) })).toBeVisible({
        timeout: 20_000,
      })
      await expect(page.getByTestId('quote-item-row-0')).toBeVisible()
      await expect(page.getByTestId('quote-item-row-3')).toBeVisible()

      // Switch to Secondary company -> navigate to /quotations/new -> ensure zero Primary suggestions/stale state
      await page.getByLabel('Switch company').selectOption(secondaryCompanyId as string)
      await expect(page).toHaveURL(/\/quotations/, { timeout: 20_000 })
      await page.goto('/quotations/new')
      await expect(page.getByText('Intelligent Catalogue Matcher')).toBeVisible({ timeout: 20_000 })
      await page.getByRole('button', { name: 'Match Requirements' }).click()
      await page.getByLabel('Use AI semantic fallback').uncheck()
      await page.getByLabel(/Requirements/).fill('M43-E2E-4C16')
      await page.getByRole('button', { name: 'Run Catalogue Match' }).click()
      await expect(page.getByTestId('match-result-row-0')).toContainText('unmatched', { timeout: 20_000 })
    } finally {
      if (createdQuoteNumber && primaryCompanyId) {
        const { data: qRow } = await supabase
          .from('quotations')
          .select('id')
          .eq('company_id', primaryCompanyId)
          .eq('quotation_number', createdQuoteNumber)
          .maybeSingle()
        if (qRow?.id) {
          await supabase.rpc('set_quotation_active_state', {
            p_company_id: primaryCompanyId,
            p_quotation_id: qRow.id,
            p_is_active: false,
          })
        }
      }
    }
  })
})
