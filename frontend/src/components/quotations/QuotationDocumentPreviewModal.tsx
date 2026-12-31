import { Fragment, useEffect, useState } from 'react'
import { TemplateSamplePreview } from '@/components/templates/TemplateSamplePreview'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import {
  ApiError,
  assignQuotationTemplate,
  downloadQuotationBalanceStatementDocx,
  downloadQuotationBalanceStatementPdf,
  downloadQuotationDocx,
  downloadQuotationPdf,
  fetchQuotationBalanceStatementPreview,
  fetchQuotationDocumentPreview,
  fetchQuotationTemplates,
} from '@/lib/api'
import type {
  DocumentLineItem,
  QuotationDocumentPreviewResponse,
  QuotationDocumentTemplateResponse,
} from '@/types/quotationDocument'

function formatDocMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  const formatted = num.toLocaleString(currencyCode === 'INR' ? 'en-IN' : 'en-US', {
    minimumFractionDigits: currencyCode === 'JPY' ? 0 : 2,
    maximumFractionDigits: currencyCode === 'JPY' ? 0 : 2,
  })
  if (currencyCode === 'INR') return `₹${formatted}`
  if (currencyCode === 'USD') return `$${formatted}`
  if (currencyCode === 'EUR') return `€${formatted}`
  if (currencyCode === 'GBP') return `£${formatted}`
  return `${currencyCode} ${formatted}`
}

function formatQty(qty: string): string {
  const num = Number(qty)
  if (!Number.isFinite(num)) return qty
  return num.toString()
}

export function QuotationDocumentPreviewModal({
  accessToken,
  companyId,
  quotationId,
  quotationNumber,
  initialTemplateId,
  expectedVersion = null,
  canAssignTemplate,
  isFinalized = false,
  mode = 'standard',
  hasUnsavedChanges = false,
  onClose,
  onTemplateAssigned,
}: {
  accessToken: string
  companyId: string
  quotationId: string
  quotationNumber: string
  initialTemplateId?: string | null
  expectedVersion?: number | null
  canAssignTemplate: boolean
  isFinalized?: boolean
  mode?: 'standard' | 'balance_statement'
  hasUnsavedChanges?: boolean
  onClose: () => void
  onTemplateAssigned?: (templateId: string, nextVersion?: number) => void
}) {
  const [templates, setTemplates] = useState<QuotationDocumentTemplateResponse[]>([])
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>(
    initialTemplateId ?? '',
  )
  const [preview, setPreview] = useState<QuotationDocumentPreviewResponse | null>(null)
  const [loadedKey, setLoadedKey] = useState('')
  const [assignedVersion, setAssignedVersion] = useState<number | null>(null)
  const [downloading, setDownloading] = useState<'pdf' | 'docx' | null>(null)
  const [assigning, setAssigning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const isBalanceStatement = mode === 'balance_statement'
  const effectiveCanSelectTemplate = !isFinalized && !isBalanceStatement
  const previewRequestKey = isBalanceStatement
    ? `${companyId}:${quotationId}:balance-statement`
    : `${companyId}:${quotationId}:${effectiveCanSelectTemplate ? selectedTemplateId || 'default' : 'finalized'}`
  const loading = loadedKey !== previewRequestKey

  useEffect(() => {
    if (!effectiveCanSelectTemplate) return
    const controller = new AbortController()
    fetchQuotationTemplates(accessToken, companyId, false, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return
        setTemplates(res.items)
        if (!selectedTemplateId) {
          const def = res.items.find((t) => t.is_default) ?? res.items[0]
          if (def) setSelectedTemplateId(def.id)
        }
      })
      .catch(() => {
        // Preview endpoint resolves template independently if list query is transiently delayed
      })
    return () => controller.abort()
  }, [accessToken, companyId, selectedTemplateId, effectiveCanSelectTemplate])

  useEffect(() => {
    const controller = new AbortController()
    const loader = isBalanceStatement
      ? fetchQuotationBalanceStatementPreview(
          accessToken,
          companyId,
          quotationId,
          controller.signal,
        )
      : fetchQuotationDocumentPreview(
          accessToken,
          companyId,
          quotationId,
          effectiveCanSelectTemplate ? selectedTemplateId || null : null,
          controller.signal,
        )
    loader
      .then((res) => {
        if (controller.signal.aborted) return
        setPreview(res)
        setError(null)
        if (!selectedTemplateId) {
          setSelectedTemplateId(res.document.template.id)
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(
          err instanceof ApiError
            ? err.message
            : 'Unable to load customer document preview.',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadedKey(previewRequestKey)
      })
    return () => controller.abort()
  }, [accessToken, companyId, quotationId, selectedTemplateId, previewRequestKey, isBalanceStatement, effectiveCanSelectTemplate])

  const handleDownload = async (format: 'pdf' | 'docx') => {
    if (hasUnsavedChanges) return
    setError(null)
    setNotice(null)
    setDownloading(format)
    try {
      if (isBalanceStatement) {
        if (format === 'pdf') {
          await downloadQuotationBalanceStatementPdf(
            accessToken,
            companyId,
            quotationId,
            quotationNumber,
          )
        } else {
          await downloadQuotationBalanceStatementDocx(
            accessToken,
            companyId,
            quotationId,
            quotationNumber,
          )
        }
      } else {
        const tplArg = effectiveCanSelectTemplate ? selectedTemplateId || null : null
        if (format === 'pdf') {
          await downloadQuotationPdf(
            accessToken,
            companyId,
            quotationId,
            quotationNumber,
            tplArg,
          )
        } else {
          await downloadQuotationDocx(
            accessToken,
            companyId,
            quotationId,
            quotationNumber,
            tplArg,
          )
        }
      }
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : `Failed to download ${format.toUpperCase()} document.`,
      )
    } finally {
      setDownloading(null)
    }
  }

  const handleAssignTemplate = async () => {
    if (!selectedTemplateId || hasUnsavedChanges) return
    const latestVersion = Math.max(
      assignedVersion ?? 0,
      expectedVersion ?? 0,
      doc?.version ?? 0,
    )
    const versionToSend = latestVersion >= 1 ? latestVersion : null
    if (versionToSend === null) {
      setError('Quotation version could not be resolved; reload before saving template selection.')
      return
    }
    setAssigning(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await assignQuotationTemplate(
        accessToken,
        companyId,
        quotationId,
        selectedTemplateId,
        versionToSend,
      )
      setAssignedVersion(updated.version)
      setPreview((prev) =>
        prev
          ? {
              ...prev,
              document: {
                ...prev.document,
                version: updated.version,
              },
            }
          : prev,
      )
      setNotice(`Saved template selection to this quotation (v${updated.version}).`)
      onTemplateAssigned?.(selectedTemplateId, updated.version)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to save template selection to this quotation.',
      )
    } finally {
      setAssigning(false)
    }
  }

  const doc = preview?.document
  const tpl = doc?.template
  const isPretaxLineMode = Boolean(
    tpl && doc && !tpl.show_gst_column && doc.gst_pricing_mode === 'exclusive',
  )
  const hasAnyTax = Boolean(
    doc &&
      (Number(doc.tax_amount) > 0 ||
        doc.items.some((it) => Number(it.gst_rate) > 0)),
  )
  const amountColLabel = !hasAnyTax
    ? 'Amount'
    : isPretaxLineMode
      ? 'Amount (Excl. Tax)'
      : 'Amount (Incl. Tax)'
  const sectionSubSuffix = !hasAnyTax
    ? ''
    : isPretaxLineMode
      ? ' (Excl. Tax)'
      : ' (Incl. Tax)'
  const sectionsById = new Map((doc?.sections ?? []).map((s) => [s.id, s]))

  const orderedGroups: Array<{
    title: string | null
    description: string | null
    items: DocumentLineItem[]
  }> = []
  if (doc) {
    const unsec = doc.items.filter(
      (it) => !it.section_id || !sectionsById.has(it.section_id),
    )
    if (unsec.length > 0) {
      orderedGroups.push({ title: null, description: null, items: unsec })
    }
    for (const sec of doc.sections) {
      const secItems = doc.items.filter((it) => it.section_id === sec.id)
      if (secItems.length > 0) {
        orderedGroups.push({
          title: sec.title,
          description: sec.description,
          items: secItems,
        })
      }
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="quote-doc-preview-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-3 sm:p-6 overflow-y-auto"
    >
      <Card className="w-full max-w-5xl max-h-[92vh] flex flex-col bg-white overflow-hidden">
        {/* Modal Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4 bg-slate-50">
          <div>
            <h2
              id="quote-doc-preview-title"
              className="text-lg font-semibold text-slate-900"
            >
              {isBalanceStatement
                ? `Current Balance & Payment Statement — ${quotationNumber}`
                : isFinalized
                  ? `Finalized Document Snapshot — ${quotationNumber}`
                  : `Document Preview — ${quotationNumber}`}
            </h2>
            <p className="text-xs text-slate-600">
              {isBalanceStatement
                ? 'Customer-safe balance and payment statement generated separately from the immutable quotation snapshot. Internal payment notes are excluded.'
                : isFinalized
                  ? 'Immutable finalized snapshot captured at issuance. Downloads stream the exact verified PDF and Word files.'
                  : 'Customer-facing quotation preview using authoritative persisted totals. Internal notes and purchase costs are excluded.'}
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="shrink-0"
            onClick={onClose}
          >
            Close
          </Button>
        </div>

        {/* Visual Template Thumbnail Selector Strip */}
        {effectiveCanSelectTemplate && templates.length > 0 && (
          <div className="border-b border-[#DFE6EF] bg-[#F5F7FB] px-5 py-2.5 overflow-x-auto">
            <div className="flex items-stretch gap-2.5 min-w-max">
              {templates.map((t) => {
                const isSelected = selectedTemplateId === t.id
                return (
                  <button
                    key={t.id}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => {
                      setNotice(null)
                      setSelectedTemplateId(t.id)
                    }}
                    className={`flex items-center gap-2.5 rounded-xl border bg-white p-1.5 pr-3 text-left transition-all cursor-pointer ${
                      isSelected
                        ? 'border-[#225BDC] ring-1 ring-[#225BDC] bg-[#EAF1FF]/40'
                        : 'border-[#DFE6EF] hover:border-[#94A3B8]'
                    }`}
                  >
                    <span className="block w-9 shrink-0 overflow-hidden rounded border border-[#DFE6EF] bg-white shadow-2xs">
                      <TemplateSamplePreview template={t} companyName={doc?.company.name ?? 'Your Company'} />
                    </span>
                    <span className="text-[11px] leading-tight">
                      <span className="block font-semibold text-[#192943]">{t.name}</span>
                      <span className="text-[#566982]">
                        {t.paper_size}
                        {t.is_default ? ' · Default' : ''}
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        {/* Action & Template Selection Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3 bg-white">
          <div className="flex flex-wrap items-center gap-2">
            {effectiveCanSelectTemplate ? (
              <>
                <label
                  htmlFor="preview-template-select"
                  className="text-xs font-medium text-slate-700"
                >
                  Template:
                </label>
                <select
                  id="preview-template-select"
                  value={selectedTemplateId}
                  onChange={(e) => {
                    setNotice(null)
                    setSelectedTemplateId(e.target.value)
                  }}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900"
                >
                  {templates.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.paper_size}){t.is_default ? ' — Default' : ''}
                    </option>
                  ))}
                </select>
                {canAssignTemplate && selectedTemplateId && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    loading={assigning}
                    disabled={hasUnsavedChanges}
                    onClick={() => void handleAssignTemplate()}
                  >
                    Use for Quote
                  </Button>
                )}
              </>
            ) : (
              <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                {isBalanceStatement
                  ? 'Current Balance & Payment Statement'
                  : 'Locked Issued Snapshot'}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              loading={downloading === 'docx'}
              disabled={loading || !preview || hasUnsavedChanges || downloading !== null}
              onClick={() => void handleDownload('docx')}
            >
              Download Word (.docx)
            </Button>
            <Button
              type="button"
              size="sm"
              loading={downloading === 'pdf'}
              disabled={loading || !preview || hasUnsavedChanges || downloading !== null}
              onClick={() => void handleDownload('pdf')}
            >
              Download PDF
            </Button>
          </div>
        </div>

        {/* Alerts */}
        <div className="px-5 pt-3 space-y-2">
          {hasUnsavedChanges && (
            <Alert variant="warning" title="Unsaved quotation changes">
              Save your quotation draft before downloading PDF or Word files so your export reflects the latest edited items and totals.
            </Alert>
          )}
          {notice && <Alert variant="success">{notice}</Alert>}
          {error && <Alert variant="error">{error}</Alert>}
        </div>

        {/* Rendered Document Paper Sheet */}
        <div className="flex-1 overflow-y-auto p-5 bg-slate-100">
          {loading ? (
            <div className="py-16 text-center text-sm text-slate-600" role="status">
              Preparing customer document preview...
            </div>
          ) : doc && tpl ? (
            <div
              className="relative mx-auto max-w-4xl rounded-md border border-slate-300 bg-white p-6 sm:p-8 shadow-sm space-y-5 text-slate-900"
              data-testid="quotation-document-preview-sheet"
            >
              {doc.is_draft && tpl.show_draft_watermark && (
                <div
                  aria-hidden="true"
                  className="pointer-events-none select-none absolute inset-0 flex items-center justify-center overflow-hidden"
                >
                  <span className="rotate-[-32deg] text-6xl font-bold tracking-widest text-slate-300/35">
                    DRAFT QUOTATION
                  </span>
                </div>
              )}

              {preview?.letterhead_data_uri && (
                <div className="flex justify-center">
                  <img
                    src={preview.letterhead_data_uri}
                    alt="Company letterhead"
                    className="max-h-24 w-auto object-contain"
                  />
                </div>
              )}

              {/* Branding Header */}
              <div
                className="flex flex-wrap items-start justify-between gap-4 pb-4"
                style={{
                  borderBottom: `3px solid ${tpl.accent_color}`,
                  backgroundColor:
                    tpl.layout_key === 'modern_professional' &&
                    !preview?.letterhead_data_uri
                      ? tpl.primary_color
                      : undefined,
                  color:
                    tpl.layout_key === 'modern_professional' &&
                    !preview?.letterhead_data_uri
                      ? '#FFFFFF'
                      : undefined,
                  padding:
                    tpl.layout_key === 'modern_professional' &&
                    !preview?.letterhead_data_uri
                      ? '16px'
                      : undefined,
                  borderRadius:
                    tpl.layout_key === 'modern_professional' &&
                    !preview?.letterhead_data_uri
                      ? '6px'
                      : undefined,
                }}
              >
                <div className="flex items-start gap-3">
                  {tpl.use_company_logo && preview?.logo_data_uri && (
                    <img
                      src={preview.logo_data_uri}
                      alt={`${doc.company.name} logo`}
                      className="h-14 w-auto max-w-[96px] rounded bg-white p-1 object-contain"
                    />
                  )}
                  <div className="space-y-0.5">
                    <h3 className="text-lg font-bold">{doc.company.name}</h3>
                    {tpl.show_company_address && doc.company.address && (
                      <p className="text-xs whitespace-pre-line opacity-90">
                        {doc.company.address}
                      </p>
                    )}
                    {tpl.show_company_contact && (
                      <p className="text-xs opacity-90">
                        {[doc.company.phone, doc.company.email, doc.company.website]
                          .filter(Boolean)
                          .join(' | ')}
                      </p>
                    )}
                    {tpl.show_company_gstin && doc.company.tax_id && (
                      <p className="text-xs font-medium opacity-95">
                        GSTIN: {doc.company.tax_id}
                      </p>
                    )}
                    {tpl.header_text && (
                      <p className="text-xs italic opacity-85">{tpl.header_text}</p>
                    )}
                  </div>
                </div>

                <div className="text-right space-y-0.5">
                  <div
                    className="text-base font-bold tracking-wide"
                    style={{
                      color:
                        tpl.layout_key === 'modern_professional' &&
                        !preview?.letterhead_data_uri
                          ? '#FFFFFF'
                          : tpl.accent_color,
                    }}
                  >
                    {tpl.document_title}
                  </div>
                  <div className="text-sm font-semibold">
                    {doc.quotation_number} (Rev {doc.revision_number})
                    {doc.is_draft ? ' [DRAFT]' : !doc.is_active ? ' [ARCHIVED]' : ''}
                  </div>
                  <div className="text-[11px] opacity-80">
                    Template: {tpl.name} v{tpl.template_version} ({tpl.paper_size})
                  </div>
                </div>
              </div>
              {Number(doc.quote_discount_amount) > 0 && (
                <p className="rounded border border-amber-200 bg-amber-50/70 px-3 py-2 text-[11px] leading-relaxed text-slate-700">
                  <strong>Note on Quotation Discount:</strong> The quotation-level discount of{' '}
                  {doc.discount_type === 'percentage' && Number(doc.discount_value) > 0
                    ? `${Number(doc.discount_value)}% (${formatDocMoney(doc.quote_discount_amount, doc.currency_code)})`
                    : formatDocMoney(doc.quote_discount_amount, doc.currency_code)}{' '}
                  is allocated proportionally across line items on their{' '}
                  {doc.gst_pricing_mode === 'inclusive'
                    ? 'GST-exclusive net value (after any item-level discounts) before GST is recomputed'
                    : 'net pre-tax value (after any item-level discounts) before GST is calculated'}
                  . It is applied once and is already reflected in Taxable Value and Grand Total.
                </p>
              )}

              {/* Customer & Quote Details */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 text-xs">
                <div className="rounded border border-slate-200 p-3 space-y-1 bg-slate-50/70">
                  <div
                    className="text-[11px] font-bold uppercase tracking-wide"
                    style={{ color: tpl.primary_color }}
                  >
                    {tpl.layout_key === 'classic_contractor'
                      ? 'To / M/s.'
                      : 'Customer & Site'}
                  </div>
                  <div className="font-semibold text-slate-900">
                    {tpl.layout_key === 'classic_contractor' &&
                    doc.customer.business_name &&
                    !/^m\/s/i.test(doc.customer.business_name.trim())
                      ? `M/s. ${doc.customer.business_name.trim()}`
                      : doc.customer.business_name || doc.customer.name}
                  </div>
                  {doc.customer.business_name && doc.customer.name && (
                    <div>Attn: {doc.customer.name}</div>
                  )}
                  {(doc.customer.billing_address ||
                    doc.customer.city ||
                    doc.customer.state) && (
                    <div>
                      {[
                        doc.customer.billing_address,
                        doc.customer.city,
                        doc.customer.state,
                        doc.customer.postal_code,
                      ]
                        .filter(Boolean)
                        .join(', ')}
                    </div>
                  )}
                  {doc.customer.site_address && (
                    <div>
                      <span className="font-medium">Site:</span>{' '}
                      {doc.customer.site_address}
                    </div>
                  )}
                  {doc.customer.tax_id && (
                    <div>
                      <span className="font-medium">GSTIN:</span>{' '}
                      {doc.customer.tax_id}
                    </div>
                  )}
                </div>

                <div className="rounded border border-slate-200 p-3 space-y-1 bg-slate-50/70">
                  <div
                    className="text-[11px] font-bold uppercase tracking-wide"
                    style={{ color: tpl.primary_color }}
                  >
                    Quotation Details
                  </div>
                  <div>Quote Date: {doc.quotation_date}</div>
                  <div>
                    Valid Until: {doc.validity_date || 'Not specified'}
                  </div>
                  <div>
                    Currency: {doc.currency_code} (
                    {doc.gst_pricing_mode === 'inclusive'
                      ? 'Tax Incl.'
                      : 'Tax Excl.'}
                    )
                  </div>
                  {doc.project_name && <div>Project: {doc.project_name}</div>}
                  {doc.reference_number && (
                    <div>Reference #: {doc.reference_number}</div>
                  )}
                </div>
              </div>

              <div
                className="rounded bg-slate-50 px-3 py-2 text-xs font-medium"
                style={{ borderLeft: `3px solid ${tpl.accent_color}` }}
              >
                <span className="font-bold">Subject:</span> {doc.title}
              </div>

              {/* Items Table */}
              <div className="overflow-x-auto">
                <table className="min-w-full border border-slate-200 text-xs">
                  <thead>
                    <tr
                      className="text-left text-white"
                      style={{ backgroundColor: tpl.primary_color }}
                    >
                      <th className="px-2 py-2 text-center">
                        {tpl.layout_key === 'classic_contractor' ? 'No.' : 'Sr.'}
                      </th>
                      {tpl.show_item_code && <th className="px-2 py-2">Code</th>}
                      <th className="px-2 py-2">
                        {tpl.layout_key === 'classic_contractor'
                          ? 'Particulars'
                          : 'Description'}
                      </th>
                      {tpl.show_hsn_sac && (
                        <th className="px-2 py-2 text-center">HSN/SAC</th>
                      )}
                      <th className="px-2 py-2 text-right">
                        {tpl.layout_key === 'classic_contractor'
                          ? 'Qty.'
                          : 'Qty & Unit'}
                      </th>
                      <th className="px-2 py-2 text-right">Rate</th>
                      {tpl.show_discount_column && (
                        <th className="px-2 py-2 text-right">Disc.</th>
                      )}
                      {tpl.show_gst_column && (
                        <th className="px-2 py-2 text-right">GST</th>
                      )}
                      <th className="px-2 py-2 text-right">{amountColLabel}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {orderedGroups.map((grp, gIdx) => (
                      <Fragment key={`grp-${gIdx}`}>
                        {grp.title && (
                          <tr className="bg-slate-100 font-semibold">
                            <td
                              colSpan={
                                5 +
                                (tpl.show_item_code ? 1 : 0) +
                                (tpl.show_hsn_sac ? 1 : 0) +
                                (tpl.show_discount_column ? 1 : 0) +
                                (tpl.show_gst_column ? 1 : 0)
                              }
                              className="px-2 py-1.5"
                              style={{ borderLeft: `3px solid ${tpl.accent_color}` }}
                            >
                              {grp.title}
                            </td>
                          </tr>
                        )}
                        {grp.items.map((item) => {
                          const disclosures: string[] = []
                          if (
                            !tpl.show_discount_column &&
                            Number(item.line_item_discount) > 0
                          ) {
                            const discAmt = formatDocMoney(
                              item.line_item_discount,
                              doc.currency_code,
                            )
                            disclosures.push(
                              item.discount_type === 'percentage' &&
                                Number(item.discount_value) > 0
                                ? `Discount: ${Number(item.discount_value)}% (-${discAmt})`
                                : `Discount: -${discAmt}`,
                            )
                          }
                          if (
                            !tpl.show_gst_column &&
                            (hasAnyTax ||
                              Number(item.gst_rate) > 0 ||
                              item.tax_treatment !== 'taxable')
                          ) {
                            if (
                              item.tax_treatment === 'exempt' ||
                              item.tax_treatment === 'non_taxable'
                            ) {
                              disclosures.push('Tax: Non-taxable')
                            } else if (
                              item.tax_treatment === 'zero_rated' ||
                              Number(item.gst_rate) === 0
                            ) {
                              disclosures.push('GST: 0%')
                            } else if (doc.gst_pricing_mode === 'inclusive') {
                              disclosures.push(
                                `GST: ${Number(item.gst_rate)}% incl.`,
                              )
                            } else {
                              disclosures.push(
                                `GST: ${Number(item.gst_rate)}% extra`,
                              )
                            }
                          }
                          const displayedAmt = isPretaxLineMode
                            ? item.line_net_amount
                            : item.line_total
                          return (
                            <tr key={item.id}>
                              <td className="px-2 py-2 text-center">
                                {item.serial_number}
                              </td>
                              {tpl.show_item_code && (
                                <td className="px-2 py-2 font-mono text-[11px]">
                                  {item.item_code || '—'}
                                </td>
                              )}
                              <td className="px-2 py-2">
                                <div className="font-medium text-slate-900">
                                  {item.name}
                                </div>
                                {tpl.show_item_description && item.description && (
                                  <div className="text-[11px] text-slate-600 whitespace-pre-line">
                                    {item.description}
                                  </div>
                                )}
                                {disclosures.length > 0 && (
                                  <div className="text-[10.5px] text-slate-500 mt-0.5">
                                    {disclosures.join(' · ')}
                                  </div>
                                )}
                              </td>
                              {tpl.show_hsn_sac && (
                                <td className="px-2 py-2 text-center font-mono text-[11px]">
                                  {item.hsn_sac_code || '—'}
                                </td>
                              )}
                              <td className="px-2 py-2 text-right whitespace-nowrap">
                                {formatQty(item.quantity)}{' '}
                                {item.unit_symbol || item.unit_name}
                              </td>
                              <td className="px-2 py-2 text-right whitespace-nowrap">
                                {formatDocMoney(item.unit_price, doc.currency_code)}
                              </td>
                              {tpl.show_discount_column && (
                                <td className="px-2 py-2 text-right whitespace-nowrap">
                                  {Number(item.line_item_discount) > 0
                                    ? `-${formatDocMoney(item.line_item_discount, doc.currency_code)}`
                                    : '—'}
                                </td>
                              )}
                              {tpl.show_gst_column && (
                                <td className="px-2 py-2 text-right whitespace-nowrap">
                                  {item.tax_treatment === 'non_taxable' ||
                                  item.tax_treatment === 'exempt'
                                    ? 'Non-tax'
                                    : `${Number(item.gst_rate)}%`}
                                </td>
                              )}
                              <td className="px-2 py-2 text-right font-semibold whitespace-nowrap">
                                {formatDocMoney(displayedAmt, doc.currency_code)}
                              </td>
                            </tr>
                          )
                        })}
                        {grp.title &&
                          orderedGroups.filter((g) => Boolean(g.title)).length >=
                            2 && (
                            <tr className="bg-slate-50 font-semibold text-slate-800">
                              <td
                                colSpan={
                                  4 +
                                  (tpl.show_item_code ? 1 : 0) +
                                  (tpl.show_hsn_sac ? 1 : 0) +
                                  (tpl.show_discount_column ? 1 : 0) +
                                  (tpl.show_gst_column ? 1 : 0)
                                }
                                className="px-2 py-1.5 text-right text-[11px]"
                              >
                                Section Subtotal{sectionSubSuffix} — {grp.title}
                              </td>
                              <td className="px-2 py-1.5 text-right whitespace-nowrap text-[11px]">
                                {formatDocMoney(
                                  grp.items
                                    .reduce(
                                      (acc, it) =>
                                        acc +
                                        Number(
                                          (isPretaxLineMode
                                            ? it.line_net_amount
                                            : it.line_total) || 0,
                                        ),
                                      0,
                                    )
                                    .toFixed(2),
                                  doc.currency_code,
                                )}
                              </td>
                            </tr>
                          )}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Financial Summary & Amount in Words */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 items-start">
                <div>
                  {tpl.show_amount_in_words && (
                    <div
                      className="rounded bg-slate-50 p-3 text-xs"
                      style={{ borderLeft: `3px solid ${tpl.accent_color}` }}
                    >
                      <div className="font-semibold text-slate-700">
                        Amount in Words ({doc.currency_code}):
                      </div>
                      <div className="mt-1 font-medium text-slate-900">
                        {doc.amount_in_words}
                      </div>
                    </div>
                  )}
                </div>

                <div className="rounded border border-slate-200 overflow-hidden text-xs">
                  <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                    <span className="text-slate-600">Gross Subtotal</span>
                    <span>
                      {formatDocMoney(doc.gross_subtotal, doc.currency_code)}
                    </span>
                  </div>
                  {Number(doc.item_discount_total) > 0 && (
                    <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                      <span className="text-slate-600">Item Discounts</span>
                      <span>
                        -{formatDocMoney(doc.item_discount_total, doc.currency_code)}
                      </span>
                    </div>
                  )}
                  {Number(doc.quote_discount_amount) > 0 && (
                    <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                      <span className="text-slate-600">Quotation Discount</span>
                      <span>
                        -{formatDocMoney(doc.quote_discount_amount, doc.currency_code)}
                      </span>
                    </div>
                  )}
                  <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                    <span className="text-slate-600">Taxable Value</span>
                    <span>
                      {formatDocMoney(doc.taxable_amount, doc.currency_code)}
                    </span>
                  </div>
                  {tpl.show_gst_breakup &&
                  doc.resolved_tax_supply === 'cgst_sgst' ? (
                    <>
                      <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                        <span className="text-slate-600">CGST</span>
                        <span>
                          {formatDocMoney(doc.cgst_amount, doc.currency_code)}
                        </span>
                      </div>
                      <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                        <span className="text-slate-600">SGST</span>
                        <span>
                          {formatDocMoney(doc.sgst_amount, doc.currency_code)}
                        </span>
                      </div>
                    </>
                  ) : tpl.show_gst_breakup &&
                    doc.resolved_tax_supply === 'igst' ? (
                    <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                      <span className="text-slate-600">IGST</span>
                      <span>
                        {formatDocMoney(doc.igst_amount, doc.currency_code)}
                      </span>
                    </div>
                  ) : (
                    <div className="flex justify-between px-3 py-1.5 border-b border-slate-100">
                      <span className="text-slate-600">Total GST</span>
                      <span>
                        {formatDocMoney(doc.tax_amount, doc.currency_code)}
                      </span>
                    </div>
                  )}
                  <div
                    className="flex justify-between px-3 py-2 font-bold text-sm text-white"
                    style={{ backgroundColor: tpl.primary_color }}
                  >
                    <span>Grand Total</span>
                    <span>
                      {formatDocMoney(doc.grand_total, doc.currency_code)}
                    </span>
                  </div>
                  {(tpl.show_advance_balance ?? true) &&
                    Number(doc.requested_advance_amount ?? 0) > 0 && (
                      <div className="flex justify-between px-3 py-1.5 border-t border-slate-200 bg-slate-50">
                        <span className="text-slate-700">
                          Requested Advance
                          {doc.requested_advance_type === 'percentage'
                            ? ` (${Number(doc.requested_advance_value ?? 0)}%)`
                            : ''}
                        </span>
                        <span className="font-medium">
                          {formatDocMoney(
                            doc.requested_advance_amount ?? '0.00',
                            doc.currency_code,
                          )}
                        </span>
                      </div>
                    )}
                  {isBalanceStatement && (
                    <>
                      <div className="flex justify-between px-3 py-1.5 border-t border-slate-200">
                        <span className="text-slate-600">Net Received</span>
                        <span className="font-medium text-emerald-700">
                          {formatDocMoney(
                            doc.total_received ?? '0.00',
                            doc.currency_code,
                          )}
                        </span>
                      </div>
                      <div className="flex justify-between px-3 py-1.5 border-t border-slate-200 bg-amber-50 font-semibold">
                        <span className="text-slate-900">Outstanding Balance</span>
                        <span className="text-slate-900">
                          {formatDocMoney(
                            doc.outstanding_balance ?? doc.grand_total,
                            doc.currency_code,
                          )}
                        </span>
                      </div>
                    </>
                  )}
                </div>
              </div>

              {isBalanceStatement && (
                <div className="rounded border border-slate-200 overflow-hidden text-xs">
                  <div className="bg-slate-100 px-3 py-2 font-semibold text-slate-900">
                    Recorded Payment &amp; Reversal Ledger
                  </div>
                  {(doc.payments ?? []).length === 0 ? (
                    <div className="px-3 py-3 text-slate-500">
                      No payments recorded against this quotation yet.
                    </div>
                  ) : (
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                          <th className="px-3 py-1.5">Date</th>
                          <th className="px-3 py-1.5">Type</th>
                          <th className="px-3 py-1.5">Category</th>
                          <th className="px-3 py-1.5">Method</th>
                          <th className="px-3 py-1.5 text-right">Amount</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(doc.payments ?? []).map((pay, idx) => (
                          <tr
                            key={`${pay.payment_date}-${idx}`}
                            className="border-b border-slate-100 last:border-b-0"
                          >
                            <td className="px-3 py-1.5">{pay.payment_date}</td>
                            <td className="px-3 py-1.5 uppercase font-medium">
                              {pay.entry_type}
                            </td>
                            <td className="px-3 py-1.5 capitalize">
                              {pay.payment_category}
                            </td>
                            <td className="px-3 py-1.5 capitalize">
                              {pay.payment_method.replace('_', ' ')}
                            </td>
                            <td className="px-3 py-1.5 text-right font-medium">
                              {pay.entry_type === 'reversal' ? '-' : ''}
                              {formatDocMoney(pay.amount, doc.currency_code)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              )}

              {/* Bottom Terms & Signatory */}
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 pt-2 border-t border-slate-200 text-xs">
                <div className="sm:col-span-2 space-y-2.5 text-slate-700">
                  {tpl.show_payment_terms && doc.payment_terms && (
                    <div>
                      <div className="font-semibold text-slate-900">
                        Payment Terms
                      </div>
                      <p className="whitespace-pre-line">{doc.payment_terms}</p>
                    </div>
                  )}
                  {tpl.show_customer_notes && doc.customer_notes && (
                    <div>
                      <div className="font-semibold text-slate-900">Notes</div>
                      <p className="whitespace-pre-line">{doc.customer_notes}</p>
                    </div>
                  )}
                  {tpl.show_terms_and_conditions && doc.terms_and_conditions && (
                    <div>
                      <div className="font-semibold text-slate-900">
                        Terms &amp; Conditions
                      </div>
                      <p className="whitespace-pre-line">
                        {doc.terms_and_conditions}
                      </p>
                    </div>
                  )}
                </div>

                {(tpl.show_signature_block || tpl.show_customer_signature) && (
                  <div className="space-y-3">
                    {tpl.show_customer_signature && (
                      <div className="rounded border border-slate-200 bg-slate-50 p-3 flex flex-col justify-between">
                        <div className="font-semibold text-slate-900">
                          For {doc.customer.business_name || doc.customer.name}
                        </div>
                        <div className="h-9" />
                        <div className="text-slate-600">
                          {tpl.customer_signatory_label}
                        </div>
                      </div>
                    )}
                    {tpl.show_signature_block && (
                      <div className="rounded border border-slate-200 bg-slate-50 p-3 flex flex-col justify-between">
                        <div className="font-semibold text-slate-900">
                          For {doc.company.name}
                        </div>
                        {preview?.signature_data_uri ? (
                          <img
                            src={preview.signature_data_uri}
                            alt="Authorized signature"
                            className="my-2 h-12 w-auto object-contain"
                          />
                        ) : (
                          <div className="h-10" />
                        )}
                        <div>
                          {tpl.signatory_name && (
                            <div className="font-semibold text-slate-900">
                              {tpl.signatory_name}
                            </div>
                          )}
                          <div className="text-slate-600">{tpl.signatory_label}</div>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="border-t border-slate-200 pt-2 flex flex-wrap justify-between gap-2 text-[11px] text-slate-500">
                <span>
                  {tpl.footer_text
                    ? `${tpl.footer_text} — ${doc.non_invoice_notice}`
                    : doc.non_invoice_notice}
                </span>
                {tpl.show_page_numbers && (
                  <span>{doc.quotation_number} | Preview</span>
                )}
              </div>
            </div>
          ) : null}
        </div>
      </Card>
    </div>
  )
}
