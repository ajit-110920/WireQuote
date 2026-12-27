import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { QuotationDocumentPreviewModal } from '@/components/quotations/QuotationDocumentPreviewModal'
import { TemplateSamplePreview } from '@/components/templates/TemplateSamplePreview'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  createQuotationTemplate,
  fetchQuotations,
  fetchQuotationTemplates,
  setDefaultQuotationTemplate,
  updateQuotationTemplate,
} from '@/lib/api'
import {
  createSignedAssetUrl,
  removeCompanyBrandingAssetObject,
  uploadCompanyBrandingAsset,
  validateLogoFile,
} from '@/lib/storage'
import { getSupabaseClient } from '@/lib/supabase'
import type { QuotationSummaryResponse } from '@/types/quotation'
import type {
  DocumentLayoutKey,
  DocumentPaperSize,
  QuotationDocumentTemplateCreatePayload,
  QuotationDocumentTemplateResponse,
} from '@/types/quotationDocument'

const LAYOUT_OPTIONS: Array<{ value: DocumentLayoutKey; label: string }> = [
  { value: 'classic_contractor', label: 'Classic Contractor' },
  { value: 'detailed_boq', label: 'Detailed BOQ' },
  { value: 'modern_professional', label: 'Modern Professional' },
]

const VISIBILITY_TOGGLES: Array<{
  key:
    | 'show_company_address'
    | 'show_company_contact'
    | 'show_company_gstin'
    | 'show_item_code'
    | 'show_item_description'
    | 'show_hsn_sac'
    | 'show_discount_column'
    | 'show_gst_column'
    | 'show_gst_breakup'
    | 'show_advance_balance'
    | 'show_amount_in_words'
    | 'show_payment_terms'
    | 'show_terms_and_conditions'
    | 'show_customer_notes'
    | 'show_signature_block'
    | 'show_customer_signature'
    | 'show_page_numbers'
    | 'show_draft_watermark'
  label: string
}> = [
  { key: 'show_company_address', label: 'Company address' },
  { key: 'show_company_contact', label: 'Company phone, email & website' },
  { key: 'show_company_gstin', label: 'Company GSTIN / Tax ID' },
  { key: 'show_item_code', label: 'Item / SKU code column' },
  { key: 'show_item_description', label: 'Item technical descriptions' },
  { key: 'show_hsn_sac', label: 'HSN / SAC code column' },
  { key: 'show_discount_column', label: 'Discount column' },
  { key: 'show_gst_column', label: 'GST % column' },
  { key: 'show_gst_breakup', label: 'CGST / SGST / IGST breakup' },
  { key: 'show_advance_balance', label: 'Advance & balance due summary' },
  { key: 'show_amount_in_words', label: 'Amount in words' },
  { key: 'show_payment_terms', label: 'Payment terms' },
  { key: 'show_terms_and_conditions', label: 'Terms & conditions' },
  { key: 'show_customer_notes', label: 'Customer-facing notes' },
  { key: 'show_signature_block', label: 'Authorized proprietor signature' },
  { key: 'show_customer_signature', label: 'Customer acceptance signature' },
  { key: 'show_page_numbers', label: 'Page numbers (Page X of Y)' },
  { key: 'show_draft_watermark', label: 'Draft watermark on drafts' },
]

function isBuiltInName(name: string): boolean {
  const n = name.trim().toLowerCase()
  return (
    n === 'classic contractor' ||
    n === 'detailed boq' ||
    n === 'modern professional'
  )
}

function buildFormState(tpl: QuotationDocumentTemplateResponse) {
  return {
    name: tpl.name,
    layout_key: tpl.layout_key,
    description: tpl.description ?? '',
    document_title: tpl.document_title,
    paper_size: tpl.paper_size,
    primary_color: tpl.primary_color,
    accent_color: tpl.accent_color,
    margin_top_mm: String(tpl.margin_top_mm),
    margin_bottom_mm: String(tpl.margin_bottom_mm),
    margin_left_mm: String(tpl.margin_left_mm),
    margin_right_mm: String(tpl.margin_right_mm),
    use_company_logo: tpl.use_company_logo,
    letterhead_path: tpl.letterhead_path,
    signature_path: tpl.signature_path,
    header_text: tpl.header_text ?? '',
    footer_text: tpl.footer_text ?? '',
    signatory_label: tpl.signatory_label,
    signatory_name: tpl.signatory_name ?? '',
    show_customer_signature: tpl.show_customer_signature,
    customer_signatory_label: tpl.customer_signatory_label,
    show_company_address: tpl.show_company_address,
    show_company_gstin: tpl.show_company_gstin,
    show_company_contact: tpl.show_company_contact,
    show_hsn_sac: tpl.show_hsn_sac,
    show_item_code: tpl.show_item_code,
    show_item_description: tpl.show_item_description,
    show_discount_column: tpl.show_discount_column,
    show_gst_column: tpl.show_gst_column,
    show_gst_breakup: tpl.show_gst_breakup,
    show_advance_balance: tpl.show_advance_balance ?? true,
    show_amount_in_words: tpl.show_amount_in_words,
    show_payment_terms: tpl.show_payment_terms,
    show_terms_and_conditions: tpl.show_terms_and_conditions,
    show_customer_notes: tpl.show_customer_notes,
    show_signature_block: tpl.show_signature_block,
    show_page_numbers: tpl.show_page_numbers,
    show_draft_watermark: tpl.show_draft_watermark,
    default_payment_terms: tpl.default_payment_terms ?? '',
    default_terms_and_conditions: tpl.default_terms_and_conditions ?? '',
    default_customer_notes: tpl.default_customer_notes ?? '',
  }
}

type TemplateFormState = ReturnType<typeof buildFormState>

function DocumentTemplatesWorkspace({
  accessToken,
  companyId,
  companyName,
  companyLogoUrl,
  activeRole,
}: {
  accessToken: string
  companyId: string
  companyName: string
  companyLogoUrl: string | null
  activeRole: string
}) {
  const canManageTemplates = activeRole === 'owner' || activeRole === 'admin'
  const canAssignQuoteTemplate =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  const [templates, setTemplates] = useState<QuotationDocumentTemplateResponse[]>([])
  const [quotations, setQuotations] = useState<QuotationSummaryResponse[]>([])
  const [previewQuoteId, setPreviewQuoteId] = useState<string>('')
  const [realPreviewOpen, setRealPreviewOpen] = useState(false)

  const [loadedCompanyId, setLoadedCompanyId] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [settingDefault, setSettingDefault] = useState<string | null>(null)
  const [duplicatingId, setDuplicatingId] = useState<string | null>(null)

  // Modal state: 'none' | 'preview' | 'edit' | 'create'
  const [modalMode, setModalMode] = useState<'none' | 'preview' | 'edit' | 'create'>('none')
  const [activeTpl, setActiveTpl] = useState<QuotationDocumentTemplateResponse | null>(null)
  const [formState, setFormState] = useState<TemplateFormState | null>(null)
  const [previewZoom, setPreviewZoom] = useState(false)
  const [previewPage, setPreviewPage] = useState<1 | 2>(1)

  const [letterheadUrl, setLetterheadUrl] = useState<string | null>(null)
  const [signatureUrl, setSignatureUrl] = useState<string | null>(null)
  const [uploadingAsset, setUploadingAsset] = useState<'letterhead' | 'signature' | null>(null)

  const letterheadInputRef = useRef<HTMLInputElement | null>(null)
  const signatureInputRef = useRef<HTMLInputElement | null>(null)

  const loading = loadedCompanyId !== companyId

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      fetchQuotationTemplates(accessToken, companyId, false, controller.signal),
      fetchQuotations(accessToken, companyId, { page: 1, page_size: 20 }, controller.signal).catch(
        () => ({ items: [], total: 0, page: 1, page_size: 20, total_pages: 1 }),
      ),
    ])
      .then(([tplRes, qRes]) => {
        if (controller.signal.aborted) return
        setTemplates(tplRes.items)
        setQuotations(qRes.items)
        if (qRes.items.length > 0) {
          setPreviewQuoteId((prev) => prev || qRes.items[0].id)
        }
        setError(null)
        setModalMode('none')
        setActiveTpl(null)
        setFormState(null)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof ApiError ? err.message : 'Unable to load templates.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadedCompanyId(companyId)
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && modalMode !== 'none') {
        setModalMode('none')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [modalMode])

  const activeLetterheadPath = formState?.letterhead_path ?? null
  const activeSignaturePath = formState?.signature_path ?? null

  useEffect(() => {
    if (modalMode !== 'edit') return
    let active = true
    const supabase = getSupabaseClient()
    if (!supabase) return
    if (activeLetterheadPath) {
      createSignedAssetUrl(supabase, companyId, activeLetterheadPath, 'letterhead', 300)
        .then((url) => active && setLetterheadUrl(url))
        .catch(() => active && setLetterheadUrl(null))
    }
    if (activeSignaturePath) {
      createSignedAssetUrl(supabase, companyId, activeSignaturePath, 'signature', 300)
        .then((url) => active && setSignatureUrl(url))
        .catch(() => active && setSignatureUrl(null))
    }
    return () => {
      active = false
    }
  }, [companyId, activeLetterheadPath, activeSignaturePath, modalMode])

  const openPreview = (tpl: QuotationDocumentTemplateResponse) => {
    setActiveTpl(tpl)
    setFormState(buildFormState(tpl))
    setPreviewZoom(false)
    setPreviewPage(1)
    setModalMode('preview')
    setError(null)
    setNotice(null)
  }

  const openEdit = (tpl: QuotationDocumentTemplateResponse) => {
    setActiveTpl(tpl)
    setFormState(buildFormState(tpl))
    setPreviewZoom(false)
    setPreviewPage(1)
    setModalMode('edit')
    setError(null)
    setNotice(null)
  }

  const openCreateFrom = (base?: QuotationDocumentTemplateResponse) => {
    const src = base ?? templates.find((t) => t.is_default) ?? templates[0]
    let suffix = 1
    while (templates.some((t) => t.name.toLowerCase() === `custom template ${suffix}`)) {
      suffix++
    }
    const baseForm = src
      ? buildFormState(src)
      : {
          name: `Custom Template ${suffix}`,
          layout_key: 'classic_contractor' as DocumentLayoutKey,
          description: '',
          document_title: 'QUOTATION',
          paper_size: 'A4' as DocumentPaperSize,
          primary_color: '#192E46',
          accent_color: '#225BDC',
          margin_top_mm: '14',
          margin_bottom_mm: '14',
          margin_left_mm: '14',
          margin_right_mm: '14',
          use_company_logo: true,
          letterhead_path: null,
          signature_path: null,
          header_text: '',
          footer_text: '',
          signatory_label: 'Authorized Signatory',
          signatory_name: '',
          show_customer_signature: true,
          customer_signatory_label: 'Customer Acceptance',
          show_company_address: true,
          show_company_gstin: true,
          show_company_contact: true,
          show_hsn_sac: true,
          show_item_code: false,
          show_item_description: true,
          show_discount_column: true,
          show_gst_column: true,
          show_gst_breakup: true,
          show_advance_balance: true,
          show_amount_in_words: true,
          show_payment_terms: true,
          show_terms_and_conditions: true,
          show_customer_notes: true,
          show_signature_block: true,
          show_page_numbers: true,
          show_draft_watermark: true,
          default_payment_terms: '',
          default_terms_and_conditions: '',
          default_customer_notes: '',
        }
    setActiveTpl(null)
    setFormState({
      ...baseForm,
      name: `Custom Template ${suffix}`,
      description: src ? `Custom copy based on ${src.name}` : '',
    })
    setPreviewZoom(false)
    setPreviewPage(1)
    setModalMode('create')
    setError(null)
    setNotice(null)
  }

  const buildCreatePayload = (state: TemplateFormState): QuotationDocumentTemplateCreatePayload => ({
    name: state.name.trim(),
    layout_key: state.layout_key,
    description: state.description.trim() || null,
    document_title: state.document_title.trim() || 'QUOTATION',
    paper_size: state.paper_size,
    primary_color: state.primary_color,
    accent_color: state.accent_color,
    margin_top_mm: Number(state.margin_top_mm) || 14,
    margin_bottom_mm: Number(state.margin_bottom_mm) || 14,
    margin_left_mm: Number(state.margin_left_mm) || 14,
    margin_right_mm: Number(state.margin_right_mm) || 14,
    use_company_logo: state.use_company_logo,
    letterhead_path: state.letterhead_path,
    signature_path: state.signature_path,
    header_text: state.header_text.trim() || null,
    footer_text: state.footer_text.trim() || null,
    signatory_label: state.signatory_label.trim() || 'Authorized Signatory',
    signatory_name: state.signatory_name.trim() || null,
    show_customer_signature: state.show_customer_signature,
    customer_signatory_label:
      state.customer_signatory_label.trim() || 'Customer Acceptance',
    show_company_address: state.show_company_address,
    show_company_gstin: state.show_company_gstin,
    show_company_contact: state.show_company_contact,
    show_hsn_sac: state.show_hsn_sac,
    show_item_code: state.show_item_code,
    show_item_description: state.show_item_description,
    show_discount_column: state.show_discount_column,
    show_gst_column: state.show_gst_column,
    show_gst_breakup: state.show_gst_breakup,
    show_advance_balance: state.show_advance_balance,
    show_amount_in_words: state.show_amount_in_words,
    show_payment_terms: state.show_payment_terms,
    show_terms_and_conditions: state.show_terms_and_conditions,
    show_customer_notes: state.show_customer_notes,
    show_signature_block: state.show_signature_block,
    show_page_numbers: state.show_page_numbers,
    show_draft_watermark: state.show_draft_watermark,
    default_payment_terms: state.default_payment_terms.trim() || null,
    default_terms_and_conditions: state.default_terms_and_conditions.trim() || null,
    default_customer_notes: state.default_customer_notes.trim() || null,
  })

  const handleSave = async (e: FormEvent) => {
    e.preventDefault()
    if (!formState || !canManageTemplates) return
    if (!formState.name.trim()) {
      setError('Template name is required.')
      return
    }
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const payload = buildCreatePayload(formState)
      if (modalMode === 'create' || !activeTpl) {
        const created = await createQuotationTemplate(accessToken, companyId, payload)
        setTemplates((prev) => [...prev, created])
        setNotice(`Created custom template "${created.name}".`)
      } else {
        const updated = await updateQuotationTemplate(
          accessToken,
          companyId,
          activeTpl.id,
          payload,
        )
        setTemplates((prev) => prev.map((t) => (t.id === updated.id ? updated : t)))
        setNotice(`Saved changes to "${updated.name}".`)
      }
      setModalMode('none')
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : 'Unable to save template.')
    } finally {
      setSaving(false)
    }
  }

  const handleSetDefault = async (tpl: QuotationDocumentTemplateResponse) => {
    if (!canManageTemplates) return
    setSettingDefault(tpl.id)
    setError(null)
    setNotice(null)
    try {
      const updated = await setDefaultQuotationTemplate(accessToken, companyId, tpl.id)
      setTemplates((prev) =>
        prev.map((t) => ({
          ...t,
          is_default: t.id === updated.id,
        })),
      )
      setNotice(`"${updated.name}" is now the default quotation template.`)
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : 'Unable to set default template.')
    } finally {
      setSettingDefault(null)
    }
  }

  const handleDuplicate = async (tpl: QuotationDocumentTemplateResponse) => {
    if (!canManageTemplates) return
    setDuplicatingId(tpl.id)
    setError(null)
    setNotice(null)
    try {
      let suffix = 1
      let copyName = `${tpl.name} Copy`
      while (templates.some((t) => t.name.toLowerCase() === copyName.toLowerCase())) {
        suffix++
        copyName = `${tpl.name} Copy ${suffix}`
      }
      const created = await createQuotationTemplate(
        accessToken,
        companyId,
        buildCreatePayload({ ...buildFormState(tpl), name: copyName }),
      )
      setTemplates((prev) => [...prev, created])
      setNotice(`Duplicated "${tpl.name}" as "${created.name}".`)
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : 'Unable to duplicate template.')
    } finally {
      setDuplicatingId(null)
    }
  }

  const handleUploadAsset = async (
    kind: 'letterhead' | 'signature',
    event: ChangeEvent<HTMLInputElement>,
  ) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || !formState || !activeTpl) return
    const validationErr = validateLogoFile(file)
    if (validationErr) {
      setError(validationErr)
      return
    }
    const supabase = getSupabaseClient()
    if (!supabase) return
    setUploadingAsset(kind)
    setError(null)
    try {
      const oldPath = kind === 'letterhead' ? formState.letterhead_path : formState.signature_path
      const newPath = await uploadCompanyBrandingAsset(supabase, companyId, kind, file)
      setFormState((prev) =>
        prev
          ? {
              ...prev,
              ...(kind === 'letterhead' ? { letterhead_path: newPath } : { signature_path: newPath }),
            }
          : prev,
      )
      if (oldPath && oldPath !== newPath) {
        void removeCompanyBrandingAssetObject(supabase, companyId, oldPath, kind).catch(() => undefined)
      }
      setNotice(`Uploaded ${kind} image. Click "Save Template Settings" to keep it.`)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : `Unable to upload ${kind}.`)
    } finally {
      setUploadingAsset(null)
    }
  }

  const handleRemoveAsset = (kind: 'letterhead' | 'signature') => {
    if (kind === 'letterhead') setLetterheadUrl(null)
    else setSignatureUrl(null)
    setFormState((prev) =>
      prev
        ? {
            ...prev,
            ...(kind === 'letterhead' ? { letterhead_path: null } : { signature_path: null }),
          }
        : prev,
    )
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium text-[#566982] mb-1">
            Settings <span aria-hidden="true">›</span> <strong className="text-[#192943]">Document templates</strong>
          </p>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-[#192943]">
            Quotation Document Templates
          </h1>
          <p className="text-sm text-[#566982] mt-1">
            Compare layouts using the same fictional sample quotation. Choose a default for new quotes.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {quotations.length > 0 && (
            <div className="flex items-center gap-2">
              <select
                aria-label="Select quotation for live document preview"
                value={previewQuoteId}
                onChange={(e) => setPreviewQuoteId(e.target.value)}
                className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-2 text-xs text-[#192943]"
              >
                {quotations.map((q) => (
                  <option key={q.id} value={q.id}>
                    {q.quotation_number} — {q.title}
                  </option>
                ))}
              </select>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setRealPreviewOpen(true)}
              >
                Preview Real Quote
              </Button>
            </div>
          )}
          {canManageTemplates && (
            <Button type="button" onClick={() => openCreateFrom()}>
              + New Custom Template
            </Button>
          )}
        </div>
      </div>

      {!canManageTemplates && (
        <Alert variant="info">
          Read-only template configuration. Only company owners and administrators can create, customise, or change default templates.
        </Alert>
      )}
      {error && <Alert variant="error">{error}</Alert>}
      {notice && <Alert variant="info">{notice}</Alert>}

      {/* Visual Template Gallery */}
      {loading ? (
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((k) => (
            <Card key={k} className="overflow-hidden animate-pulse">
              <div className="h-72 bg-[#EAF0F6]" />
              <div className="p-4 space-y-2">
                <div className="h-5 w-2/3 rounded bg-slate-200" />
                <div className="h-4 w-1/2 rounded bg-slate-100" />
              </div>
            </Card>
          ))}
        </div>
      ) : templates.length === 0 ? (
        <Card className="p-8 text-center text-sm text-[#566982]">
          No active quotation templates found for this company.
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {templates.map((tpl) => {
            const builtIn = isBuiltInName(tpl.name)
            return (
              <article
                key={tpl.id}
                data-testid={`template-card-${tpl.id}`}
                className={`group flex flex-col overflow-hidden rounded-[14px] bg-white border transition-shadow ${
                  tpl.is_default
                    ? 'border-[#789FF7] shadow-[0_0_0_1px_#BCD1FF]'
                    : 'border-[#DFE6EF] shadow-[0_2px_4px_rgba(28,48,86,0.03)]'
                }`}
              >
                {/* Miniature Rendered Preview Cover */}
                <button
                  type="button"
                  aria-label={`Enlarge ${tpl.name}`}
                  onClick={() => openPreview(tpl)}
                  className="relative flex w-full items-center justify-center bg-[#EAF0F6] hover:bg-[#E4EBF6] py-6 px-6 transition-colors cursor-pointer"
                >
                  <span className="block w-[72%] max-w-[240px] shadow-[0_5px_14px_rgba(18,39,68,0.12)] transition-transform duration-150 group-hover:-translate-y-0.5 rounded-[2px] overflow-hidden bg-white">
                    <TemplateSamplePreview
                      template={tpl}
                      companyName={companyName}
                      logoUrl={tpl.use_company_logo ? companyLogoUrl : null}
                    />
                  </span>
                  <span
                    aria-hidden="true"
                    className="absolute right-3 top-3 inline-flex h-8 w-8 items-center justify-center rounded-lg bg-white text-[#435B79] shadow-sm border border-[#DFE6EF]"
                  >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" className="h-4 w-4">
                      <path d="M4 9V4h5M15 4h5v5M4 15v5h5M15 20h5v-5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </span>
                </button>

                {/* Card Body */}
                <div className="flex flex-1 flex-col justify-between p-4 gap-3">
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <h2 className="text-[16px] font-semibold text-[#192943] leading-snug">
                        {tpl.name}
                      </h2>
                      {tpl.is_default ? (
                        <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#EAF2FF] px-2.5 py-0.5 text-[11px] font-semibold text-[#1752C4]">
                          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" className="h-3 w-3" aria-hidden="true">
                            <path d="M4 12l5 5L20 6" strokeLinecap="round" strokeLinejoin="round" />
                          </svg>
                          Default
                        </span>
                      ) : (
                        canManageTemplates && (
                          <button
                            type="button"
                            disabled={settingDefault === tpl.id}
                            onClick={() => void handleSetDefault(tpl)}
                            className="shrink-0 text-xs font-semibold text-[#225BDC] hover:underline cursor-pointer"
                          >
                            {settingDefault === tpl.id ? 'Saving...' : 'Set as Default'}
                          </button>
                        )
                      )}
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[#566982]">
                      <span className="inline-flex items-center gap-1">
                        <span className="h-2.5 w-2.5 rounded-full border border-black/10" style={{ backgroundColor: tpl.primary_color }} />
                        <span className="h-2.5 w-2.5 rounded-full border border-black/10" style={{ backgroundColor: tpl.accent_color }} />
                      </span>
                      <span>{tpl.paper_size}</span>
                      <span>·</span>
                      <span>{builtIn ? 'Built-in' : 'Custom'}</span>
                      <span>·</span>
                      <span>v{tpl.template_version}</span>
                    </div>
                  </div>

                  {/* Card Actions */}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="flex-1"
                      onClick={() => openPreview(tpl)}
                    >
                      Preview
                    </Button>
                    {canManageTemplates && (
                      <>
                        <Button
                          type="button"
                          size="sm"
                          className="flex-1"
                          onClick={() => openEdit(tpl)}
                        >
                          Customise
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={duplicatingId === tpl.id}
                          onClick={() => void handleDuplicate(tpl)}
                          title="Duplicate template"
                        >
                          {duplicatingId === tpl.id ? '...' : 'Duplicate'}
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      )}

      <p className="text-center text-xs text-[#566982]">
        Previews use fictional sample quotation data (zero confidential costs or real customer data). Visual preview reflects PDF layout configuration; editable Word (.docx) exports may reflow slightly across Office/LibreOffice versions.
      </p>

      {/* Large Preview / Split-Screen Customise Modal */}
      {modalMode !== 'none' && formState && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="tpl-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#142745]/50 p-3 sm:p-5"
        >
          <div
            className={`flex max-h-[94dvh] w-full flex-col overflow-hidden rounded-2xl bg-white shadow-2xl border border-[#DFE6EF] ${
              modalMode === 'preview' ? 'max-w-4xl' : 'max-w-6xl'
            }`}
          >
            {/* Modal Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#DFE6EF] px-4 py-3 sm:px-5">
              <div>
                <h2 id="tpl-modal-title" className="text-base font-semibold text-[#192943]">
                  {modalMode === 'preview'
                    ? activeTpl?.name
                    : modalMode === 'create'
                      ? 'Create custom template'
                      : `Customise — ${activeTpl?.name}`}
                </h2>
                <p className="text-[11px] text-[#566982]">
                  {formState.paper_size} · Sample quotation (fictional data) · PDF layout preview
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-lg border border-[#CBD5E1] bg-[#F5F7FB] p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setPreviewPage(1)}
                    className={`rounded-md px-2.5 py-1 font-medium cursor-pointer ${
                      previewPage === 1 ? 'bg-white text-[#192943] shadow-xs' : 'text-[#566982]'
                    }`}
                  >
                    Page 1
                  </button>
                  <button
                    type="button"
                    onClick={() => setPreviewPage(2)}
                    className={`rounded-md px-2.5 py-1 font-medium cursor-pointer ${
                      previewPage === 2 ? 'bg-white text-[#192943] shadow-xs' : 'text-[#566982]'
                    }`}
                  >
                    Page 2
                  </button>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setPreviewZoom((prev) => !prev)}
                >
                  {previewZoom ? 'Fit page' : 'Zoom in'}
                </Button>
                <button
                  type="button"
                  aria-label="Close preview"
                  onClick={() => setModalMode('none')}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#566982] hover:bg-[#F5F7FB] hover:text-[#192943] cursor-pointer"
                >
                  ✕
                </button>
              </div>
            </div>

            {/* Modal Body */}
            {modalMode === 'preview' ? (
              <div className="flex-1 overflow-auto bg-[#E9EEF5] p-5">
                <div
                  className={`mx-auto bg-white shadow-lg transition-all ${
                    previewZoom ? 'w-[765px]' : 'w-full max-w-[520px]'
                  }`}
                >
                  <TemplateSamplePreview
                    template={formState}
                    companyName={companyName}
                    page={previewPage}
                    logoUrl={formState.use_company_logo ? companyLogoUrl : null}
                  />
                </div>
              </div>
            ) : (
              <form
                id="tpl-customise-form"
                onSubmit={(e) => void handleSave(e)}
                className="grid flex-1 min-h-0 grid-cols-1 lg:grid-cols-[360px_minmax(0,1fr)]"
              >
                {/* Left Side: Collapsible Settings Groups */}
                <div className="overflow-y-auto border-b lg:border-b-0 lg:border-r border-[#DFE6EF] p-4 space-y-2.5 max-h-[45vh] lg:max-h-none">
                  <details open className="rounded-xl border border-[#DFE6EF] bg-[#F5F7FB]/50 p-3 space-y-3">
                    <summary className="text-xs font-semibold text-[#192943] cursor-pointer select-none">
                      Basics &amp; Layout
                    </summary>
                    <div className="space-y-3 pt-2">
                      <Input
                        label="Template name"
                        required
                        value={formState.name}
                        onChange={(e) => setFormState({ ...formState, name: e.target.value })}
                      />
                      <div>
                        <label className="block text-xs font-medium text-[#566982] mb-1">
                          Base layout
                        </label>
                        <select
                          value={formState.layout_key}
                          onChange={(e) =>
                            setFormState({
                              ...formState,
                              layout_key: e.target.value as DocumentLayoutKey,
                            })
                          }
                          className="w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-2 text-xs text-[#192943]"
                        >
                          {LAYOUT_OPTIONS.map((o) => (
                            <option key={o.value} value={o.value}>
                              {o.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <Input
                        label="Document title"
                        required
                        value={formState.document_title}
                        onChange={(e) =>
                          setFormState({ ...formState, document_title: e.target.value })
                        }
                      />
                      <div>
                        <label className="block text-xs font-medium text-[#566982] mb-1">
                          Paper size
                        </label>
                        <select
                          value={formState.paper_size}
                          onChange={(e) =>
                            setFormState({
                              ...formState,
                              paper_size: e.target.value as DocumentPaperSize,
                            })
                          }
                          className="w-full rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-2 text-xs text-[#192943]"
                        >
                          <option value="A4">A4 (210 × 297 mm)</option>
                          <option value="LETTER">Letter (8.5 × 11 in)</option>
                        </select>
                      </div>
                    </div>
                  </details>

                  <details className="rounded-xl border border-[#DFE6EF] bg-[#F5F7FB]/50 p-3 space-y-3">
                    <summary className="text-xs font-semibold text-[#192943] cursor-pointer select-none">
                      Branding, Colours &amp; Assets
                    </summary>
                    <div className="space-y-3 pt-2">
                      <div className="grid grid-cols-2 gap-3">
                        <label className="text-xs font-medium text-[#566982]">
                          Primary colour
                          <input
                            type="color"
                            value={formState.primary_color}
                            onChange={(e) =>
                              setFormState({ ...formState, primary_color: e.target.value })
                            }
                            className="mt-1 h-9 w-full rounded-lg border border-[#CBD5E1] bg-white p-1 cursor-pointer"
                          />
                        </label>
                        <label className="text-xs font-medium text-[#566982]">
                          Accent colour
                          <input
                            type="color"
                            value={formState.accent_color}
                            onChange={(e) =>
                              setFormState({ ...formState, accent_color: e.target.value })
                            }
                            className="mt-1 h-9 w-full rounded-lg border border-[#CBD5E1] bg-white p-1 cursor-pointer"
                          />
                        </label>
                      </div>
                      <label className="flex items-center gap-2 text-xs text-[#192943]">
                        <input
                          type="checkbox"
                          checked={formState.use_company_logo}
                          onChange={(e) =>
                            setFormState({ ...formState, use_company_logo: e.target.checked })
                          }
                        />
                        Include company logo
                      </label>
                      {activeTpl && (
                        <div className="space-y-2 border-t border-[#DFE6EF] pt-2">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-medium text-[#566982]">Letterhead</span>
                            <div className="flex gap-1.5">
                              <input
                                ref={letterheadInputRef}
                                type="file"
                                accept="image/png,image/jpeg,image/webp"
                                className="hidden"
                                onChange={(e) => void handleUploadAsset('letterhead', e)}
                              />
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                loading={uploadingAsset === 'letterhead'}
                                onClick={() => letterheadInputRef.current?.click()}
                              >
                                Upload
                              </Button>
                              {formState.letterhead_path && (
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleRemoveAsset('letterhead')}
                                >
                                  Remove
                                </Button>
                              )}
                            </div>
                          </div>
                          {letterheadUrl && (
                            <img src={letterheadUrl} alt="Letterhead preview" className="max-h-12 rounded border border-[#DFE6EF]" />
                          )}
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-medium text-[#566982]">Signature</span>
                            <div className="flex gap-1.5">
                              <input
                                ref={signatureInputRef}
                                type="file"
                                accept="image/png,image/jpeg,image/webp"
                                className="hidden"
                                onChange={(e) => void handleUploadAsset('signature', e)}
                              />
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                loading={uploadingAsset === 'signature'}
                                onClick={() => signatureInputRef.current?.click()}
                              >
                                Upload
                              </Button>
                              {formState.signature_path && (
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleRemoveAsset('signature')}
                                >
                                  Remove
                                </Button>
                              )}
                            </div>
                          </div>
                          {signatureUrl && (
                            <img src={signatureUrl} alt="Signature preview" className="max-h-12 rounded border border-[#DFE6EF]" />
                          )}
                        </div>
                      )}
                    </div>
                  </details>

                  <details className="rounded-xl border border-[#DFE6EF] bg-[#F5F7FB]/50 p-3 space-y-3">
                    <summary className="text-xs font-semibold text-[#192943] cursor-pointer select-none">
                      Margins, Header &amp; Footer
                    </summary>
                    <div className="space-y-3 pt-2">
                      <div className="grid grid-cols-2 gap-2">
                        <Input
                          label="Top (mm)"
                          type="number"
                          value={formState.margin_top_mm}
                          onChange={(e) => setFormState({ ...formState, margin_top_mm: e.target.value })}
                        />
                        <Input
                          label="Bottom (mm)"
                          type="number"
                          value={formState.margin_bottom_mm}
                          onChange={(e) => setFormState({ ...formState, margin_bottom_mm: e.target.value })}
                        />
                        <Input
                          label="Left (mm)"
                          type="number"
                          value={formState.margin_left_mm}
                          onChange={(e) => setFormState({ ...formState, margin_left_mm: e.target.value })}
                        />
                        <Input
                          label="Right (mm)"
                          type="number"
                          value={formState.margin_right_mm}
                          onChange={(e) => setFormState({ ...formState, margin_right_mm: e.target.value })}
                        />
                      </div>
                      <Input
                        label="Header tagline"
                        value={formState.header_text}
                        onChange={(e) => setFormState({ ...formState, header_text: e.target.value })}
                      />
                      <Input
                        label="Footer text"
                        value={formState.footer_text}
                        onChange={(e) => setFormState({ ...formState, footer_text: e.target.value })}
                      />
                    </div>
                  </details>

                  <details className="rounded-xl border border-[#DFE6EF] bg-[#F5F7FB]/50 p-3 space-y-2">
                    <summary className="text-xs font-semibold text-[#192943] cursor-pointer select-none">
                      Visible Sections &amp; Columns
                    </summary>
                    <div className="space-y-1.5 pt-2">
                      {VISIBILITY_TOGGLES.map((t) => (
                        <label key={t.key} className="flex items-center gap-2 text-xs text-[#192943]">
                          <input
                            type="checkbox"
                            checked={Boolean(formState[t.key])}
                            onChange={(e) =>
                              setFormState({ ...formState, [t.key]: e.target.checked })
                            }
                          />
                          {t.label}
                        </label>
                      ))}
                    </div>
                  </details>

                  <details className="rounded-xl border border-[#DFE6EF] bg-[#F5F7FB]/50 p-3 space-y-3">
                    <summary className="text-xs font-semibold text-[#192943] cursor-pointer select-none">
                      Signatures &amp; Default Terms
                    </summary>
                    <div className="space-y-3 pt-2">
                      <Input
                        label="Signatory label"
                        value={formState.signatory_label}
                        onChange={(e) =>
                          setFormState({ ...formState, signatory_label: e.target.value })
                        }
                      />
                      <Input
                        label="Signatory name"
                        value={formState.signatory_name}
                        onChange={(e) =>
                          setFormState({ ...formState, signatory_name: e.target.value })
                        }
                      />
                      <Input
                        label="Customer signature label"
                        value={formState.customer_signatory_label}
                        onChange={(e) =>
                          setFormState({ ...formState, customer_signatory_label: e.target.value })
                        }
                      />
                      <Input
                        label="Default payment terms"
                        value={formState.default_payment_terms}
                        onChange={(e) =>
                          setFormState({ ...formState, default_payment_terms: e.target.value })
                        }
                      />
                      <Input
                        label="Default customer notes"
                        value={formState.default_customer_notes}
                        onChange={(e) =>
                          setFormState({ ...formState, default_customer_notes: e.target.value })
                        }
                      />
                    </div>
                  </details>
                </div>

                {/* Right Side: Live Sample Quotation Preview */}
                <div className="overflow-auto bg-[#E9EEF5] p-4 sm:p-6">
                  <div
                    className={`mx-auto bg-white shadow-lg transition-all ${
                      previewZoom ? 'w-[765px]' : 'w-full max-w-[490px]'
                    }`}
                  >
                    <TemplateSamplePreview
                      template={formState}
                      companyName={companyName}
                      page={previewPage}
                      logoUrl={formState.use_company_logo ? companyLogoUrl : null}
                    />
                  </div>
                </div>
              </form>
            )}

            {/* Modal Footer */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#DFE6EF] px-4 py-3 sm:px-5 bg-white">
              <span className="text-xs text-[#566982]">
                {modalMode === 'preview'
                  ? 'Word (.docx) exports may reflow slightly across Office/LibreOffice.'
                  : 'Changes update the live preview immediately. Click Save to persist.'}
              </span>
              <div className="flex items-center gap-2">
                {modalMode === 'preview' && activeTpl ? (
                  <>
                    {!activeTpl.is_default && canManageTemplates && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          void handleSetDefault(activeTpl)
                          setModalMode('none')
                        }}
                      >
                        Set as Default
                      </Button>
                    )}
                    {canManageTemplates ? (
                      <Button key="btn-open-edit" type="button" size="sm" onClick={() => openEdit(activeTpl)}>
                        Customise Template
                      </Button>
                    ) : (
                      <Button key="btn-close-preview" type="button" size="sm" onClick={() => setModalMode('none')}>
                        Close
                      </Button>
                    )}
                  </>
                ) : (
                  <>
                    <Button key="btn-cancel-edit" type="button" variant="outline" size="sm" onClick={() => setModalMode('none')}>
                      Cancel
                    </Button>
                    <Button key="btn-save-tpl" type="submit" form="tpl-customise-form" size="sm" loading={saving}>
                      Save Template Settings
                    </Button>
                  </>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Real Quotation Document Preview Modal (with PDF / DOCX downloads) */}
      {realPreviewOpen && previewQuoteId && (
        <QuotationDocumentPreviewModal
          accessToken={accessToken}
          companyId={companyId}
          quotationId={previewQuoteId}
          quotationNumber={
            quotations.find((q) => q.id === previewQuoteId)?.quotation_number ?? 'Quotation'
          }
          canAssignTemplate={canAssignQuoteTemplate}
          onClose={() => setRealPreviewOpen(false)}
        />
      )}
    </div>
  )
}

export function DocumentTemplatesPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeRole, logoUrl } = useTenant()
  const accessToken = session?.access_token ?? null

  return (
    <DashboardLayout>
      {accessToken && activeCompanyId && activeRole ? (
        <DocumentTemplatesWorkspace
          key={activeCompanyId}
          accessToken={accessToken}
          companyId={activeCompanyId}
          companyName={activeCompany?.name ?? 'Your Company'}
          companyLogoUrl={logoUrl}
          activeRole={activeRole}
        />
      ) : (
        <Card className="p-6 text-sm text-[#566982]">
          Select an active company to manage document templates.
        </Card>
      )}
    </DashboardLayout>
  )
}
