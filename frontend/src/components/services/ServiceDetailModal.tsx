import { useState } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type { ServiceResponse } from '@/types/service'

export interface ServiceDetailModalProps {
  service: ServiceResponse
  currencyCode: string
  canManageCosts: boolean
  canEdit: boolean
  canArchive: boolean
  onClose: () => void
  onEdit: (service: ServiceResponse) => void
  onArchive: (service: ServiceResponse) => Promise<void>
  onRestore: (service: ServiceResponse) => Promise<void>
}

export function ServiceDetailModal({
  service,
  currencyCode,
  canManageCosts,
  canEdit,
  canArchive,
  onClose,
  onEdit,
  onArchive,
  onRestore,
}: ServiceDetailModalProps) {
  const [confirmingArchive, setConfirmingArchive] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const handleArchive = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onArchive(service)
      setConfirmingArchive(false)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to archive service.',
      )
    } finally {
      setActionBusy(false)
    }
  }

  const handleRestore = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onRestore(service)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to restore service.',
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
      aria-labelledby="service-detail-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="service-detail-title"
                className="text-lg font-semibold text-slate-900"
              >
                {service.name}
              </h2>
              {service.service_code && (
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                  {service.service_code}
                </span>
              )}
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  service.is_active
                    ? 'border border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border border-amber-200 bg-amber-50 text-amber-800'
                }`}
              >
                {service.is_active ? 'Active' : 'Archived'}
              </span>
            </div>
            <p className="text-xs text-slate-500">
              {service.category_name || 'Uncategorized'}
              {service.unit_name
                ? ` • ${service.unit_name} (${service.unit_symbol})`
                : ''}
            </p>
          </div>

          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        <div className="p-6 space-y-5 max-h-[70vh] overflow-y-auto text-sm">
          {actionError && <Alert variant="error">{actionError}</Alert>}

          {confirmingArchive && (
            <Alert variant="warning" title="Confirm service archive">
              <div className="space-y-3">
                <p>
                  Archive <strong>{service.name}</strong>? Archived services
                  remain hidden from active quotation views and can be restored
                  by an owner or admin.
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

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {canManageCosts && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <dt className="text-xs text-slate-500">
                  Internal cost (Confidential)
                </dt>
                <dd className="font-semibold text-slate-900 mt-0.5">
                  {service.cost_price !== null &&
                  service.cost_price !== undefined
                    ? `${currencyCode} ${service.cost_price}`
                    : 'Not recorded'}
                </dd>
              </div>
            )}

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Selling rate</dt>
              <dd className="font-semibold text-slate-900 mt-0.5">
                {currencyCode} {service.selling_price}
                {service.unit_symbol ? ` / ${service.unit_symbol}` : ''}
              </dd>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">GST & SAC code</dt>
              <dd className="font-medium text-slate-900 mt-0.5">
                {service.gst_rate}%
                {service.sac_code ? ` • SAC ${service.sac_code}` : ''}
              </dd>
            </div>
          </dl>

          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
              Scope & description
            </h3>
            <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-slate-700 whitespace-pre-wrap">
              {service.description || 'No description recorded.'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-6 py-4">
          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <Button variant="outline" onClick={() => onEdit(service)}>
                Edit Service
              </Button>
            )}
            {canArchive &&
              (service.is_active ? (
                <Button
                  variant="outline"
                  disabled={actionBusy}
                  onClick={() => setConfirmingArchive(true)}
                >
                  Archive Service
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  loading={actionBusy}
                  onClick={() => void handleRestore()}
                >
                  Restore Service
                </Button>
              ))}
          </div>
          <Button variant="ghost" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </div>
  )
}
