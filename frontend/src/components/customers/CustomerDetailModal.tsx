import { useState } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type { CustomerResponse } from '@/types/customer'

export interface CustomerDetailModalProps {
  customer: CustomerResponse
  canEdit: boolean
  canArchive: boolean
  onClose: () => void
  onEdit: (customer: CustomerResponse) => void
  onArchive: (customer: CustomerResponse) => Promise<void>
  onRestore: (customer: CustomerResponse) => Promise<void>
}

export function CustomerDetailModal({
  customer,
  canEdit,
  canArchive,
  onClose,
  onEdit,
  onArchive,
  onRestore,
}: CustomerDetailModalProps) {
  const [confirmingArchive, setConfirmingArchive] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const handleArchive = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onArchive(customer)
      setConfirmingArchive(false)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to archive customer.',
      )
    } finally {
      setActionBusy(false)
    }
  }

  const handleRestore = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onRestore(customer)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to restore customer.',
      )
    } finally {
      setActionBusy(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-labelledby="customer-detail-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-6 py-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="customer-detail-title"
                className="text-lg font-semibold text-slate-900"
              >
                {customer.name}
              </h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium capitalize text-slate-700">
                {customer.customer_type}
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  customer.is_active
                    ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                    : 'bg-amber-50 text-amber-800 border border-amber-200'
                }`}
              >
                {customer.is_active ? 'Active' : 'Archived'}
              </span>
            </div>
            {customer.business_name && (
              <p className="text-sm text-slate-600">{customer.business_name}</p>
            )}
          </div>

          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        <div className="p-6 space-y-5 max-h-[70vh] overflow-y-auto text-sm">
          {actionError && <Alert variant="error">{actionError}</Alert>}

          {confirmingArchive && (
            <Alert variant="warning" title="Confirm customer archive">
              <div className="space-y-3">
                <p>
                  Archive <strong>{customer.name}</strong>? Archived customers
                  are hidden from active lists, preserved for audit history, and
                  can be restored by an owner or admin.
                </p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    loading={actionBusy}
                    onClick={() => void handleArchive()}
                  >
                    Confirm Archive
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={actionBusy}
                    onClick={() => setConfirmingArchive(false)}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            </Alert>
          )}

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Contact Person</dt>
              <dd className="font-medium mt-0.5">
                {customer.contact_person || '—'}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Email</dt>
              <dd className="font-medium mt-0.5 break-all">
                {customer.email || '—'}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Phone</dt>
              <dd className="font-medium mt-0.5">{customer.phone || '—'}</dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Alternate Phone</dt>
              <dd className="font-medium mt-0.5">
                {customer.alternate_phone || '—'}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Tax / GST ID</dt>
              <dd className="font-medium mt-0.5">{customer.tax_id || '—'}</dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Location</dt>
              <dd className="font-medium mt-0.5">
                {[customer.city, customer.state, customer.postal_code, customer.country]
                  .filter(Boolean)
                  .join(', ')}
              </dd>
            </div>
          </dl>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-medium text-slate-500">
                Billing Address
              </p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {customer.billing_address || 'Not provided'}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-medium text-slate-500">Site Address</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {customer.site_address || 'Not provided'}
              </p>
            </div>
          </div>

          {customer.notes && (
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-medium text-slate-500">Notes</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {customer.notes}
              </p>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-6 py-4">
          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <Button variant="outline" onClick={() => onEdit(customer)}>
                Edit Customer
              </Button>
            )}
            {canArchive && customer.is_active && !confirmingArchive && (
              <Button
                variant="outline"
                onClick={() => setConfirmingArchive(true)}
              >
                Archive Customer
              </Button>
            )}
            {canArchive && !customer.is_active && (
              <Button
                variant="secondary"
                loading={actionBusy}
                onClick={() => void handleRestore()}
              >
                Restore Customer
              </Button>
            )}
          </div>

          <Button variant="ghost" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </div>
  )
}
