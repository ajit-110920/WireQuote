import { useCallback, useEffect, useRef, useState } from 'react'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  archiveHistoricalDocument,
  cancelHistoricalDocument,
  decideHistoricalExtractionReview,
  deleteHistoricalDocumentPermanently,
  downloadHistoricalDocumentBlob,
  fetchHistoricalDocumentDetail,
  fetchHistoricalDocuments,
  restoreHistoricalDocument,
  retryHistoricalDocument,
  saveHistoricalExtractionReview,
  searchHistoricalKnowledgeBase,
  uploadHistoricalDocumentsBulk,
} from '@/lib/api'
import type {
  HistoricalBulkUploadResponse,
  HistoricalDocumentDetailResponse,
  HistoricalDocumentSummary,
  HistoricalExtractedItem,
  HistoricalItemCategory,
  HistoricalSearchResponse,
} from '@/types/historical'

const STATUS_BADGE_MAP: Record<string, string> = {
  queued: 'bg-slate-100 text-slate-700 border-[#DFE6EF]',
  pending: 'bg-slate-100 text-slate-700 border-[#DFE6EF]',
  processing: 'bg-blue-50 text-blue-700 border-blue-200',
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  unreviewed: 'bg-amber-50 text-amber-800 border-amber-200',
  needs_correction: 'bg-amber-50 text-amber-800 border-amber-200',
  failed: 'bg-rose-50 text-rose-700 border-rose-200',
  rejected: 'bg-rose-50 text-rose-700 border-rose-200',
  cancelled: 'bg-slate-100 text-[#566982] border-slate-300',
  skipped: 'bg-slate-100 text-[#566982] border-[#DFE6EF]',
}

function StatusBadge({ value }: { value: string }) {
  const cls = STATUS_BADGE_MAP[value] ?? 'bg-slate-100 text-slate-700 border-[#DFE6EF]'
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize ${cls}`}>
      {value.replace('_', ' ')}
    </span>
  )
}

interface EditableReviewItem {
  id?: string | null
  item_category: HistoricalItemCategory
  description: string
  brand: string
  model_number: string
  technical_specs: string
  quantity_normalized: string
  unit_normalized: string
  unit_rate_normalized: string
  line_amount_normalized: string
  currency_code: string
  source_locator: string
  provenance: 'deterministic' | 'ai_extracted' | 'human_corrected'
  needs_review: boolean
  is_edited: boolean
  missing_value_flags: string[]
}

function toEditableItem(item: HistoricalExtractedItem): EditableReviewItem {
  return {
    id: item.id,
    item_category: item.item_category,
    description: item.description,
    brand: item.brand ?? '',
    model_number: item.model_number ?? '',
    technical_specs: item.technical_specs ?? '',
    quantity_normalized: item.quantity_normalized ?? '',
    unit_normalized: item.unit_normalized ?? '',
    unit_rate_normalized: item.unit_rate_normalized ?? '',
    line_amount_normalized: item.line_amount_normalized ?? '',
    currency_code: item.currency_code || 'INR',
    source_locator: item.source_locator ?? '',
    provenance: item.provenance,
    needs_review: item.needs_review,
    is_edited: item.is_edited,
    missing_value_flags: item.missing_value_flags ?? [],
  }
}

export function KnowledgeBasePage() {
  const { session } = useAuth()
  const accessToken = session?.access_token ?? null
  const { activeCompanyId, activeRole, canManageCompany } = useTenant()
  const canEditReview =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  const [activeTab, setActiveTab] = useState<'library' | 'search'>('library')
  const [documents, setDocuments] = useState<HistoricalDocumentSummary[]>([])
  const [totalDocs, setTotalDocs] = useState(0)
  const [page, setPage] = useState(1)
  const pageSize = 15

  const [searchFilter, setSearchFilter] = useState('')
  const [procFilter, setProcFilter] = useState('')
  const [reviewFilter, setReviewFilter] = useState('')
  const [archiveFilter, setArchiveFilter] = useState<'active' | 'archived' | 'all'>('active')
  const [loadingDocs, setLoadingDocs] = useState(false)
  const [docsError, setDocsError] = useState<string | null>(null)
  const [actionBanner, setActionBanner] = useState<string | null>(null)

  // Bulk Drag & Drop Upload
  const [dragActive, setDragActive] = useState(false)
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [externalAiAuthorized, setExternalAiAuthorized] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadPct, setUploadPct] = useState(0)
  const [uploadResult, setUploadResult] = useState<HistoricalBulkUploadResponse | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  // Detail / Review / Preview
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null)
  const [detail, setDetail] = useState<HistoricalDocumentDetailResponse | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [previewMime, setPreviewMime] = useState<string | null>(null)
  const [loadingPreview, setLoadingPreview] = useState(false)
  const [deleteConfirmId, setDeleteConfirmId] = useState<string | null>(null)

  // Editable Extraction State
  const [editRefNo, setEditRefNo] = useState('')
  const [editDocDate, setEditDocDate] = useState('')
  const [editCurrency, setEditCurrency] = useState('INR')
  const [editQuotedTotal, setEditQuotedTotal] = useState('')
  const [editTaxRate, setEditTaxRate] = useState('')
  const [editPaymentTerms, setEditPaymentTerms] = useState('')
  const [editReviewNotes, setEditReviewNotes] = useState('')
  const [editItems, setEditItems] = useState<EditableReviewItem[]>([])
  const [savingReview, setSavingReview] = useState(false)
  const [deciding, setDeciding] = useState(false)

  // Hybrid Search State
  const [searchQuery, setSearchQuery] = useState('')
  const [useSemantic, setUseSemantic] = useState(true)
  const [searchDateFrom, setSearchDateFrom] = useState('')
  const [searchDateTo, setSearchDateTo] = useState('')
  const [searchCategory, setSearchCategory] = useState('')
  const [searchReviewOnly, setSearchReviewOnly] = useState<'all' | 'approved'>('all')
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [searchResult, setSearchResult] = useState<HistoricalSearchResponse | null>(null)

  const listAbortRef = useRef<AbortController | null>(null)
  const previewUrlRef = useRef<string | null>(null)

  const clearPreviewUrl = useCallback(() => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current)
      previewUrlRef.current = null
    }
    setPreviewUrl(null)
    setPreviewMime(null)
  }, [])

  useEffect(() => clearPreviewUrl, [clearPreviewUrl])

  const loadDocuments = useCallback(async () => {
    if (!accessToken || !activeCompanyId) return
    listAbortRef.current?.abort()
    const ctrl = new AbortController()
    listAbortRef.current = ctrl
    setLoadingDocs(true)
    setDocsError(null)
    try {
      const resp = await fetchHistoricalDocuments(
        accessToken,
        activeCompanyId,
        {
          search: searchFilter,
          processing_status: procFilter || undefined,
          review_status: reviewFilter || undefined,
          status: archiveFilter,
          page,
          page_size: pageSize,
        },
        ctrl.signal,
      )
      setDocuments(resp.items)
      setTotalDocs(resp.total)
    } catch (err: unknown) {
      if ((err as Error).name !== 'AbortError') {
        setDocsError(err instanceof Error ? err.message : 'Unable to load historical documents.')
      }
    } finally {
      setLoadingDocs(false)
    }
  }, [
    accessToken,
    activeCompanyId,
    searchFilter,
    procFilter,
    reviewFilter,
    archiveFilter,
    page,
  ])

  const [trackedCompanyId, setTrackedCompanyId] = useState<string | null>(activeCompanyId ?? null)
  if (trackedCompanyId !== (activeCompanyId ?? null)) {
    setTrackedCompanyId(activeCompanyId ?? null)
    if (selectedDocId !== null) setSelectedDocId(null)
    if (detail !== null) setDetail(null)
    if (searchResult !== null) setSearchResult(null)
    if (uploadResult !== null) setUploadResult(null)
    if (previewUrl !== null) setPreviewUrl(null)
    if (previewMime !== null) setPreviewMime(null)
  }

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl)
    }
  }, [previewUrl])

  useEffect(() => {
    if (!accessToken || !activeCompanyId) return
    const ctrl = new AbortController()
    listAbortRef.current?.abort()
    listAbortRef.current = ctrl

    let active = true
    void (async () => {
      try {
        const resp = await fetchHistoricalDocuments(
          accessToken,
          activeCompanyId,
          {
            search: searchFilter,
            processing_status: procFilter || undefined,
            review_status: reviewFilter || undefined,
            status: archiveFilter,
            page,
            page_size: pageSize,
          },
          ctrl.signal,
        )
        if (!active) return
        setDocuments(resp.items)
        setTotalDocs(resp.total)
        setDocsError(null)
      } catch (err: unknown) {
        if (active && (err as Error).name !== 'AbortError') {
          setDocsError(err instanceof Error ? err.message : 'Unable to load historical documents.')
        }
      } finally {
        if (active) setLoadingDocs(false)
      }
    })()

    return () => {
      active = false
      ctrl.abort()
    }
  }, [
    accessToken,
    activeCompanyId,
    searchFilter,
    procFilter,
    reviewFilter,
    archiveFilter,
    page,
  ])

  const openDocumentDetail = async (docId: string) => {
    if (!session?.access_token || !activeCompanyId) return
    setSelectedDocId(docId)
    setLoadingDetail(true)
    setDetailError(null)
    clearPreviewUrl()

    try {
      const res = await fetchHistoricalDocumentDetail(
        session.access_token,
        activeCompanyId,
        docId,
      )
      setDetail(res)
      setEditRefNo(res.extraction?.quotation_reference_raw ?? '')
      setEditDocDate(res.extraction?.quotation_date_normalized ?? res.document.document_date ?? '')
      setEditCurrency(res.extraction?.currency_normalized ?? 'INR')
      setEditQuotedTotal(res.extraction?.quoted_total_normalized ?? '')
      setEditTaxRate(res.extraction?.tax_rate_normalized ?? '')
      setEditPaymentTerms(res.extraction?.payment_terms ?? '')
      setEditReviewNotes(res.document.review_notes ?? '')
      setEditItems(res.items.map(toEditableItem))
    } catch (err: unknown) {
      setDetailError(err instanceof Error ? err.message : 'Unable to load document details.')
    } finally {
      setLoadingDetail(false)
    }
  }

  const handleLoadOriginalPreview = async () => {
    if (!session?.access_token || !activeCompanyId || !detail) return
    setLoadingPreview(true)
    clearPreviewUrl()
    try {
      const blob = await downloadHistoricalDocumentBlob(
        session.access_token,
        activeCompanyId,
        detail.document.id,
      )
      const url = URL.createObjectURL(blob)
      previewUrlRef.current = url
      setPreviewUrl(url)
      setPreviewMime(detail.document.mime_type)
    } catch (err: unknown) {
      setDetailError(err instanceof Error ? err.message : 'Unable to preview original file.')
    } finally {
      setLoadingPreview(false)
    }
  }

  const handleBulkUpload = async () => {
    if (!session?.access_token || !activeCompanyId || selectedFiles.length === 0) return
    setUploading(true)
    setUploadPct(0)
    setUploadError(null)
    setUploadResult(null)
    try {
      const res = await uploadHistoricalDocumentsBulk(
        session.access_token,
        activeCompanyId,
        selectedFiles,
        externalAiAuthorized,
        setUploadPct,
      )
      setUploadResult(res)
      setSelectedFiles([])
      if (fileInputRef.current) fileInputRef.current.value = ''
      await loadDocuments()
    } catch (err: unknown) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  const handleRetry = async (
    docId: string,
    stage: 'full_pipeline' | 'indexing_only' = 'full_pipeline',
  ) => {
    if (!session?.access_token || !activeCompanyId) return
    try {
      await retryHistoricalDocument(session.access_token, activeCompanyId, docId, stage)
      setActionBanner(
        stage === 'indexing_only'
          ? 'Queued historical document for search re-indexing.'
          : 'Queued historical document for reprocessing.',
      )
      await loadDocuments()
      if (selectedDocId === docId) await openDocumentDetail(docId)
    } catch (err: unknown) {
      setDocsError(err instanceof Error ? err.message : 'Retry failed.')
    }
  }

  const handleCancel = async (docId: string) => {
    if (!session?.access_token || !activeCompanyId) return
    try {
      await cancelHistoricalDocument(session.access_token, activeCompanyId, docId)
      setActionBanner('Cancelled historical processing job.')
      await loadDocuments()
      if (selectedDocId === docId) await openDocumentDetail(docId)
    } catch (err: unknown) {
      setDocsError(err instanceof Error ? err.message : 'Cancel failed.')
    }
  }

  const handleArchiveToggle = async (doc: HistoricalDocumentSummary) => {
    if (!session?.access_token || !activeCompanyId) return
    try {
      if (doc.is_active) {
        await archiveHistoricalDocument(session.access_token, activeCompanyId, doc.id)
        setActionBanner(`Archived "${doc.title}".`)
      } else {
        await restoreHistoricalDocument(session.access_token, activeCompanyId, doc.id)
        setActionBanner(`Restored "${doc.title}".`)
      }
      await loadDocuments()
      if (selectedDocId === doc.id) await openDocumentDetail(doc.id)
    } catch (err: unknown) {
      setDocsError(err instanceof Error ? err.message : 'Archive state update failed.')
    }
  }

  const handlePermanentDelete = async (docId: string) => {
    if (!session?.access_token || !activeCompanyId) return
    try {
      await deleteHistoricalDocumentPermanently(session.access_token, activeCompanyId, docId)
      setDeleteConfirmId(null)
      if (selectedDocId === docId) {
        setSelectedDocId(null)
        setDetail(null)
        clearPreviewUrl()
      }
      setActionBanner('Historical document and storage artifact permanently deleted.')
      await loadDocuments()
    } catch (err: unknown) {
      setDocsError(err instanceof Error ? err.message : 'Delete failed.')
    }
  }

  const handleSaveReview = async () => {
    if (!session?.access_token || !activeCompanyId || !detail) return
    setSavingReview(true)
    setDetailError(null)
    try {
      await saveHistoricalExtractionReview(
        session.access_token,
        activeCompanyId,
        detail.document.id,
        {
          expected_version: detail.document.version,
          metadata: {
            quotation_reference_raw: editRefNo.trim() || null,
            quotation_date_normalized: editDocDate.trim() || null,
            currency_normalized: editCurrency.trim() || 'INR',
            quoted_total_normalized: editQuotedTotal.trim() || null,
            tax_rate_normalized: editTaxRate.trim() || null,
            payment_terms: editPaymentTerms.trim() || null,
          },
          items: editItems.map((it) => ({
            id: it.id || null,
            item_category: it.item_category,
            description: it.description.trim() || 'Item',
            brand: it.brand.trim() || null,
            model_number: it.model_number.trim() || null,
            technical_specs: it.technical_specs.trim() || null,
            quantity_normalized: it.quantity_normalized.trim() || null,
            unit_normalized: it.unit_normalized.trim() || null,
            unit_rate_normalized: it.unit_rate_normalized.trim() || null,
            line_amount_normalized: it.line_amount_normalized.trim() || null,
            currency_code: it.currency_code || 'INR',
            source_locator: it.source_locator.trim() || null,
            provenance: it.is_edited ? 'human_corrected' : it.provenance,
            needs_review: it.needs_review,
            is_edited: it.is_edited,
            missing_value_flags: it.missing_value_flags,
          })),
          review_notes: editReviewNotes.trim() || null,
        },
      )
      setActionBanner(
        'Saved extraction corrections. Outdated search index cleared; re-index to publish updated rates.',
      )
      await openDocumentDetail(detail.document.id)
      await loadDocuments()
    } catch (err: unknown) {
      setDetailError(err instanceof Error ? err.message : 'Unable to save corrections.')
    } finally {
      setSavingReview(false)
    }
  }

  const handleDecision = async (decision: 'approved' | 'rejected') => {
    if (!session?.access_token || !activeCompanyId || !detail) return
    setDeciding(true)
    setDetailError(null)
    try {
      await decideHistoricalExtractionReview(
        session.access_token,
        activeCompanyId,
        detail.document.id,
        {
          decision,
          expected_version: detail.document.version,
          review_notes: editReviewNotes.trim() || null,
        },
      )
      setActionBanner(
        decision === 'approved'
          ? 'Historical extraction approved as trusted reference evidence.'
          : 'Historical extraction marked rejected.',
      )
      await openDocumentDetail(detail.document.id)
      await loadDocuments()
    } catch (err: unknown) {
      setDetailError(err instanceof Error ? err.message : 'Unable to record decision.')
    } finally {
      setDeciding(false)
    }
  }

  const handleSearch = async (ev: React.FormEvent) => {
    ev.preventDefault()
    if (!session?.access_token || !activeCompanyId || !searchQuery.trim()) return
    setSearching(true)
    setSearchError(null)
    try {
      const resp = await searchHistoricalKnowledgeBase(
        session.access_token,
        activeCompanyId,
        {
          query: searchQuery.trim(),
          use_semantic: useSemantic,
          date_from: searchDateFrom || null,
          date_to: searchDateTo || null,
          chunk_types: searchCategory ? [searchCategory] : null,
          review_statuses: searchReviewOnly === 'approved' ? ['approved'] : null,
          limit: 20,
        },
      )
      setSearchResult(resp)
    } catch (err: unknown) {
      setSearchError(err instanceof Error ? err.message : 'Search failed.')
    } finally {
      setSearching(false)
    }
  }

  const totalPages = Math.max(1, Math.ceil(totalDocs / pageSize))

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-[#192943]">
              Historical Knowledge Base
            </h1>
            <p className="text-sm text-[#566982] mt-0.5">
              Upload, extract, review, and search past PDF/DOCX contractor quotations inside your isolated company workspace.
            </p>
          </div>
          <div className="inline-flex rounded-lg border border-[#DFE6EF] bg-white p-1">
            <button
              type="button"
              onClick={() => setActiveTab('library')}
              className={`px-3 py-1.5 text-sm font-medium rounded-md cursor-pointer ${
                activeTab === 'library'
                  ? 'bg-[#225BDC] text-white'
                  : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              Document Library
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('search')}
              className={`px-3 py-1.5 text-sm font-medium rounded-md cursor-pointer ${
                activeTab === 'search'
                  ? 'bg-[#225BDC] text-white'
                  : 'text-slate-700 hover:bg-slate-100'
              }`}
            >
              Hybrid Search
            </button>
          </div>
        </div>

        {actionBanner && <Alert variant="success">{actionBanner}</Alert>}
        {docsError && <Alert variant="error">{docsError}</Alert>}

        {activeTab === 'library' && (
          <div className="space-y-6">
            {canManageCompany && (
              <Card className="p-5 space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold text-[#192943]">
                      Bulk Historical Quotation Upload (PDF / DOCX)
                    </h2>
                    <p className="text-xs text-[#566982] mt-0.5">
                      Uploaded documents remain stored as historical reference files only and never alter live quotation ledgers.
                    </p>
                  </div>
                </div>

                <div
                  onDragOver={(e) => {
                    e.preventDefault()
                    setDragActive(true)
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={(e) => {
                    e.preventDefault()
                    setDragActive(false)
                    const dropped = Array.from(e.dataTransfer.files || [])
                    if (dropped.length) setSelectedFiles(dropped)
                  }}
                  className={`rounded-xl border-2 border-dashed p-5 text-center transition-colors ${
                    dragActive
                      ? 'border-amber-500 bg-amber-50/60'
                      : 'border-slate-300 bg-[#F5F7FB]/70'
                  }`}
                >
                  <p className="text-sm font-medium text-slate-800">
                    Drag &amp; drop historical PDF or DOCX files here, or browse files
                  </p>
                  <p className="text-xs text-[#566982] mt-1">
                    SHA-256 duplicates within your company are skipped automatically.
                  </p>
                  <input
                    ref={fileInputRef}
                    type="file"
                    aria-label="Select historical PDF or DOCX files"
                    multiple
                    accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    onChange={(e) => setSelectedFiles(Array.from(e.target.files || []))}
                    className="mt-3 block mx-auto text-xs text-slate-700"
                  />
                  {selectedFiles.length > 0 && (
                    <p className="text-xs font-medium text-slate-800 mt-2">
                      {selectedFiles.length} file(s) ready: {selectedFiles.map((f) => f.name).join(', ')}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-4">
                  <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={externalAiAuthorized}
                      onChange={(e) => setExternalAiAuthorized(e.target.checked)}
                      className="h-4 w-4 rounded border-slate-300 text-[#192943]"
                    />
                    Authorize redacted external AI extraction &amp; semantic embeddings (PII scrubbed before sending)
                  </label>
                  <Button
                    type="button"
                    disabled={selectedFiles.length === 0 || uploading}
                    loading={uploading}
                    onClick={() => void handleBulkUpload()}
                  >
                    {uploading ? `Uploading (${uploadPct}%)...` : 'Upload & Queue Processing'}
                  </Button>
                </div>

                {uploading && (
                  <div className="w-full h-2 rounded-full bg-slate-200 overflow-hidden">
                    <div
                      className="h-full bg-amber-600 transition-all"
                      style={{ width: `${uploadPct}%` }}
                    />
                  </div>
                )}

                {uploadError && <Alert variant="error">{uploadError}</Alert>}
                {uploadResult && (
                  <Alert variant="info" title="Upload batch summary">
                    Uploaded: {uploadResult.uploaded_count} · Duplicates: {uploadResult.duplicate_count} · Rejected:{' '}
                    {uploadResult.rejected_count}
                    <ul className="mt-1 list-disc list-inside text-xs">
                      {uploadResult.results.map((r) => (
                        <li key={`${r.filename}-${r.status}`}>
                          {r.filename}: <strong>{r.status}</strong>
                          {r.detail ? ` — ${r.detail}` : ''}
                        </li>
                      ))}
                    </ul>
                  </Alert>
                )}
              </Card>
            )}

            <Card className="p-5 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <Input
                  id="kb_search_filter"
                  label="Filter documents"
                  placeholder="Title, filename, or ref..."
                  value={searchFilter}
                  onChange={(e) => {
                    setSearchFilter(e.target.value)
                    setPage(1)
                  }}
                />
                <div>
                  <label htmlFor="kb_proc_filter" className="block text-xs font-medium text-slate-700 mb-1">
                    Processing status
                  </label>
                  <select
                    id="kb_proc_filter"
                    value={procFilter}
                    onChange={(e) => {
                      setProcFilter(e.target.value)
                      setPage(1)
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
                  >
                    <option value="">All statuses</option>
                    <option value="queued">Queued</option>
                    <option value="processing">Processing</option>
                    <option value="completed">Completed</option>
                    <option value="failed">Failed</option>
                    <option value="cancelled">Cancelled</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="kb_review_filter" className="block text-xs font-medium text-slate-700 mb-1">
                    Review status
                  </label>
                  <select
                    id="kb_review_filter"
                    value={reviewFilter}
                    onChange={(e) => {
                      setReviewFilter(e.target.value)
                      setPage(1)
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
                  >
                    <option value="">All reviews</option>
                    <option value="unreviewed">Unreviewed</option>
                    <option value="needs_correction">Needs correction</option>
                    <option value="approved">Approved</option>
                    <option value="rejected">Rejected</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="kb_archive_filter" className="block text-xs font-medium text-slate-700 mb-1">
                    Archive scope
                  </label>
                  <select
                    id="kb_archive_filter"
                    value={archiveFilter}
                    onChange={(e) => {
                      setArchiveFilter(e.target.value as 'active' | 'archived' | 'all')
                      setPage(1)
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
                  >
                    <option value="active">Active</option>
                    <option value="archived">Archived</option>
                    <option value="all">All</option>
                  </select>
                </div>
              </div>

              {loadingDocs ? (
                <p role="status" className="text-sm text-[#566982] py-4">
                  Loading historical documents...
                </p>
              ) : documents.length === 0 ? (
                <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-6 text-center text-sm text-[#566982]">
                  No historical quotation documents match the current filters.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-sm">
                    <thead className="bg-[#F5F7FB] text-left text-xs font-semibold text-[#566982]">
                      <tr>
                        <th className="px-3 py-2">Document</th>
                        <th className="px-3 py-2">Processing</th>
                        <th className="px-3 py-2">Extraction</th>
                        <th className="px-3 py-2">Review</th>
                        <th className="px-3 py-2">Indexing</th>
                        <th className="px-3 py-2 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {documents.map((doc) => (
                        <tr key={doc.id} className="hover:bg-[#F5F7FB]/80">
                          <td className="px-3 py-2.5">
                            <button
                              type="button"
                              onClick={() => void openDocumentDetail(doc.id)}
                              className="font-medium text-[#192943] hover:text-amber-700 text-left cursor-pointer"
                            >
                              {doc.title}
                            </button>
                            <p className="text-xs text-[#566982]">
                              {doc.file_extension.toUpperCase()} · {(doc.file_size_bytes / 1024).toFixed(1)} KB
                              {doc.document_date ? ` · ${doc.document_date}` : ''}
                            </p>
                            {doc.last_error_message && (
                              <p className="text-xs text-rose-700 mt-0.5">{doc.last_error_message}</p>
                            )}
                          </td>
                          <td className="px-3 py-2.5">
                            <StatusBadge value={doc.processing_status} />
                          </td>
                          <td className="px-3 py-2.5">
                            <StatusBadge value={doc.extraction_status} />
                          </td>
                          <td className="px-3 py-2.5">
                            <StatusBadge value={doc.review_status} />
                          </td>
                          <td className="px-3 py-2.5">
                            <StatusBadge value={doc.indexing_status} />
                          </td>
                          <td className="px-3 py-2.5 text-right space-x-2 whitespace-nowrap">
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => void openDocumentDetail(doc.id)}
                            >
                              Inspect
                            </Button>
                            {canManageCompany &&
                              (doc.processing_status === 'queued' || doc.processing_status === 'processing') && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  onClick={() => void handleCancel(doc.id)}
                                >
                                  Cancel
                                </Button>
                              )}
                            {canManageCompany &&
                              doc.extraction_status === 'completed' &&
                              doc.indexing_status === 'pending' &&
                              (doc.processing_status === 'failed' ||
                                doc.processing_status === 'cancelled' ||
                                doc.processing_status === 'completed') && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  onClick={() => void handleRetry(doc.id, 'indexing_only')}
                                >
                                  Re-index
                                </Button>
                              )}
                            {canManageCompany &&
                              (doc.processing_status === 'failed' ||
                                doc.processing_status === 'cancelled' ||
                                doc.processing_status === 'completed') && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  onClick={() => void handleRetry(doc.id, 'full_pipeline')}
                                >
                                  Reprocess
                                </Button>
                              )}
                            {canManageCompany && (
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={() => void handleArchiveToggle(doc)}
                              >
                                {doc.is_active ? 'Archive' : 'Restore'}
                              </Button>
                            )}
                            {canManageCompany &&
                              (deleteConfirmId === doc.id ? (
                                <Button
                                  type="button"
                                  size="sm"
                                  onClick={() => void handlePermanentDelete(doc.id)}
                                >
                                  Confirm Delete
                                </Button>
                              ) : (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setDeleteConfirmId(doc.id)}
                                >
                                  Delete
                                </Button>
                              ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="flex items-center justify-between text-xs text-[#566982] pt-2">
                <span>
                  Page {page} of {totalPages} ({totalDocs} total)
                </span>
                <div className="space-x-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </Card>

            {selectedDocId && (
              <Card className="p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#DFE6EF] pb-3">
                  <div>
                    <h2 className="text-lg font-semibold text-[#192943]">
                      {detail?.document.title ?? 'Extraction Review'}
                    </h2>
                    {detail && (
                      <p className="text-xs text-[#566982]">
                        Chunks indexed: {detail.chunk_count} · Review:{' '}
                        <strong>{detail.document.review_status}</strong> · Method:{' '}
                        {detail.extraction?.extraction_method ?? 'pending'}
                      </p>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={!detail || loadingDetail}
                      loading={loadingPreview}
                      onClick={() => void handleLoadOriginalPreview()}
                    >
                      Load Original Document
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setSelectedDocId(null)
                        setDetail(null)
                        clearPreviewUrl()
                      }}
                    >
                      Close
                    </Button>
                  </div>
                </div>

                {detailError && <Alert variant="error">{detailError}</Alert>}
                {loadingDetail && (
                  <p role="status" className="text-sm text-[#566982]">
                    Loading extraction details...
                  </p>
                )}

                {previewUrl && (
                  <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3 space-y-2">
                    {previewMime === 'application/pdf' ? (
                      <iframe
                        title="Original Historical Quotation Preview"
                        src={previewUrl}
                        className="w-full h-96 rounded border border-[#DFE6EF] bg-white"
                      />
                    ) : (
                      <div className="flex items-center justify-between text-sm text-slate-700">
                        <span>Word document loaded securely into browser memory.</span>
                        <a
                          href={previewUrl}
                          download={detail?.document.safe_filename ?? 'historical.docx'}
                          className="font-medium text-amber-700 underline"
                        >
                          Download DOCX
                        </a>
                      </div>
                    )}
                  </div>
                )}

                {detail && (
                  <div className="space-y-4">
                    {detail.extraction?.financial_inconsistency_flagged && (
                      <Alert variant="warning" title="Financial Inconsistency Flagged">
                        {detail.extraction.financial_inconsistency_details}
                      </Alert>
                    )}
                    {(detail.extraction?.extraction_warnings?.length ?? 0) > 0 && (
                      <Alert variant="info" title="Extraction Warnings">
                        <ul className="list-disc list-inside text-xs">
                          {detail.extraction!.extraction_warnings.map((w) => (
                            <li key={w}>{w}</li>
                          ))}
                        </ul>
                      </Alert>
                    )}

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                      <Input
                        id="rev_ref_no"
                        label="Quotation Reference"
                        disabled={!canEditReview}
                        value={editRefNo}
                        onChange={(e) => setEditRefNo(e.target.value)}
                      />
                      <Input
                        id="rev_doc_date"
                        label="Quotation Date (YYYY-MM-DD)"
                        disabled={!canEditReview}
                        value={editDocDate}
                        onChange={(e) => setEditDocDate(e.target.value)}
                      />
                      <Input
                        id="rev_currency"
                        label="Currency"
                        disabled={!canEditReview}
                        value={editCurrency}
                        onChange={(e) => setEditCurrency(e.target.value)}
                      />
                      <Input
                        id="rev_quoted_total"
                        label="Quoted Total"
                        disabled={!canEditReview}
                        value={editQuotedTotal}
                        onChange={(e) => setEditQuotedTotal(e.target.value)}
                      />
                      <Input
                        id="rev_tax_rate"
                        label="Tax / GST Rate (%)"
                        disabled={!canEditReview}
                        value={editTaxRate}
                        onChange={(e) => setEditTaxRate(e.target.value)}
                      />
                      <Input
                        id="rev_payment_terms"
                        label="Payment Terms"
                        disabled={!canEditReview}
                        value={editPaymentTerms}
                        onChange={(e) => setEditPaymentTerms(e.target.value)}
                      />
                    </div>

                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-slate-200 text-xs">
                        <thead className="bg-[#F5F7FB] text-left font-semibold text-[#566982]">
                          <tr>
                            <th className="px-2 py-2">Category</th>
                            <th className="px-2 py-2">Description</th>
                            <th className="px-2 py-2">Qty</th>
                            <th className="px-2 py-2">Unit</th>
                            <th className="px-2 py-2">Rate</th>
                            <th className="px-2 py-2">Amount</th>
                            <th className="px-2 py-2">Provenance / Locator</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {editItems.map((it, idx) => (
                            <tr key={`${it.id ?? 'new'}-${idx}`}>
                              <td className="px-2 py-1.5">
                                <select
                                  aria-label={`Item ${idx + 1} category`}
                                  disabled={!canEditReview}
                                  value={it.item_category}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      item_category: e.target.value as HistoricalItemCategory,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="rounded border border-slate-300 px-1.5 py-1"
                                >
                                  <option value="material">Material</option>
                                  <option value="labour_service">Labour/Service</option>
                                  <option value="other">Other</option>
                                </select>
                              </td>
                              <td className="px-2 py-1.5 min-w-[220px]">
                                <input
                                  aria-label={`Item ${idx + 1} description`}
                                  disabled={!canEditReview}
                                  value={it.description}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      description: e.target.value,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="w-full rounded border border-slate-300 px-2 py-1"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  aria-label={`Item ${idx + 1} quantity`}
                                  disabled={!canEditReview}
                                  value={it.quantity_normalized}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      quantity_normalized: e.target.value,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="w-20 rounded border border-slate-300 px-2 py-1"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  aria-label={`Item ${idx + 1} unit`}
                                  disabled={!canEditReview}
                                  value={it.unit_normalized}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      unit_normalized: e.target.value,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="w-20 rounded border border-slate-300 px-2 py-1"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  aria-label={`Item ${idx + 1} rate`}
                                  disabled={!canEditReview}
                                  value={it.unit_rate_normalized}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      unit_rate_normalized: e.target.value,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="w-24 rounded border border-slate-300 px-2 py-1"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  aria-label={`Item ${idx + 1} amount`}
                                  disabled={!canEditReview}
                                  value={it.line_amount_normalized}
                                  onChange={(e) => {
                                    const next = [...editItems]
                                    next[idx] = {
                                      ...next[idx],
                                      line_amount_normalized: e.target.value,
                                      is_edited: true,
                                    }
                                    setEditItems(next)
                                  }}
                                  className="w-24 rounded border border-slate-300 px-2 py-1"
                                />
                              </td>
                              <td className="px-2 py-1.5 text-[#566982]">
                                <span className="font-medium capitalize">
                                  {(it.is_edited ? 'human_corrected' : it.provenance).replace('_', ' ')}
                                </span>
                                {it.source_locator && <p className="text-[11px]">{it.source_locator}</p>}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="flex flex-wrap items-end justify-between gap-3 pt-2">
                      <div className="flex-1 min-w-[240px]">
                        <Input
                          id="rev_notes"
                          label="Review notes"
                          disabled={!canEditReview}
                          value={editReviewNotes}
                          onChange={(e) => setEditReviewNotes(e.target.value)}
                        />
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {canEditReview && detail.document.extraction_status === 'completed' && (
                          <Button
                            type="button"
                            variant="outline"
                            loading={savingReview}
                            onClick={() => void handleSaveReview()}
                          >
                            Save Review Edits
                          </Button>
                        )}
                        {canManageCompany && detail.document.extraction_status === 'completed' && (
                          <>
                            <Button
                              type="button"
                              variant="outline"
                              loading={deciding}
                              onClick={() => void handleDecision('rejected')}
                            >
                              Reject Extraction
                            </Button>
                            <Button
                              type="button"
                              loading={deciding}
                              onClick={() => void handleDecision('approved')}
                            >
                              Approve Extraction
                            </Button>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </Card>
            )}
          </div>
        )}

        {activeTab === 'search' && (
          <div className="space-y-5">
            <Card className="p-5">
              <form onSubmit={handleSearch} className="space-y-4">
                <div className="flex flex-wrap gap-3 items-end">
                  <div className="flex-1 min-w-[260px]">
                    <Input
                      id="kb_hybrid_query"
                      label="Search historical items, specs, or labour scope"
                      placeholder="e.g. 4 core 16 sq mm armoured cable, 32A MCB installation..."
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                    />
                  </div>
                  <Button type="submit" loading={searching}>
                    Search Knowledge Base
                  </Button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
                  <Input
                    id="kb_date_from"
                    type="date"
                    label="Date from"
                    value={searchDateFrom}
                    onChange={(e) => setSearchDateFrom(e.target.value)}
                  />
                  <Input
                    id="kb_date_to"
                    type="date"
                    label="Date to"
                    value={searchDateTo}
                    onChange={(e) => setSearchDateTo(e.target.value)}
                  />
                  <div>
                    <label htmlFor="kb_chunk_cat" className="block text-xs font-medium text-slate-700 mb-1">
                      Item type
                    </label>
                    <select
                      id="kb_chunk_cat"
                      value={searchCategory}
                      onChange={(e) => setSearchCategory(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                    >
                      <option value="">All sections &amp; items</option>
                      <option value="material_item">Materials only</option>
                      <option value="labour_service_item">Labour &amp; Services only</option>
                      <option value="commercial_terms">Commercial terms</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="kb_rev_scope" className="block text-xs font-medium text-slate-700 mb-1">
                      Review trust filter
                    </label>
                    <select
                      id="kb_rev_scope"
                      value={searchReviewOnly}
                      onChange={(e) => setSearchReviewOnly(e.target.value as 'all' | 'approved')}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                    >
                      <option value="all">Include unreviewed (labeled)</option>
                      <option value="approved">Approved trusted evidence only</option>
                    </select>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs text-slate-700 pb-2">
                    <input
                      type="checkbox"
                      checked={useSemantic}
                      onChange={(e) => setUseSemantic(e.target.checked)}
                      className="h-4 w-4 rounded border-slate-300"
                    />
                    Enable semantic vector retrieval
                  </label>
                </div>
              </form>
            </Card>

            {searchError && <Alert variant="error">{searchError}</Alert>}
            {searchResult?.semantic_notice && (
              <Alert variant="info">{searchResult.semantic_notice}</Alert>
            )}

            {searchResult && (
              <Card className="p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#566982]">
                  <span>
                    Found <strong>{searchResult.total}</strong> match(es)
                    {searchResult.exact_terms.length > 0 &&
                      ` · Preserved specs: ${searchResult.exact_terms.join(', ')}`}
                  </span>
                  <span>Config: {searchResult.embedding_config_version}</span>
                </div>

                {searchResult.results.length === 0 ? (
                  <p className="text-sm text-[#566982] py-4">
                    No matching historical quotation records found.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {searchResult.results.map((hit) => (
                      <div
                        key={hit.chunk_id}
                        className="rounded-lg border border-[#DFE6EF] p-3.5 space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold text-sm text-[#192943]">
                              {hit.document_title}
                            </span>
                            <StatusBadge value={hit.review_status} />
                            {hit.unreviewed_warning && (
                              <span className="text-[11px] font-medium text-amber-800 bg-amber-50 border border-amber-200 rounded px-2 py-0.5">
                                {hit.unreviewed_warning}
                              </span>
                            )}
                          </div>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              setActiveTab('library')
                              void openDocumentDetail(hit.document_id)
                            }}
                          >
                            Inspect Source
                          </Button>
                        </div>
                        <p className="text-sm text-slate-800">{hit.normalized_content}</p>
                        <div className="flex flex-wrap items-center gap-3 text-xs text-[#566982]">
                          <span>Locator: {hit.source_locator}</span>
                          <span>Date: {hit.document_date ?? 'Unknown'}</span>
                          <span>Currency: {hit.currency_code}</span>
                          <span>Signals: {hit.matched_signals.join(', ') || 'hybrid'}</span>
                          <span>RRF: {hit.rrf_score.toFixed(4)}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            )}
          </div>
        )}
      </div>
    </DashboardLayout>
  )
}
