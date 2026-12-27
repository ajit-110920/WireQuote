import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { QuotationDocumentPreviewModal } from '@/components/quotations/QuotationDocumentPreviewModal'
import { QuotationDuplicateModal } from '@/components/quotations/QuotationDuplicateModal'
import { QuotationNumberingModal } from '@/components/quotations/QuotationNumberingModal'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  ApiError,
  archiveQuotation,
  downloadQuotationDocx,
  downloadQuotationPdf,
  fetchCustomers,
  fetchQuotationNumbering,
  fetchQuotations,
  restoreQuotation,
} from '@/lib/api'
import type { CustomerResponse } from '@/types/customer'
import type {
  QuotationNumberConfigResponse,
  QuotationSortField,
  QuotationStatus,
  QuotationStatusFilter,
  QuotationSummaryResponse,
  SortDirection,
} from '@/types/quotation'

const PAGE_SIZE = 10

function formatMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  return `${currencyCode} ${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function QuotationsWorkspace({
  accessToken,
  companyId,
  companyName,
  activeRole,
}: {
  accessToken: string
  companyId: string
  companyName: string
  activeRole: string
}) {
  const navigate = useNavigate()
  const canEdit =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'
  const canArchiveOrConfigure = activeRole === 'owner' || activeRole === 'admin'

  const [quotations, setQuotations] = useState<QuotationSummaryResponse[]>([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(1)
  const [page, setPage] = useState(1)

  const [searchInput, setSearchInput] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<QuotationStatusFilter>('active')
  const [quoteStatusFilter, setQuoteStatusFilter] = useState<QuotationStatus | ''>('')
  const [customerFilter, setCustomerFilter] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [revisionScope, setRevisionScope] = useState<'all' | 'latest_only'>('all')
  const [sortBy, setSortBy] = useState<QuotationSortField>('quotation_date')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [customers, setCustomers] = useState<CustomerResponse[]>([])

  const [loadedKey, setLoadedKey] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [numberingConfig, setNumberingConfig] =
    useState<QuotationNumberConfigResponse | null>(null)
  const [numberingModalOpen, setNumberingModalOpen] = useState(false)
  const [archiveTarget, setArchiveTarget] =
    useState<QuotationSummaryResponse | null>(null)
  const [previewTarget, setPreviewTarget] =
    useState<QuotationSummaryResponse | null>(null)
  const [duplicateTarget, setDuplicateTarget] =
    useState<QuotationSummaryResponse | null>(null)
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null)
  const [mutatingId, setMutatingId] = useState<string | null>(null)
  const [reloadNonce, setReloadNonce] = useState(0)

  const requestKey = `${companyId}:${page}:${searchQuery}:${statusFilter}:${quoteStatusFilter}:${customerFilter}:${dateFrom}:${dateTo}:${revisionScope}:${sortBy}:${sortDir}:${reloadNonce}`
  const loading = loadedKey !== requestKey

  useEffect(() => {
    const controller = new AbortController()
    fetchCustomers(
      accessToken,
      companyId,
      { page: 1, pageSize: 100, status: 'active', sortBy: 'name', sortDir: 'asc' },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) setCustomers(res.items)
      })
      .catch(() => {
        // Customer filter lookup stays optional
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setPage(1)
      setSearchQuery(searchInput.trim())
    }, 250)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      fetchQuotations(
        accessToken,
        companyId,
        {
          page,
          page_size: PAGE_SIZE,
          search: searchQuery || undefined,
          status: statusFilter,
          quote_status: quoteStatusFilter,
          customer_id: customerFilter || undefined,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          revision_scope: revisionScope,
          sort_by: sortBy,
          sort_dir: sortDir,
        },
        controller.signal,
      ),
      fetchQuotationNumbering(accessToken, companyId, controller.signal),
    ])
      .then(([listRes, numRes]) => {
        if (controller.signal.aborted) return
        setQuotations(listRes.items)
        setTotal(listRes.total)
        setTotalPages(listRes.total_pages)
        setNumberingConfig(numRes)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof ApiError ? err.message : 'Unable to load quotations.')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoadedKey(requestKey)
        }
      })
    return () => controller.abort()
  }, [
    accessToken,
    companyId,
    page,
    searchQuery,
    statusFilter,
    quoteStatusFilter,
    customerFilter,
    dateFrom,
    dateTo,
    revisionScope,
    sortBy,
    sortDir,
    requestKey,
  ])

  const handleConfirmArchive = async () => {
    if (!archiveTarget) return
    setMutatingId(archiveTarget.id)
    setError(null)
    try {
      const updated = await archiveQuotation(
        accessToken,
        companyId,
        archiveTarget.id,
      )
      setNotice(`Archived quotation ${updated.quotation_number}.`)
      setArchiveTarget(null)
      setReloadNonce((n) => n + 1)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError ? err.message : 'Failed to archive quotation.',
      )
    } finally {
      setMutatingId(null)
    }
  }

  const handleRestore = async (quote: QuotationSummaryResponse) => {
    setMutatingId(quote.id)
    setError(null)
    try {
      const updated = await restoreQuotation(accessToken, companyId, quote.id)
      setNotice(`Restored quotation ${updated.quotation_number}.`)
      setReloadNonce((n) => n + 1)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError ? err.message : 'Failed to restore quotation.',
      )
    } finally {
      setMutatingId(null)
    }
  }

  const handleDownloadRowDocument = async (
    quote: QuotationSummaryResponse,
    format: 'pdf' | 'docx',
  ) => {
    const actionKey = `${quote.id}:${format}`
    setDownloadingKey(actionKey)
    setError(null)
    try {
      if (format === 'pdf') {
        await downloadQuotationPdf(
          accessToken,
          companyId,
          quote.id,
          quote.quotation_number,
          quote.is_finalized ? null : (quote.template_id ?? null),
        )
      } else {
        await downloadQuotationDocx(
          accessToken,
          companyId,
          quote.id,
          quote.quotation_number,
          quote.is_finalized ? null : (quote.template_id ?? null),
        )
      }
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : `Failed to download quotation ${format.toUpperCase()}.`,
      )
    } finally {
      setDownloadingKey(null)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-amber-700">
            Quotation Engine
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-[#192943]">
            Quotations — {companyName}
          </h1>
          <p className="text-sm text-[#566982] mt-1">
            Create sectioned electrical quotations with customer snapshots, GST breakdown, and atomic quote numbering.
            {numberingConfig && (
              <span className="ml-2 inline-flex items-center rounded-md border border-[#DFE6EF] bg-[#F5F7FB] px-2 py-0.5 text-xs font-mono text-slate-700">
                Next: {numberingConfig.next_number_preview}
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => navigate('/settings/document-templates')}
          >
            Document Templates
          </Button>
          {canArchiveOrConfigure && numberingConfig && (
            <Button
              type="button"
              variant="outline"
              onClick={() => setNumberingModalOpen(true)}
            >
              Numbering Settings
            </Button>
          )}
          {canEdit && (
            <>
              <Button
                type="button"
                variant="outline"
                onClick={() => navigate('/quotations/ai')}
              >
                Create with AI
              </Button>
              <Button type="button" onClick={() => navigate('/quotations/new')}>
                New Quotation
              </Button>
            </>
          )}
        </div>
      </div>

      {!canEdit && (
        <Alert variant="info" title="Read-only access">
          Your role (<strong>{activeRole}</strong>) has read-only access to quotations. Internal notes are hidden.
        </Alert>
      )}

      {notice && <Alert variant="success">{notice}</Alert>}
      {error && <Alert variant="error">{error}</Alert>}

      <Card className="p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-1 min-w-[220px] max-w-md items-center gap-2">
            <input
              type="search"
              aria-label="Search quotations"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search quote #, title, project, or customer..."
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter quotation status"
              value={statusFilter}
              onChange={(e) => {
                setPage(1)
                setStatusFilter(e.target.value as QuotationStatusFilter)
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
            >
              <option value="active">Active</option>
              <option value="archived">Archived</option>
              <option value="all">All</option>
            </select>

            <select
              aria-label="Filter lifecycle stage"
              value={quoteStatusFilter}
              onChange={(e) => {
                setPage(1)
                setQuoteStatusFilter(e.target.value as QuotationStatus | '')
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
            >
              <option value="">All Lifecycle Stages</option>
              <option value="draft">Draft</option>
              <option value="sent">Sent</option>
              <option value="accepted">Accepted</option>
              <option value="rejected">Rejected</option>
              <option value="expired">Expired</option>
              <option value="superseded">Superseded</option>
            </select>

            {customers.length > 0 && (
              <select
                aria-label="Filter by customer"
                value={customerFilter}
                onChange={(e) => {
                  setPage(1)
                  setCustomerFilter(e.target.value)
                }}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] max-w-[190px]"
              >
                <option value="">All Customers</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.business_name ? `${c.name} (${c.business_name})` : c.name}
                  </option>
                ))}
              </select>
            )}

            <select
              aria-label="Filter revisions"
              value={revisionScope}
              onChange={(e) => {
                setPage(1)
                setRevisionScope(e.target.value as 'all' | 'latest_only')
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
            >
              <option value="all">All Revisions</option>
              <option value="latest_only">Latest Revision Only</option>
            </select>

            <input
              type="date"
              aria-label="Quote date from"
              value={dateFrom}
              onChange={(e) => {
                setPage(1)
                setDateFrom(e.target.value)
              }}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-[#192943]"
            />
            <input
              type="date"
              aria-label="Quote date to"
              value={dateTo}
              onChange={(e) => {
                setPage(1)
                setDateTo(e.target.value)
              }}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-[#192943]"
            />

            <select
              aria-label="Sort quotations"
              value={`${sortBy}:${sortDir}`}
              onChange={(e) => {
                const [field, dir] = e.target.value.split(':') as [
                  QuotationSortField,
                  SortDirection,
                ]
                setPage(1)
                setSortBy(field)
                setSortDir(dir)
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943]"
            >
              <option value="quotation_date:desc">Quote Date (Newest)</option>
              <option value="quotation_date:asc">Quote Date (Oldest)</option>
              <option value="quotation_number:desc">Quote Number (Z-A)</option>
              <option value="quotation_number:asc">Quote Number (A-Z)</option>
              <option value="grand_total:desc">Grand Total (High-Low)</option>
              <option value="grand_total:asc">Grand Total (Low-High)</option>
              <option value="outstanding_balance:desc">Outstanding Balance (High-Low)</option>
              <option value="outstanding_balance:asc">Outstanding Balance (Low-High)</option>
            </select>
          </div>
        </div>

        {loading && quotations.length === 0 ? (
          <div className="py-12 text-center text-sm text-[#566982]" role="status">
            Loading quotations...
          </div>
        ) : quotations.length === 0 ? (
          <div className="py-12 text-center space-y-3">
            <p className="text-sm text-[#566982]">
              {searchQuery
                ? 'No quotations matched your search filter.'
                : 'No quotations yet for this company.'}
            </p>
            {canEdit && !searchQuery && (
              <Button type="button" onClick={() => navigate('/quotations/new')}>
                Create First Draft Quotation
              </Button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-[#F5F7FB] text-left text-xs font-semibold uppercase tracking-wide text-[#566982]">
                <tr>
                  <th className="px-3 py-2.5">Quote #</th>
                  <th className="px-3 py-2.5">Title & Project</th>
                  <th className="px-3 py-2.5">Customer</th>
                  <th className="px-3 py-2.5">Date</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5 text-right">Total &amp; Balance</th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {quotations.map((quote) => (
                  <tr key={quote.id} className="hover:bg-[#F5F7FB]/70">
                    <td className="px-3 py-3 font-mono text-xs font-semibold text-[#192943] whitespace-nowrap">
                      <Link
                        to={`/quotations/${quote.id}`}
                        className="text-amber-800 hover:underline"
                      >
                        {quote.quotation_number}
                      </Link>
                      <span className="ml-1.5 text-[11px] font-normal text-[#566982]">
                        v{quote.version}
                      </span>
                    </td>
                    <td className="px-3 py-3">
                      <div className="font-medium text-[#192943]">{quote.title}</div>
                      {quote.project_name && (
                        <div className="text-xs text-[#566982]">{quote.project_name}</div>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <div className="text-[#192943]">{quote.customer_name_snapshot}</div>
                      {quote.customer_business_name_snapshot && (
                        <div className="text-xs text-[#566982]">
                          {quote.customer_business_name_snapshot}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3 text-xs text-slate-700 whitespace-nowrap">
                      <div>{quote.quotation_date}</div>
                      {quote.validity_date && (
                        <div className="text-[#566982]">Valid: {quote.validity_date}</div>
                      )}
                    </td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${
                          quote.is_active
                            ? quote.status === 'accepted'
                              ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                              : quote.status === 'sent'
                                ? 'bg-sky-50 text-sky-800 border border-sky-200'
                                : quote.status === 'rejected'
                                  ? 'bg-rose-50 text-rose-800 border border-rose-200'
                                  : quote.status === 'superseded' || quote.status === 'expired'
                                    ? 'bg-slate-100 text-[#566982] border border-slate-300'
                                    : 'bg-amber-50 text-amber-800 border border-amber-200'
                            : 'bg-slate-100 text-[#566982] border border-[#DFE6EF]'
                        }`}
                      >
                        {quote.is_active ? quote.status : 'archived'}
                      </span>
                      {quote.revision_number > 1 && (
                        <span className="ml-1 inline-flex rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-[#566982]">
                          R{quote.revision_number}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      <div className="font-semibold text-[#192943]">
                        {formatMoney(quote.grand_total, quote.currency_code)}
                      </div>
                      {Number(quote.total_received || 0) > 0 && (
                        <div className="text-[11px] text-emerald-700">
                          Rec: {formatMoney(quote.total_received, quote.currency_code)} • Bal:{' '}
                          {formatMoney(quote.outstanding_balance, quote.currency_code)}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setPreviewTarget(quote)}
                        >
                          Preview
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          loading={downloadingKey === `${quote.id}:pdf`}
                          disabled={downloadingKey !== null}
                          onClick={() => void handleDownloadRowDocument(quote, 'pdf')}
                        >
                          PDF
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          loading={downloadingKey === `${quote.id}:docx`}
                          disabled={downloadingKey !== null}
                          onClick={() => void handleDownloadRowDocument(quote, 'docx')}
                        >
                          Word
                        </Button>
                        {canEdit && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setDuplicateTarget(quote)}
                          >
                            Duplicate
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => navigate(`/quotations/${quote.id}`)}
                        >
                          {canEdit && quote.is_active && quote.status === 'draft' && !quote.is_finalized
                            ? 'Edit Draft'
                            : 'View'}
                        </Button>
                        {canArchiveOrConfigure && quote.is_active && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={mutatingId === quote.id}
                            onClick={() => setArchiveTarget(quote)}
                          >
                            Archive
                          </Button>
                        )}
                        {canArchiveOrConfigure && !quote.is_active && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={mutatingId === quote.id}
                            onClick={() => void handleRestore(quote)}
                          >
                            Restore
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs text-[#566982]">
          <span>
            Showing page {page} of {totalPages} ({total} total)
          </span>
          <div className="flex items-center gap-2">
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
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              Next
            </Button>
          </div>
        </div>
      </Card>

      {numberingModalOpen && numberingConfig && (
        <QuotationNumberingModal
          accessToken={accessToken}
          companyId={companyId}
          config={numberingConfig}
          canManage={canArchiveOrConfigure}
          onClose={() => setNumberingModalOpen(false)}
          onSaved={(updated) => {
            setNumberingConfig(updated)
            setNumberingModalOpen(false)
            setNotice(
              `Numbering updated. Next quote preview: ${updated.next_number_preview}`,
            )
          }}
        />
      )}

      {previewTarget && (
        <QuotationDocumentPreviewModal
          accessToken={accessToken}
          companyId={companyId}
          quotationId={previewTarget.id}
          quotationNumber={previewTarget.quotation_number}
          initialTemplateId={previewTarget.template_id ?? null}
          expectedVersion={previewTarget.version}
          canAssignTemplate={
            canEdit &&
            previewTarget.is_active &&
            previewTarget.status === 'draft' &&
            !previewTarget.is_finalized
          }
          isFinalized={previewTarget.is_finalized}
          onClose={() => setPreviewTarget(null)}
          onTemplateAssigned={(tplId, nextVersion) => {
            setPreviewTarget((prev) =>
              prev
                ? {
                    ...prev,
                    template_id: tplId,
                    version: nextVersion ?? prev.version,
                  }
                : prev,
            )
            setReloadNonce((n) => n + 1)
          }}
        />
      )}

      {duplicateTarget && (
        <QuotationDuplicateModal
          accessToken={accessToken}
          companyId={companyId}
          sourceQuote={duplicateTarget}
          onClose={() => setDuplicateTarget(null)}
          onDuplicated={(created) => {
            setDuplicateTarget(null)
            navigate(`/quotations/${created.id}`, {
              state: {
                notice: `Duplicated ${duplicateTarget.quotation_number} into new draft ${created.quotation_number}.`,
              },
            })
          }}
        />
      )}

      {archiveTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="archive-quote-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#225BDC]/45 p-4"
        >
          <Card className="w-full max-w-md p-6 space-y-4 bg-white">
            <h2 id="archive-quote-title" className="text-lg font-semibold text-[#192943]">
              Archive quotation?
            </h2>
            <p className="text-sm text-[#566982]">
              Quotation <strong>{archiveTarget.quotation_number}</strong> ({archiveTarget.title}) will be moved to Archived. Its assigned number remains preserved.
            </p>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setArchiveTarget(null)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                loading={mutatingId === archiveTarget.id}
                onClick={() => void handleConfirmArchive()}
              >
                Confirm Archive
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}

export function QuotationsPage() {
  const { session } = useAuth()
  const { activeCompanyId, activeCompany, activeMembership, activeRole } = useTenant()
  const accessToken = session?.access_token ?? null
  const companyName =
    activeCompany?.name ?? activeMembership?.company?.name ?? 'Your Company'

  return (
    <DashboardLayout>
      {accessToken && activeCompanyId && activeRole ? (
        <QuotationsWorkspace
          key={activeCompanyId}
          accessToken={accessToken}
          companyId={activeCompanyId}
          companyName={companyName}
          activeRole={activeRole}
        />
      ) : (
        <Card className="p-6 text-sm text-[#566982]">
          Select an active company to view quotations.
        </Card>
      )}
    </DashboardLayout>
  )
}
