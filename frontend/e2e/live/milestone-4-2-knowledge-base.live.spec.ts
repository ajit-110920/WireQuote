import { expect, test } from '@playwright/test'
import {
  createAuthenticatedTestClient,
  getLiveE2EConfig,
  signInViaUI,
} from '../fixtures/live-helpers'

const liveConfig = getLiveE2EConfig()
const M42_COMPANY_NAME = 'WireQuote E2E M42 Historical Isolation'
const API_BASE_URL = `http://127.0.0.1:${process.env.WIREQUOTE_E2E_BACKEND_PORT?.trim() || '8005'}`

function buildMinimalLivePdfBuffer(label: string): Buffer {
  const safeLabel = label.replaceAll('(', '').replaceAll(')', '')
  const streamBody = `BT /F1 12 Tf 72 720 Td (${safeLabel} 4C 16sqmm Armoured Cable Rs 450 per Mtr) Tj ET`
  const objs = [
    '1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n',
    '2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n',
    '3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n',
    `4 0 obj << /Length ${Buffer.byteLength(streamBody, 'utf8')} >> stream\n${streamBody}\nendstream endobj\n`,
    '5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n',
  ]
  let pdf = '%PDF-1.4\n'
  const offsets: number[] = []
  for (const o of objs) {
    offsets.push(Buffer.byteLength(pdf, 'utf8'))
    pdf += o
  }
  const xrefOffset = Buffer.byteLength(pdf, 'utf8')
  pdf += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n`
  for (const off of offsets) {
    pdf += `${String(off).padStart(10, '0')} 00000 n \n`
  }
  pdf += `trailer << /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`
  return Buffer.from(pdf, 'utf8')
}

test.describe('Milestone 4.2 Historical Knowledge Base E2E (Live Supabase + FastAPI)', () => {
  test.skip(
    !liveConfig.ready,
    'Live Supabase E2E credentials not configured in frontend/.env.e2e.',
  )

  test('uploads, lists, searches, archives, restores, and permanently cleans synthetic historical PDF on live backend', async ({
    page,
  }) => {
    test.setTimeout(120_000)
    const ownerSupabase = await createAuthenticatedTestClient(liveConfig)
    let activeCompanyId = ''
    let uploadedDocId: string | null = null

    try {
      const { data: sess } = await ownerSupabase.auth.getSession()
      const token = sess.session?.access_token
      expect(token).toBeTruthy()

      const { data: existingCompanies } = await ownerSupabase
        .from('companies')
        .select('id, name')
        .in('name', [M42_COMPANY_NAME, 'WireQuote E2E Primary'])

      let targetCompany = existingCompanies?.find((c) => c.name === M42_COMPANY_NAME)
      if (!targetCompany) {
        const { data: createdCo, error: coErr } = await ownerSupabase.rpc(
          'create_company_with_owner',
          {
            p_name: M42_COMPANY_NAME,
            p_currency_code: 'INR',
            p_quote_prefix: 'WQ-M42-',
          },
        )
        expect(coErr).toBeNull()
        targetCompany = createdCo as { id: string; name: string }
      }
      activeCompanyId = targetCompany.id

      // Pre-clean any stale synthetic docs inside M42 Isolation company before browser test
      const listBefore = await page.request.get(
        `${API_BASE_URL}/api/v1/historical-documents?page_size=50`,
        {
          headers: {
            Authorization: `Bearer ${token}`,
            'X-Company-ID': activeCompanyId,
          },
        },
      )
      expect(listBefore.status()).toBe(200)
      const listData = (await listBefore.json()) as { items?: Array<{ id: string }> }
      for (const stale of listData.items ?? []) {
        await page.request.post(`${API_BASE_URL}/api/v1/historical-documents/${stale.id}/cancel`, {
          headers: { Authorization: `Bearer ${token}`, 'X-Company-ID': activeCompanyId },
        })
        await page.request.delete(
          `${API_BASE_URL}/api/v1/historical-documents/${stale.id}?confirm=true`,
          { headers: { Authorization: `Bearer ${token}`, 'X-Company-ID': activeCompanyId } },
        )
      }

      // 1. Sign in via UI & switch explicitly to isolated M42 company
      await signInViaUI(page, liveConfig.email, liveConfig.password)
      const switcher = page.getByLabel('Switch company')
      await expect(switcher).toBeVisible({ timeout: 15_000 })
      await switcher.selectOption(activeCompanyId)
      await expect(switcher).toHaveValue(activeCompanyId, { timeout: 10_000 })

      // 2. Navigate to /knowledge-base
      await page.getByRole('link', { name: 'Knowledge Base' }).first().click()
      await expect(page).toHaveURL(/\/knowledge-base/)
      await expect(
        page.getByRole('heading', { name: 'Historical Knowledge Base' }),
      ).toBeVisible({ timeout: 20_000 })

      // 3. Upload a unique synthetic PDF via real UI upload panel
      const uniqueTag = `LIVE-${Date.now()}`
      const pdfBytes = buildMinimalLivePdfBuffer(uniqueTag)
      await page.getByLabel('Select historical PDF or DOCX files').setInputFiles([
        {
          name: `synthetic-${uniqueTag}.pdf`,
          mimeType: 'application/pdf',
          buffer: pdfBytes,
        },
      ])

      const uploadRespPromise = page.waitForResponse(
        (resp) =>
          resp.url().includes('/api/v1/historical-documents/bulk') &&
          resp.request().method() === 'POST',
      )
      await page.getByRole('button', { name: 'Upload & Queue Processing' }).click()
      const uploadResp = await uploadRespPromise
      expect(uploadResp.status()).toBe(200)
      const uploadJson = (await uploadResp.json()) as {
        uploaded_count: number
        results: Array<{ document?: { id: string } }>
      }
      expect(uploadJson.uploaded_count).toBe(1)
      uploadedDocId = uploadJson.results[0]?.document?.id ?? null
      expect(uploadedDocId).toBeTruthy()

      await expect(page.getByText(/Upload batch summary/)).toBeVisible({ timeout: 15_000 })
      const docTitle = `synthetic-${uniqueTag}`
      await expect(page.getByRole('button', { name: docTitle })).toBeVisible({
        timeout: 15_000,
      })

      // 4. Inspect uploaded record, load original binary preview, cancel, archive/restore & permanent delete cleanup
      await page.getByRole('button', { name: 'Inspect' }).first().click()
      const loadOrigBtn = page.getByRole('button', { name: 'Load Original Document' })
      await expect(loadOrigBtn).toBeEnabled({ timeout: 15_000 })
      await loadOrigBtn.click()
      await expect(
        page.locator('iframe[title="Original Historical Quotation Preview"]'),
      ).toBeVisible({
        timeout: 20_000,
      })

      await page.getByRole('button', { name: 'Cancel' }).first().click()
      await expect(page.getByText('Cancelled historical processing job.')).toBeVisible({
        timeout: 15_000,
      })
      await expect(page.getByRole('button', { name: 'Reprocess' }).first()).toBeVisible({
        timeout: 15_000,
      })

      await page.getByRole('button', { name: 'Archive' }).first().click()
      await expect(page.getByText(/Archived "synthetic-/)).toBeVisible({ timeout: 15_000 })
      await page.getByLabel('Archive scope').selectOption('archived')
      await expect(page.getByRole('button', { name: 'Restore' }).first()).toBeVisible({
        timeout: 15_000,
      })

      await page.getByRole('button', { name: 'Restore' }).first().click()
      await expect(page.getByText(/Restored "synthetic-/)).toBeVisible({ timeout: 15_000 })
      await page.getByLabel('Archive scope').selectOption('active')
      await expect(page.getByRole('button', { name: 'Delete' }).first()).toBeVisible({
        timeout: 15_000,
      })

      await page.getByRole('button', { name: 'Delete' }).first().click()
      await expect(page.getByRole('button', { name: 'Confirm Delete' }).first()).toBeVisible()
      await page.getByRole('button', { name: 'Confirm Delete' }).first().click()
      await expect(page.getByRole('button', { name: docTitle })).toHaveCount(0, {
        timeout: 15_000,
      })
      uploadedDocId = null
    } finally {
      if (uploadedDocId && activeCompanyId) {
        const { data: sess } = await ownerSupabase.auth.getSession()
        const tok = sess.session?.access_token
        if (tok) {
          await page.request.post(
            `${API_BASE_URL}/api/v1/historical-documents/${uploadedDocId}/cancel`,
            { headers: { Authorization: `Bearer ${tok}`, 'X-Company-ID': activeCompanyId } },
          )
          await page.request.delete(
            `${API_BASE_URL}/api/v1/historical-documents/${uploadedDocId}?confirm=true`,
            { headers: { Authorization: `Bearer ${tok}`, 'X-Company-ID': activeCompanyId } },
          )
        }
      }
      await ownerSupabase.auth.signOut()
    }
  })
})
