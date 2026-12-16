import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import {
  ApiError,
  createQuotationRevision,
  downloadQuotationBalanceStatementDocx,
  downloadQuotationBalanceStatementPdf,
  fetchQuotationActivity,
  fetchQuotationDetail,
  fetchQuotationPayments,
  fetchQuotationRevisions,
  fetchQuotationSnapshot,
  finalizeQuotation,
  recordQuotationPayment,
  reverseQuotationPayment,
  transitionQuotationStatus,
} from '@/lib/api'
import type {
  PaymentCategory,
  PaymentMethod,
  QuotationActivityEventResponse,
  QuotationDetailResponse,
  QuotationPaymentsListResponse,
  QuotationRevisionSummaryResponse,
} from '@/types/quotation'
import type { QuotationSnapshotSummaryResponse } from '@/types/quotationDocument'

function formatMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  return `${currencyCode} ${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function makeIdempotencyKey(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

const STATUS_BADGE_CLASSES: Record<string, string> = {
  draft: 'bg-amber-50 text-amber-800 border-amber-200',
  sent: 'bg-sky-50 text-sky-800 border-sky-200',
  accepted: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  rejected: 'bg-rose-50 text-rose-800 border-rose-200',
  expired: 'bg-slate-100 text-slate-700 border-slate-300',
  superseded: 'bg-slate-100 text-slate-600 border-slate-200',
}

const EVENT_LABELS: Record<string, string> = {
  quotation_created: 'Draft Created',
  quotation_updated: 'Draft Updated',
  quotation_finalized: 'Immutable Snapshot Frozen',
  quotation_sent: 'Marked Sent',
  quotation_accepted: 'Marked Accepted',
  quotation_rejected: 'Marked Rejected',
  quotation_expired: 'Marked Expired',
  quotation_superseded: 'Superseded by Revision',
  revision_created: 'Revision Created',
  quotation_duplicated: 'Duplicated from Existing Quote',
  payment_recorded: 'Payment Recorded',
  payment_reversed: 'Payment Reversed',
  quotation_archived: 'Archived',
  quotation_restored: 'Restored',
  template_assigned: 'Template Assigned',
}

export function QuotationManagementPanel({
  accessToken,
  companyId,
  activeRole,
  detail,
  isDirty,
  selectedTemplateId,
  onDetailUpdated,
  onOpenBalancePreview,
  onOpenFinalizedPreview,
  onDuplicate,
  onOpenRevision,
}: {
  accessToken: string
  companyId: string
  activeRole: string
  detail: QuotationDetailResponse
  isDirty: boolean
  selectedTemplateId: string
  onDetailUpdated: (updated: QuotationDetailResponse, notice?: string) => void
  onOpenBalancePreview: () => void
  onOpenFinalizedPreview: () => void
  onDuplicate: () => void
  onOpenRevision: (revisionId: string) => void
}) {
  const canEdit =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'
  const canAdminManage = activeRole === 'owner' || activeRole === 'admin'

  const [revisions, setRevisions] = useState<QuotationRevisionSummaryResponse[]>([])
  const [paymentsData, setPaymentsData] =
    useState<QuotationPaymentsListResponse | null>(null)
  const [activity, setActivity] = useState<QuotationActivityEventResponse[]>([])
  const [snapshot, setSnapshot] =
    useState<QuotationSnapshotSummaryResponse | null>(null)
  const [panelRefreshNonce, setPanelRefreshNonce] = useState(0)

  const [actionBusy, setActionBusy] = useState<string | null>(null)
  const [panelError, setPanelError] = useState<string | null>(null)
  const [panelNotice, setPanelNotice] = useState<string | null>(null)

  const [confirmFinalizeOpen, setConfirmFinalizeOpen] = useState(false)
  const [confirmRevisionOpen, setConfirmRevisionOpen] = useState(false)
  const [transitionReason, setTransitionReason] = useState('')

  // Record payment form
  const [payAmount, setPayAmount] = useState('')
  const [payDate, setPayDate] = useState('')
  const [payCategory, setPayCategory] = useState<PaymentCategory>('advance')
  const [payMethod, setPayMethod] = useState<PaymentMethod>('bank_transfer')
  const [payReference, setPayReference] = useState('')
  const [payNotes, setPayNotes] = useState('')
  const pendingPayKeyRef = useRef<string | null>(null)

  // Reverse payment modal/inline target
  const [reverseTargetId, setReverseTargetId] = useState<string | null>(null)
  const [reverseReason, setReverseReason] = useState('')
  const pendingReverseKeyRef = useRef<string | null>(null)
  const [statementDownloading, setStatementDownloading] = useState<
    'pdf' | 'docx' | null
  >(null)

  useEffect(() => {
    const controller = new AbortController()
    const loaders: Promise<void>[] = [
      fetchQuotationRevisions(accessToken, companyId, detail.id, controller.signal).then(
        (res) => {
          if (!controller.signal.aborted) setRevisions(res.items)
        },
      ),
      fetchQuotationPayments(accessToken, companyId, detail.id, controller.signal).then(
        (res) => {
          if (!controller.signal.aborted) setPaymentsData(res)
        },
      ),
      fetchQuotationActivity(accessToken, companyId, detail.id, controller.signal).then(
        (res) => {
          if (!controller.signal.aborted) setActivity(res.items)
        },
      ),
    ]
    if (detail.is_finalized) {
      loaders.push(
        fetchQuotationSnapshot(accessToken, companyId, detail.id, controller.signal)
          .then((res) => {
            if (!controller.signal.aborted) setSnapshot(res)
          })
          .catch(() => {
            // Snapshot may be absent on legacy rows
          }),
      )
    }

    Promise.all(loaders).catch(() => {
      // Errors on secondary panels stay non-fatal
    })
    return () => controller.abort()
  }, [
    accessToken,
    companyId,
    detail.id,
    detail.version,
    detail.is_finalized,
    panelRefreshNonce,
  ])

  const reversedPaymentIds = useMemo(() => {
    const ids = new Set<string>()
    for (const item of paymentsData?.items ?? []) {
      if (item.entry_type === 'reversal' && item.reversed_payment_id) {
        ids.add(item.reversed_payment_id)
      }
    }
    return ids
  }, [paymentsData])

  const refreshDetailAndPanels = async (noticeMsg: string) => {
    const refreshed = await fetchQuotationDetail(accessToken, companyId, detail.id)
    setPanelRefreshNonce((n) => n + 1)
    setPanelNotice(noticeMsg)
    onDetailUpdated(refreshed, noticeMsg)
  }

  const handleFinalizeConfirm = async () => {
    if (isDirty) {
      setPanelError('Save your unsaved draft edits before finalizing.')
      return
    }
    setActionBusy('finalize')
    setPanelError(null)
    setPanelNotice(null)
    try {
      const updated = await finalizeQuotation(accessToken, companyId, detail.id, {
        expected_version: detail.version,
        template_id: selectedTemplateId || null,
      })
      setConfirmFinalizeOpen(false)
      setPanelRefreshNonce((n) => n + 1)
      const msg = `Finalized ${updated.quotation_number} as an immutable Sent snapshot.`
      setPanelNotice(msg)
      onDetailUpdated(updated, msg)
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Unable to finalize quotation.',
      )
    } finally {
      setActionBusy(null)
    }
  }

  const handleTransition = async (target: 'accepted' | 'rejected' | 'expired') => {
    setActionBusy(target)
    setPanelError(null)
    setPanelNotice(null)
    try {
      const updated = await transitionQuotationStatus(
        accessToken,
        companyId,
        detail.id,
        {
          target_status: target,
          expected_version: detail.version,
          reason: transitionReason.trim() || null,
        },
      )
      setTransitionReason('')
      setPanelRefreshNonce((n) => n + 1)
      const msg = `Quotation ${updated.quotation_number} marked as ${updated.status}.`
      setPanelNotice(msg)
      onDetailUpdated(updated, msg)
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError
          ? err.message
          : `Unable to mark quotation as ${target}.`,
      )
    } finally {
      setActionBusy(null)
    }
  }

  const handleCreateRevision = async () => {
    setActionBusy('revision')
    setPanelError(null)
    setPanelNotice(null)
    try {
      const rev = await createQuotationRevision(accessToken, companyId, detail.id, {
        expected_version: detail.version,
      })
      setConfirmRevisionOpen(false)
      onOpenRevision(rev.id)
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Unable to create revision.',
      )
    } finally {
      setActionBusy(null)
    }
  }

  const handleRecordPayment = async (e: FormEvent) => {
    e.preventDefault()
    if (!canAdminManage) return
    setActionBusy('payment')
    setPanelError(null)
    setPanelNotice(null)
    const idempotencyKey =
      pendingPayKeyRef.current ?? makeIdempotencyKey('pay')
    pendingPayKeyRef.current = idempotencyKey

    try {
      await recordQuotationPayment(accessToken, companyId, detail.id, {
        amount: payAmount.trim(),
        payment_date: payDate.trim() || null,
        payment_category: payCategory,
        payment_method: payMethod,
        reference_number: payReference.trim() || null,
        notes: payNotes.trim() || null,
        idempotency_key: idempotencyKey,
      })
      pendingPayKeyRef.current = null
      setPayAmount('')
      setPayReference('')
      setPayNotes('')
      await refreshDetailAndPanels('Payment receipt recorded.')
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Unable to record payment.',
      )
    } finally {
      setActionBusy(null)
    }
  }

  const handleReversePayment = async (paymentId: string) => {
    if (!canAdminManage) return
    setActionBusy(`reverse-${paymentId}`)
    setPanelError(null)
    setPanelNotice(null)
    const idempotencyKey =
      pendingReverseKeyRef.current ?? makeIdempotencyKey('rev')
    pendingReverseKeyRef.current = idempotencyKey
    try {
      await reverseQuotationPayment(accessToken, companyId, detail.id, paymentId, {
        idempotency_key: idempotencyKey,
        reason: reverseReason.trim() || null,
      })
      pendingReverseKeyRef.current = null
      setReverseTargetId(null)
      setReverseReason('')
      await refreshDetailAndPanels('Payment reversal recorded.')
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Unable to reverse payment.',
      )
    } finally {
      setActionBusy(null)
    }
  }

  const handleDownloadBalanceDoc = async (format: 'pdf' | 'docx') => {
    setStatementDownloading(format)
    setPanelError(null)
    try {
      if (format === 'pdf') {
        await downloadQuotationBalanceStatementPdf(
          accessToken,
          companyId,
          detail.id,
          detail.quotation_number,
        )
      } else {
        await downloadQuotationBalanceStatementDocx(
          accessToken,
          companyId,
          detail.id,
          detail.quotation_number,
        )
      }
    } catch (err: unknown) {
      setPanelError(
        err instanceof ApiError
          ? err.message
          : `Failed to download balance statement ${format.toUpperCase()}.`,
      )
    } finally {
      setStatementDownloading(null)
    }
  }

  const badgeClass =
    STATUS_BADGE_CLASSES[detail.status] ??
    'bg-slate-100 text-slate-700 border-slate-200'
  const outstandingNum = Number(detail.outstanding_balance || 0)

  const visibleSnapshot = detail.is_finalized ? snapshot : null

  return (
    <div className="space-y-6">
      {panelError && <Alert variant="error">{panelError}</Alert>}
      {panelNotice && <Alert variant="success">{panelNotice}</Alert>}

      {/* Lifecycle, Finalization & Revision Controls */}
      <Card className="p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">
                Lifecycle, Snapshot &amp; Revisions
              </h2>
              <span
                data-testid="quote-status-badge"
                className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${badgeClass}`}
              >
                {detail.status}
              </span>
              <span className="inline-flex rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                Revision R{detail.revision_number}
              </span>
              {detail.is_finalized && (
                <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                  Immutable Snapshot Locked
                </span>
              )}
              {!detail.is_active && (
                <span className="inline-flex rounded-full border border-slate-300 bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                  Archived
                </span>
              )}
            </div>
            <p className="text-xs text-slate-600">
              {detail.status === 'draft'
                ? 'Draft quotations remain editable until finalized. Finalizing records Sent status inside WireQuote and freezes immutable PDF & Word documents (it does not send an email automatically).'
                : detail.status === 'superseded'
                  ? 'This issued revision was superseded by a newer revision. Historical totals and snapshots remain preserved.'
                  : 'Issued quotation content and historical snapshots are locked against modification. Create a new revision (-R) to propose updated terms or pricing.'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canEdit && detail.is_active && detail.status === 'draft' && (
              <Button
                type="button"
                disabled={isDirty || actionBusy !== null}
                title={
                  isDirty
                    ? 'Save draft changes before finalizing and issuing'
                    : undefined
                }
                onClick={() => setConfirmFinalizeOpen(true)}
              >
                Finalize &amp; Mark Sent
              </Button>
            )}
            {canAdminManage && detail.is_active && detail.status === 'sent' && (
              <>
                <Button
                  type="button"
                  loading={actionBusy === 'accepted'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleTransition('accepted')}
                >
                  Mark Accepted
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  loading={actionBusy === 'rejected'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleTransition('rejected')}
                >
                  Mark Rejected
                </Button>
              </>
            )}
            {canEdit &&
              detail.is_active &&
              (detail.status === 'draft' || detail.status === 'sent') && (
                <Button
                  type="button"
                  variant="outline"
                  loading={actionBusy === 'expired'}
                  disabled={actionBusy !== null}
                  onClick={() => void handleTransition('expired')}
                >
                  Mark Expired
                </Button>
              )}
            {canEdit &&
              detail.is_active &&
              detail.is_latest_revision &&
              detail.status !== 'draft' &&
              detail.status !== 'superseded' && (
                <Button
                  type="button"
                  variant="outline"
                  disabled={actionBusy !== null}
                  onClick={() => setConfirmRevisionOpen(true)}
                >
                  Create Revision (-R{detail.revision_number + 1})
                </Button>
              )}
            {canEdit && (
              <Button
                type="button"
                variant="outline"
                onClick={onDuplicate}
              >
                Duplicate Quote
              </Button>
            )}
          </div>
        </div>

        {canEdit && detail.is_active && (detail.status === 'draft' || detail.status === 'sent') && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <input
              type="text"
              aria-label="Lifecycle transition reason"
              value={transitionReason}
              onChange={(e) => setTransitionReason(e.target.value)}
              placeholder="Optional status transition note / customer decision reason..."
              className="w-full max-w-md rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900"
            />
          </div>
        )}

        {confirmFinalizeOpen && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 space-y-3">
            <p className="text-sm font-medium text-amber-950">
              Confirm Finalize &amp; Mark Sent for {detail.quotation_number}
            </p>
            <p className="text-xs text-amber-900">
              This will generate and lock immutable PDF &amp; Word snapshots using the currently saved draft and record status as <strong>Sent</strong> in WireQuote. No external email or WhatsApp message is dispatched automatically.
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setConfirmFinalizeOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                loading={actionBusy === 'finalize'}
                onClick={() => void handleFinalizeConfirm()}
              >
                Confirm Finalize &amp; Lock
              </Button>
            </div>
          </div>
        )}

        {confirmRevisionOpen && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 space-y-3">
            <p className="text-sm font-medium text-slate-900">
              Create Revision {detail.quotation_number.replace(/-R\d+$/, '')}-R{detail.revision_number + 1}?
            </p>
            <p className="text-xs text-slate-700">
              {detail.status === 'accepted'
                ? 'Because this quotation is already Accepted, it and any recorded payments remain preserved as the committed record while the new draft revision starts cleanly at Rs 0.00 received.'
                : `This creates an editable draft revision -R${detail.revision_number + 1}. The current issued quotation remains active until the new revision is finalized.`}
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setConfirmRevisionOpen(false)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                size="sm"
                loading={actionBusy === 'revision'}
                onClick={() => void handleCreateRevision()}
              >
                Create Revision Draft
              </Button>
            </div>
          </div>
        )}
      </Card>

      {/* Advance, Payments & Balance Ledger + Immutable Snapshot Metadata */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Card className="p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Advance &amp; Payment Ledger
              </h2>
              <p className="text-xs text-slate-600 mt-0.5">
                Payments &amp; reversals append to an immutable ledger without altering frozen quotation totals.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onOpenBalancePreview}
              >
                Balance Statement Preview
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={statementDownloading === 'pdf'}
                disabled={statementDownloading !== null}
                onClick={() => void handleDownloadBalanceDoc('pdf')}
              >
                Statement PDF
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={statementDownloading === 'docx'}
                disabled={statementDownloading !== null}
                onClick={() => void handleDownloadBalanceDoc('docx')}
              >
                Statement Word
              </Button>
            </div>
          </div>

          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <dt className="text-slate-500">Quote Total</dt>
              <dd className="font-semibold text-slate-900 mt-0.5">
                {formatMoney(detail.grand_total, detail.currency_code)}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
              <dt className="text-slate-500">Requested Advance</dt>
              <dd className="font-semibold text-slate-900 mt-0.5">
                {formatMoney(
                  detail.requested_advance_amount,
                  detail.currency_code,
                )}
              </dd>
            </div>
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5">
              <dt className="text-emerald-800">Net Received</dt>
              <dd
                data-testid="quote-total-received"
                className="font-semibold text-emerald-950 mt-0.5"
              >
                {formatMoney(detail.total_received, detail.currency_code)}
              </dd>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5">
              <dt className="text-amber-900">Outstanding</dt>
              <dd
                data-testid="quote-outstanding-balance"
                className="font-semibold text-amber-950 mt-0.5"
              >
                {formatMoney(detail.outstanding_balance, detail.currency_code)}
              </dd>
            </div>
          </dl>

          {canAdminManage && detail.is_active && detail.status !== 'draft' && detail.status !== 'superseded' && outstandingNum > 0 && (
            <form
              onSubmit={handleRecordPayment}
              className="rounded-lg border border-slate-200 bg-slate-50 p-4 space-y-3"
            >
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                Record Payment Receipt (Owner / Admin)
              </h3>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <Input
                  label="Amount"
                  type="number"
                  min="0.01"
                  max={detail.outstanding_balance}
                  step="0.01"
                  value={payAmount}
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setPayAmount(e.target.value)}
                  required
                />
                <Input
                  label="Payment Date"
                  type="date"
                  value={payDate}
                  onChange={(e) => setPayDate(e.target.value)}
                />
                <div className="space-y-1">
                  <label
                    htmlFor="pay-category"
                    className="block text-sm font-medium text-slate-800"
                  >
                    Category
                  </label>
                  <select
                    id="pay-category"
                    value={payCategory}
                    onChange={(e) =>
                      setPayCategory(e.target.value as PaymentCategory)
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="advance">Advance</option>
                    <option value="milestone">Milestone</option>
                    <option value="balance">Balance</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="space-y-1">
                  <label
                    htmlFor="pay-method"
                    className="block text-sm font-medium text-slate-800"
                  >
                    Method
                  </label>
                  <select
                    id="pay-method"
                    value={payMethod}
                    onChange={(e) =>
                      setPayMethod(e.target.value as PaymentMethod)
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="bank_transfer">Bank Transfer / NEFT</option>
                    <option value="upi">UPI</option>
                    <option value="cheque">Cheque</option>
                    <option value="cash">Cash</option>
                    <option value="card">Card</option>
                    <option value="other">Other</option>
                  </select>
                </div>
                <Input
                  label="Transaction / UTR Ref"
                  value={payReference}
                  onChange={(e) => setPayReference(e.target.value)}
                />
                <Input
                  label="Internal Payment Notes"
                  value={payNotes}
                  onChange={(e) => setPayNotes(e.target.value)}
                />
              </div>
              <div className="flex justify-end">
                <Button
                  type="submit"
                  size="sm"
                  loading={actionBusy === 'payment'}
                  disabled={actionBusy !== null}
                >
                  Record Payment
                </Button>
              </div>
            </form>
          )}

          {(paymentsData?.items ?? []).length === 0 ? (
            <p className="text-xs text-slate-500">
              No payment receipts recorded yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th className="px-2.5 py-2">Date</th>
                    <th className="px-2.5 py-2">Entry</th>
                    <th className="px-2.5 py-2">Details</th>
                    <th className="px-2.5 py-2 text-right">Amount</th>
                    {canAdminManage && <th className="px-2.5 py-2 text-right">Action</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {(paymentsData?.items ?? []).map((entry) => {
                    const alreadyReversed =
                      entry.entry_type === 'payment' &&
                      reversedPaymentIds.has(entry.id)
                    return (
                      <tr key={entry.id}>
                        <td className="px-2.5 py-2 whitespace-nowrap text-slate-700">
                          {entry.payment_date}
                        </td>
                        <td className="px-2.5 py-2 whitespace-nowrap">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 font-medium capitalize ${
                              entry.entry_type === 'reversal'
                                ? 'bg-rose-50 text-rose-800'
                                : alreadyReversed
                                  ? 'bg-slate-100 text-slate-500 line-through'
                                  : 'bg-emerald-50 text-emerald-800'
                            }`}
                          >
                            {entry.entry_type}
                          </span>
                        </td>
                        <td className="px-2.5 py-2 text-slate-700">
                          <div className="capitalize">
                            {entry.payment_category ?? 'payment'} via{' '}
                            {(entry.payment_method ?? 'other').replace('_', ' ')}
                          </div>
                          {entry.reference_number && (
                            <div className="text-[11px] text-slate-500">
                              Ref: {entry.reference_number}
                            </div>
                          )}
                          {entry.notes && (
                            <div className="text-[11px] text-slate-500">
                              Note: {entry.notes}
                            </div>
                          )}
                        </td>
                        <td className="px-2.5 py-2 text-right font-semibold whitespace-nowrap">
                          {entry.entry_type === 'reversal' ? '-' : ''}
                          {formatMoney(entry.amount, detail.currency_code)}
                        </td>
                        {canAdminManage && (
                          <td className="px-2.5 py-2 text-right whitespace-nowrap">
                            {entry.entry_type === 'payment' &&
                              !alreadyReversed && (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  onClick={() => setReverseTargetId(entry.id)}
                                >
                                  Reverse
                                </Button>
                              )}
                          </td>
                        )}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

          {reverseTargetId && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 space-y-2.5">
              <p className="text-xs font-semibold text-rose-900">
                Reverse Payment Entry (Appends Offsetting Reversal)
              </p>
              <input
                type="text"
                aria-label="Payment reversal reason"
                value={reverseReason}
                onChange={(e) => setReverseReason(e.target.value)}
                placeholder="Reason for reversal (e.g., bounced cheque, duplicate receipt)..."
                className="w-full rounded-lg border border-rose-300 bg-white px-2.5 py-1.5 text-xs"
              />
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setReverseTargetId(null)
                    setReverseReason('')
                  }}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  loading={actionBusy === `reverse-${reverseTargetId}`}
                  onClick={() => void handleReversePayment(reverseTargetId)}
                >
                  Confirm Reversal
                </Button>
              </div>
            </div>
          )}
        </Card>

        {/* Right Column: Snapshot Integrity, Revisions & Activity */}
        <div className="space-y-6">
          {visibleSnapshot && (
            <Card className="p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    Finalized Snapshot Integrity
                  </h2>
                  <p className="text-xs text-slate-600">
                    Captured v{visibleSnapshot.quotation_version} on{' '}
                    {new Date(visibleSnapshot.finalized_at).toLocaleString()} (Generator{' '}
                    {visibleSnapshot.document_generator_version})
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={onOpenFinalizedPreview}
                >
                  View Frozen Snapshot
                </Button>
              </div>
              <dl className="grid grid-cols-1 gap-2 text-xs">
                <div className="rounded border border-slate-200 bg-slate-50 p-2.5">
                  <dt className="text-slate-500">
                    PDF SHA-256 ({visibleSnapshot.pdf_size_bytes.toLocaleString()} bytes)
                  </dt>
                  <dd className="font-mono text-[11px] text-slate-800 break-all mt-0.5">
                    {visibleSnapshot.pdf_sha256}
                  </dd>
                </div>
                <div className="rounded border border-slate-200 bg-slate-50 p-2.5">
                  <dt className="text-slate-500">
                    DOCX SHA-256 ({visibleSnapshot.docx_size_bytes.toLocaleString()} bytes)
                  </dt>
                  <dd className="font-mono text-[11px] text-slate-800 break-all mt-0.5">
                    {visibleSnapshot.docx_sha256}
                  </dd>
                </div>
              </dl>
            </Card>
          )}

          <Card className="p-5 space-y-3">
            <h2 className="text-base font-semibold text-slate-900">
              Revision History ({revisions.length})
            </h2>
            {revisions.length === 0 ? (
              <p className="text-xs text-slate-500">
                Single revision (R{detail.revision_number}).
              </p>
            ) : (
              <div className="divide-y divide-slate-100 text-xs">
                {revisions.map((rev) => (
                  <div
                    key={rev.id}
                    className="py-2 flex items-center justify-between gap-3"
                  >
                    <div>
                      <div className="font-mono font-semibold text-slate-900">
                        {rev.quotation_number}{' '}
                        {rev.id === detail.id && (
                          <span className="font-sans text-[11px] font-medium text-amber-800">
                            (Current)
                          </span>
                        )}
                      </div>
                      <div className="text-slate-500 capitalize">
                        {rev.status} • {rev.quotation_date} •{' '}
                        {formatMoney(rev.grand_total, rev.currency_code)}
                      </div>
                    </div>
                    {rev.id !== detail.id && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => onOpenRevision(rev.id)}
                      >
                        Open
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card className="p-5 space-y-3">
            <h2 className="text-base font-semibold text-slate-900">
              Activity Audit Trail ({activity.length})
            </h2>
            {activity.length === 0 ? (
              <p className="text-xs text-slate-500">
                No lifecycle events recorded yet.
              </p>
            ) : (
              <ul className="space-y-2.5 max-h-72 overflow-y-auto pr-1 text-xs">
                {activity.map((ev) => (
                  <li
                    key={ev.id}
                    className="rounded-lg border border-slate-200 bg-slate-50 p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">
                        {EVENT_LABELS[ev.event_type] ?? ev.event_type}
                      </span>
                      <span className="text-[11px] text-slate-500">
                        {new Date(ev.created_at).toLocaleString()}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  )
}
