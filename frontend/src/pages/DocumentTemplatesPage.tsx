import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { QuotationDocumentPreviewModal } from '@/components/quotations/QuotationDocumentPreviewModal'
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
  { value: 'modern_professional', label: 'Modern Professional' },
  { value: 'detailed_boq', label: 'Detailed BOQ' },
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

function DocumentTemplatesWorkspace({
  accessToken,
  companyId,
  activeRole,
}: {
  accessToken: string
  companyId: string
  activeRole: string
}) {
  const canManageTemplates = activeRole === 'owner' || activeRole === 'admin'
  const canAssignQuoteTemplate =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  const [templates, setTemplates] = useState<QuotationDocumentTemplateResponse[]>([])
  const [selectedId, setSelectedId] = useState<string>('')
  const [quotations, setQuotations] = useState<QuotationSummaryResponse[]>([])
  const [previewQuoteId, setPreviewQuoteId] = useState<string>('')
  const [previewModalOpen, setPreviewModalOpen] = useState(false)

  const [loadedCompanyId, setLoadedCompanyId] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [settingDefault, setSettingDefault] = useState(false)

  const [creatingCustom, setCreatingCustom] = useState(false)
  const [newName, setNewName] = useState('')
  const [newLayout, setNewLayout] = useState<DocumentLayoutKey>('classic_contractor')

  const [signedUrls, setSignedUrls] = useState<Record<string, string | null>>({})
  const [uploadingAsset, setUploadingAsset] = useState<'letterhead' | 'signature' | null>(null)
  const letterheadInputRef = useRef<HTMLInputElement | null>(null)
  const signatureInputRef = useRef<HTMLInputElement | null>(null)

  const loading = loadedCompanyId !== companyId
  const selectedTemplate =
    templates.find((t) => t.id === selectedId) ?? templates[0] ?? null
  const letterheadUrl = selectedTemplate?.letterhead_path
    ? (signedUrls[selectedTemplate.letterhead_path] ?? null)
    : null
  const signatureUrl = selectedTemplate?.signature_path
    ? (signedUrls[selectedTemplate.signature_path] ?? null)
    : null

  const [form, setForm] = useState<ReturnType<typeof buildFormState> | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      fetchQuotationTemplates(accessToken, companyId, false, controller.signal),
      fetchQuotations(
        accessToken,
        companyId,
        { page: 1, page_size: 20, status: 'active' },
        controller.signal,
      ),
    ])
      .then(([tplRes, quoteRes]) => {
        if (controller.signal.aborted) return
        setTemplates(tplRes.items)
        setError(null)
        const def = tplRes.items.find((t) => t.is_default) ?? tplRes.items[0]
        if (def) {
          setSelectedId(def.id)
          setForm(buildFormState(def))
        }
        setQuotations(quoteRes.items)
        if (quoteRes.items[0]) {
          setPreviewQuoteId(quoteRes.items[0].id)
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(
          err instanceof ApiError
            ? err.message
            : 'Failed to load quotation document templates.',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadedCompanyId(companyId)
      })

    return () => controller.abort()
  }, [accessToken, companyId])

  useEffect(() => {
    if (!selectedTemplate) return
    const client = getSupabaseClient()
    if (!client) return

    let active = true
    const lhPath = selectedTemplate.letterhead_path
    if (lhPath) {
      void createSignedAssetUrl(client, companyId, lhPath, 'letterhead').then(
        (url) => {
          if (active) {
            setSignedUrls((prev) => ({ ...prev, [lhPath]: url }))
          }
        },
      )
    }

    const sigPath = selectedTemplate.signature_path
    if (sigPath) {
      void createSignedAssetUrl(client, companyId, sigPath, 'signature').then(
        (url) => {
          if (active) {
            setSignedUrls((prev) => ({ ...prev, [sigPath]: url }))
          }
        },
      )
    }
    return () => {
      active = false
    }
  }, [companyId, selectedTemplate])

  const handleSelectTemplate = (tpl: QuotationDocumentTemplateResponse) => {
    setNotice(null)
    setError(null)
    setSelectedId(tpl.id)
    setForm(buildFormState(tpl))
  }

  const replaceTemplateInList = (updated: QuotationDocumentTemplateResponse) => {
    setTemplates((prev) =>
      prev.map((item) => {
        if (item.id === updated.id) return updated
        if (updated.is_default && item.is_default) {
          return { ...item, is_default: false }
        }
        return item
      }),
    )
    setForm(buildFormState(updated))
  }

  const handleSaveTemplate = async (e: FormEvent) => {
    e.preventDefault()
    if (!canManageTemplates || !selectedTemplate || !form) return
    setError(null)
    setNotice(null)
    setSaving(true)
    try {
      const updated = await updateQuotationTemplate(
        accessToken,
        companyId,
        selectedTemplate.id,
        {
          name: form.name.trim(),
          layout_key: form.layout_key,
          description: form.description.trim() || null,
          document_title: form.document_title.trim(),
          paper_size: form.paper_size,
          primary_color: form.primary_color,
          accent_color: form.accent_color,
          margin_top_mm: form.margin_top_mm,
          margin_bottom_mm: form.margin_bottom_mm,
          margin_left_mm: form.margin_left_mm,
          margin_right_mm: form.margin_right_mm,
          use_company_logo: form.use_company_logo,
          header_text: form.header_text.trim() || null,
          footer_text: form.footer_text.trim() || null,
          signatory_label: form.signatory_label.trim(),
          signatory_name: form.signatory_name.trim() || null,
          show_customer_signature: form.show_customer_signature,
          customer_signatory_label: form.customer_signatory_label.trim(),
          show_company_address: form.show_company_address,
          show_company_gstin: form.show_company_gstin,
          show_company_contact: form.show_company_contact,
          show_hsn_sac: form.show_hsn_sac,
          show_item_code: form.show_item_code,
          show_item_description: form.show_item_description,
          show_discount_column: form.show_discount_column,
          show_gst_column: form.show_gst_column,
          show_gst_breakup: form.show_gst_breakup,
          show_advance_balance: form.show_advance_balance,
          show_amount_in_words: form.show_amount_in_words,
          show_payment_terms: form.show_payment_terms,
          show_terms_and_conditions: form.show_terms_and_conditions,
          show_customer_notes: form.show_customer_notes,
          show_signature_block: form.show_signature_block,
          show_page_numbers: form.show_page_numbers,
          show_draft_watermark: form.show_draft_watermark,
          default_payment_terms: form.default_payment_terms.trim() || null,
          default_terms_and_conditions:
            form.default_terms_and_conditions.trim() || null,
          default_customer_notes: form.default_customer_notes.trim() || null,
        },
      )
      replaceTemplateInList(updated)
      setNotice(
        `Saved template "${updated.name}" (v${updated.template_version}).`,
      )
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to save document template changes.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleSetDefault = async () => {
    if (!canManageTemplates || !selectedTemplate) return
    setSettingDefault(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await setDefaultQuotationTemplate(
        accessToken,
        companyId,
        selectedTemplate.id,
      )
      replaceTemplateInList(updated)
      setNotice(`"${updated.name}" is now the default quotation template.`)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to set default document template.',
      )
    } finally {
      setSettingDefault(false)
    }
  }

  const handleCreateCustomTemplate = async (e: FormEvent) => {
    e.preventDefault()
    if (!canManageTemplates || !form) return
    const trimmed = newName.trim()
    if (!trimmed) {
      setError('Enter a name for the new document template.')
      return
    }
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const payload: QuotationDocumentTemplateCreatePayload = {
        ...form,
        name: trimmed,
        layout_key: newLayout,
        description: form.description.trim() || null,
        header_text: form.header_text.trim() || null,
        footer_text: form.footer_text.trim() || null,
        signatory_name: form.signatory_name.trim() || null,
        letterhead_path: null,
        signature_path: null,
        default_payment_terms: form.default_payment_terms.trim() || null,
        default_terms_and_conditions:
          form.default_terms_and_conditions.trim() || null,
        default_customer_notes: form.default_customer_notes.trim() || null,
      }
      const created = await createQuotationTemplate(accessToken, companyId, payload)
      setTemplates((prev) => [...prev, created])
      setSelectedId(created.id)
      setForm(buildFormState(created))
      setNewName('')
      setCreatingCustom(false)
      setNotice(`Created custom document template "${created.name}".`)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError ? err.message : 'Unable to create document template.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleAssetUpload = async (
    folder: 'letterhead' | 'signature',
    e: ChangeEvent<HTMLInputElement>,
  ) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file || !canManageTemplates || !selectedTemplate) return

    const validationError = validateLogoFile(file)
    if (validationError) {
      setError(validationError)
      return
    }

    const client = getSupabaseClient()
    if (!client) {
      setError('Supabase storage client is unavailable.')
      return
    }

    setError(null)
    setNotice(null)
    setUploadingAsset(folder)
    const previousPath =
      folder === 'letterhead'
        ? selectedTemplate.letterhead_path
        : selectedTemplate.signature_path
    try {
      const uploadedPath = await uploadCompanyBrandingAsset(
        client,
        companyId,
        folder,
        file,
      )
      const patch =
        folder === 'letterhead'
          ? { letterhead_path: uploadedPath }
          : { signature_path: uploadedPath }
      try {
        const updated = await updateQuotationTemplate(
          accessToken,
          companyId,
          selectedTemplate.id,
          patch,
        )
        replaceTemplateInList(updated)
        if (previousPath && previousPath !== uploadedPath) {
          await removeCompanyBrandingAssetObject(
            client,
            companyId,
            previousPath,
            folder,
          )
        }
        setNotice(`Uploaded ${folder} branding asset safely.`)
      } catch (saveErr) {
        // Keep previous asset intact and clean up orphaned new upload if DB update failed
        await removeCompanyBrandingAssetObject(client, companyId, uploadedPath, folder)
        throw saveErr
      }
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : `Failed to upload ${folder} image.`,
      )
    } finally {
      setUploadingAsset(null)
    }
  }

  const handleRemoveAsset = async (folder: 'letterhead' | 'signature') => {
    if (!canManageTemplates || !selectedTemplate) return
    const existingPath =
      folder === 'letterhead'
        ? selectedTemplate.letterhead_path
        : selectedTemplate.signature_path
    if (!existingPath) return

    const client = getSupabaseClient()
    setUploadingAsset(folder)
    setError(null)
    setNotice(null)
    try {
      const updated = await updateQuotationTemplate(
        accessToken,
        companyId,
        selectedTemplate.id,
        folder === 'letterhead' ? { letterhead_path: null } : { signature_path: null },
      )
      replaceTemplateInList(updated)
      if (client) {
        await removeCompanyBrandingAssetObject(client, companyId, existingPath, folder)
      }
      setNotice(`Removed ${folder} asset from "${updated.name}".`)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : `Unable to remove ${folder} asset.`,
      )
    } finally {
      setUploadingAsset(null)
    }
  }

  const previewQuote = quotations.find((q) => q.id === previewQuoteId) ?? null

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Quotation Document Templates
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Configure PDF and Word quotation layouts, paper size, branding colors, letterhead &amp; signature assets, and customer-facing sections.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {quotations.length > 0 && selectedTemplate && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Select quotation for live template preview"
                value={previewQuoteId}
                onChange={(e) => setPreviewQuoteId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-900"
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
                onClick={() => setPreviewModalOpen(true)}
                disabled={!previewQuote}
              >
                Preview Template on Quote
              </Button>
            </div>
          )}

          {canManageTemplates && (
            <Button
              type="button"
              onClick={() => setCreatingCustom((prev) => !prev)}
            >
              {creatingCustom ? 'Close New Form' : 'New Custom Template'}
            </Button>
          )}
        </div>
      </div>

      {!canManageTemplates && (
        <Alert variant="info" title="Read-only template configuration">
          Your role (<strong>{activeRole}</strong>) can view and preview quotation templates. Only company owners and admins can modify company-wide template defaults or upload branding images.
        </Alert>
      )}

      {notice && <Alert variant="success">{notice}</Alert>}
      {error && <Alert variant="error">{error}</Alert>}

      {creatingCustom && canManageTemplates && (
        <Card className="p-5 border-amber-200 bg-amber-50/40">
          <form onSubmit={handleCreateCustomTemplate} className="space-y-4">
            <h2 className="text-base font-semibold text-slate-900">
              Create Custom Quotation Template
            </h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="New Template Name"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Industrial Tender BOQ"
                required
              />
              <div className="space-y-1.5">
                <label
                  htmlFor="new-template-layout"
                  className="block text-sm font-medium text-slate-700"
                >
                  Base Layout
                </label>
                <select
                  id="new-template-layout"
                  value={newLayout}
                  onChange={(e) =>
                    setNewLayout(e.target.value as DocumentLayoutKey)
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                >
                  {LAYOUT_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setCreatingCustom(false)}
              >
                Cancel
              </Button>
              <Button type="submit" loading={saving}>
                Create Template
              </Button>
            </div>
          </form>
        </Card>
      )}

      {loading ? (
        <Card className="p-8 text-center">
          <p role="status" className="text-sm text-slate-600">
            Loading document templates...
          </p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          {/* Template Selector List */}
          <Card className="p-4 space-y-3 h-fit">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-600">
              Available Templates ({templates.length})
            </h2>
            <div className="space-y-2">
              {templates.map((tpl) => {
                const isSelected = tpl.id === selectedTemplate?.id
                return (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => handleSelectTemplate(tpl)}
                    className={`w-full rounded-lg border p-3 text-left transition-colors ${
                      isSelected
                        ? 'border-amber-500 bg-amber-50/70'
                        : 'border-slate-200 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-sm text-slate-900">
                        {tpl.name}
                      </span>
                      {tpl.is_default && (
                        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900 border border-amber-300">
                          Default
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-xs text-slate-600">
                      <span
                        className="inline-block h-3 w-3 rounded-full border border-slate-300"
                        style={{ backgroundColor: tpl.primary_color }}
                      />
                      <span
                        className="inline-block h-3 w-3 rounded-full border border-slate-300"
                        style={{ backgroundColor: tpl.accent_color }}
                      />
                      <span>
                        {tpl.paper_size} · v{tpl.template_version}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          </Card>

          {/* Configuration Form */}
          {selectedTemplate && form && (
            <Card className="p-5 lg:col-span-2">
              <form onSubmit={handleSaveTemplate} className="space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-200">
                  <div>
                    <h2 className="text-lg font-semibold text-slate-900">
                      {selectedTemplate.name}
                    </h2>
                    <p className="text-xs text-slate-500">
                      Version {selectedTemplate.template_version} · Layout:{' '}
                      {
                        LAYOUT_OPTIONS.find(
                          (l) => l.value === selectedTemplate.layout_key,
                        )?.label
                      }
                    </p>
                  </div>
                  {canManageTemplates && !selectedTemplate.is_default && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      loading={settingDefault}
                      onClick={() => void handleSetDefault()}
                    >
                      Set as Default
                    </Button>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Input
                    label="Template Name"
                    value={form.name}
                    disabled={!canManageTemplates}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    required
                  />
                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-layout-select"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Built-in Layout Style
                    </label>
                    <select
                      id="tpl-layout-select"
                      value={form.layout_key}
                      disabled={!canManageTemplates}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          layout_key: e.target.value as DocumentLayoutKey,
                        })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100"
                    >
                      {LAYOUT_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  <Input
                    label="Document Title"
                    value={form.document_title}
                    disabled={!canManageTemplates}
                    onChange={(e) =>
                      setForm({ ...form, document_title: e.target.value })
                    }
                    required
                  />

                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-paper-size"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Paper Size
                    </label>
                    <select
                      id="tpl-paper-size"
                      value={form.paper_size}
                      disabled={!canManageTemplates}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          paper_size: e.target.value as DocumentPaperSize,
                        })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100"
                    >
                      <option value="A4">A4 (210 × 297 mm)</option>
                      <option value="LETTER">US Letter (8.5 × 11 in)</option>
                    </select>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-primary-color"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Primary Color
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        id="tpl-primary-color"
                        type="color"
                        disabled={!canManageTemplates}
                        value={form.primary_color}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            primary_color: e.target.value.toUpperCase(),
                          })
                        }
                        className="h-9 w-12 rounded border border-slate-300 bg-white p-0.5"
                      />
                      <span className="font-mono text-xs text-slate-600">
                        {form.primary_color}
                      </span>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-accent-color"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Accent Color
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        id="tpl-accent-color"
                        type="color"
                        disabled={!canManageTemplates}
                        value={form.accent_color}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            accent_color: e.target.value.toUpperCase(),
                          })
                        }
                        className="h-9 w-12 rounded border border-slate-300 bg-white p-0.5"
                      />
                      <span className="font-mono text-xs text-slate-600">
                        {form.accent_color}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Page Margins */}
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <Input
                    label="Top Margin (mm)"
                    type="number"
                    step="0.5"
                    min="8"
                    max="40"
                    disabled={!canManageTemplates}
                    value={form.margin_top_mm}
                    onChange={(e) =>
                      setForm({ ...form, margin_top_mm: e.target.value })
                    }
                  />
                  <Input
                    label="Bottom Margin (mm)"
                    type="number"
                    step="0.5"
                    min="8"
                    max="40"
                    disabled={!canManageTemplates}
                    value={form.margin_bottom_mm}
                    onChange={(e) =>
                      setForm({ ...form, margin_bottom_mm: e.target.value })
                    }
                  />
                  <Input
                    label="Left Margin (mm)"
                    type="number"
                    step="0.5"
                    min="8"
                    max="35"
                    disabled={!canManageTemplates}
                    value={form.margin_left_mm}
                    onChange={(e) =>
                      setForm({ ...form, margin_left_mm: e.target.value })
                    }
                  />
                  <Input
                    label="Right Margin (mm)"
                    type="number"
                    step="0.5"
                    min="8"
                    max="35"
                    disabled={!canManageTemplates}
                    value={form.margin_right_mm}
                    onChange={(e) =>
                      setForm({ ...form, margin_right_mm: e.target.value })
                    }
                  />
                </div>

                {/* Header, Footer & Signatory */}
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Input
                    label="Header Tagline"
                    value={form.header_text}
                    disabled={!canManageTemplates}
                    placeholder="e.g. Licensed Class-I Electrical Contractors"
                    onChange={(e) =>
                      setForm({ ...form, header_text: e.target.value })
                    }
                  />
                  <Input
                    label="Footer Text"
                    value={form.footer_text}
                    disabled={!canManageTemplates}
                    placeholder="e.g. Registered Office / Branch Details"
                    onChange={(e) =>
                      setForm({ ...form, footer_text: e.target.value })
                    }
                  />
                  <Input
                    label="Signatory Name"
                    value={form.signatory_name}
                    disabled={!canManageTemplates}
                    placeholder="Optional signatory full name"
                    onChange={(e) =>
                      setForm({ ...form, signatory_name: e.target.value })
                    }
                  />
                  <Input
                    label="Signatory Label"
                    value={form.signatory_label}
                    disabled={!canManageTemplates}
                    onChange={(e) =>
                      setForm({ ...form, signatory_label: e.target.value })
                    }
                    required
                  />
                  <Input
                    label="Customer Signature Label"
                    value={form.customer_signatory_label}
                    disabled={!canManageTemplates}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        customer_signatory_label: e.target.value,
                      })
                    }
                    required
                  />
                </div>

                {/* Branding Assets (Logo toggle, Private Letterhead & Signature) */}
                <div className="rounded-lg border border-slate-200 p-4 space-y-4 bg-slate-50/70">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">
                      Branding Assets
                    </h3>
                    <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                      <input
                        type="checkbox"
                        checked={form.use_company_logo}
                        disabled={!canManageTemplates}
                        onChange={(e) =>
                          setForm({ ...form, use_company_logo: e.target.checked })
                        }
                        className="rounded border-slate-300"
                      />
                      Include Company Logo
                    </label>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 text-xs">
                    <div className="rounded border border-slate-200 bg-white p-3 space-y-2">
                      <div className="font-medium text-slate-800">
                        Letterhead Banner (Optional PNG/JPEG/WebP up to 2 MB)
                      </div>
                      {letterheadUrl ? (
                        <img
                          src={letterheadUrl}
                          alt="Template letterhead preview"
                          className="h-14 w-full object-contain rounded border border-slate-100"
                        />
                      ) : (
                        <div className="text-slate-500">No letterhead uploaded.</div>
                      )}
                      {canManageTemplates && (
                        <div className="flex flex-wrap gap-2">
                          <input
                            ref={letterheadInputRef}
                            type="file"
                            accept="image/png,image/jpeg,image/webp"
                            className="hidden"
                            onChange={(e) => void handleAssetUpload('letterhead', e)}
                          />
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            loading={uploadingAsset === 'letterhead'}
                            onClick={() => letterheadInputRef.current?.click()}
                          >
                            {selectedTemplate.letterhead_path
                              ? 'Replace Letterhead'
                              : 'Upload Letterhead'}
                          </Button>
                          {selectedTemplate.letterhead_path && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={uploadingAsset !== null}
                              onClick={() => void handleRemoveAsset('letterhead')}
                            >
                              Remove
                            </Button>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="rounded border border-slate-200 bg-white p-3 space-y-2">
                      <div className="font-medium text-slate-800">
                        Authorized Signature Image (Optional PNG/JPEG/WebP)
                      </div>
                      {signatureUrl ? (
                        <img
                          src={signatureUrl}
                          alt="Template signature preview"
                          className="h-14 w-full object-contain rounded border border-slate-100"
                        />
                      ) : (
                        <div className="text-slate-500">
                          No signature image uploaded.
                        </div>
                      )}
                      {canManageTemplates && (
                        <div className="flex flex-wrap gap-2">
                          <input
                            ref={signatureInputRef}
                            type="file"
                            accept="image/png,image/jpeg,image/webp"
                            className="hidden"
                            onChange={(e) => void handleAssetUpload('signature', e)}
                          />
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            loading={uploadingAsset === 'signature'}
                            onClick={() => signatureInputRef.current?.click()}
                          >
                            {selectedTemplate.signature_path
                              ? 'Replace Signature'
                              : 'Upload Signature'}
                          </Button>
                          {selectedTemplate.signature_path && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={uploadingAsset !== null}
                              onClick={() => void handleRemoveAsset('signature')}
                            >
                              Remove
                            </Button>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Visibility Toggles */}
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Visible Sections &amp; Columns
                  </h3>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    {VISIBILITY_TOGGLES.map((toggle) => (
                      <label
                        key={toggle.key}
                        className="inline-flex items-center gap-2 text-xs text-slate-700"
                      >
                        <input
                          type="checkbox"
                          checked={Boolean(form[toggle.key])}
                          disabled={!canManageTemplates}
                          onChange={(e) =>
                            setForm({ ...form, [toggle.key]: e.target.checked })
                          }
                          className="rounded border-slate-300"
                        />
                        {toggle.label}
                      </label>
                    ))}
                  </div>
                </div>

                {/* Default Terms */}
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-default-payment"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Default Payment Terms Fallback
                    </label>
                    <textarea
                      id="tpl-default-payment"
                      rows={2}
                      disabled={!canManageTemplates}
                      value={form.default_payment_terms}
                      onChange={(e) =>
                        setForm({ ...form, default_payment_terms: e.target.value })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label
                      htmlFor="tpl-default-notes"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Default Customer Notes Fallback
                    </label>
                    <textarea
                      id="tpl-default-notes"
                      rows={2}
                      disabled={!canManageTemplates}
                      value={form.default_customer_notes}
                      onChange={(e) =>
                        setForm({ ...form, default_customer_notes: e.target.value })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100"
                    />
                  </div>
                  <div className="space-y-1.5 sm:col-span-2">
                    <label
                      htmlFor="tpl-default-tnc"
                      className="block text-sm font-medium text-slate-700"
                    >
                      Default Terms &amp; Conditions Fallback
                    </label>
                    <textarea
                      id="tpl-default-tnc"
                      rows={3}
                      disabled={!canManageTemplates}
                      value={form.default_terms_and_conditions}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          default_terms_and_conditions: e.target.value,
                        })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 disabled:bg-slate-100"
                    />
                  </div>
                </div>

                {canManageTemplates && (
                  <div className="flex justify-end pt-2 border-t border-slate-100">
                    <Button type="submit" loading={saving}>
                      Save Template Settings
                    </Button>
                  </div>
                )}
              </form>
            </Card>
          )}
        </div>
      )}

      {previewModalOpen && previewQuote && selectedTemplate && (
        <QuotationDocumentPreviewModal
          accessToken={accessToken}
          companyId={companyId}
          quotationId={previewQuote.id}
          quotationNumber={previewQuote.quotation_number}
          initialTemplateId={selectedTemplate.id}
          expectedVersion={previewQuote.version}
          canAssignTemplate={canAssignQuoteTemplate}
          onClose={() => setPreviewModalOpen(false)}
          onTemplateAssigned={(tplId, nextVersion) => {
            setQuotations((prev) =>
              prev.map((q) =>
                q.id === previewQuote.id
                  ? {
                      ...q,
                      template_id: tplId,
                      version: nextVersion ?? q.version,
                    }
                  : q,
              ),
            )
          }}
        />
      )}
    </div>
  )
}

export function DocumentTemplatesPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeRole } = useTenant()
  const accessToken = session?.access_token ?? null

  return (
    <DashboardLayout>
      {accessToken && activeCompanyId && activeRole ? (
        <DocumentTemplatesWorkspace
          key={activeCompanyId}
          accessToken={accessToken}
          companyId={activeCompanyId}
          activeRole={activeRole}
        />
      ) : (
        <Card className="p-6 text-sm text-slate-600">
          Select an active company to manage document templates.
        </Card>
      )}
    </DashboardLayout>
  )
}
