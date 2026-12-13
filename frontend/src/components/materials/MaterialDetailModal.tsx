import { useState } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type { MaterialResponse } from '@/types/material'

export interface MaterialDetailModalProps {
  material: MaterialResponse
  currencyCode: string
  canManageCosts: boolean
  canEdit: boolean
  canArchive: boolean
  onClose: () => void
  onEdit: (material: MaterialResponse) => void
  onArchive: (material: MaterialResponse) => Promise<void>
  onRestore: (material: MaterialResponse) => Promise<void>
}

export function MaterialDetailModal({
  material,
  currencyCode,
  canManageCosts,
  canEdit,
  canArchive,
  onClose,
  onEdit,
  onArchive,
  onRestore,
}: MaterialDetailModalProps) {
  const [confirmingArchive, setConfirmingArchive] = useState(false)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const handleArchive = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onArchive(material)
      setConfirmingArchive(false)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to archive material.',
      )
    } finally {
      setActionBusy(false)
    }
  }

  const handleRestore = async () => {
    setActionError(null)
    setActionBusy(true)
    try {
      await onRestore(material)
    } catch (error: unknown) {
      setActionError(
        error instanceof Error ? error.message : 'Unable to restore material.',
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
      aria-labelledby="material-detail-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                id="material-detail-title"
                className="text-lg font-semibold text-slate-900"
              >
                {material.name}
              </h2>
              {material.material_code && (
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
                  {material.material_code}
                </span>
              )}
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  material.is_active
                    ? 'border border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border border-amber-200 bg-amber-50 text-amber-800'
                }`}
              >
                {material.is_active ? 'Active' : 'Archived'}
              </span>
            </div>
            <p className="text-xs text-slate-500">
              {material.category_name || 'Uncategorized'}
              {material.unit_name
                ? ` • ${material.unit_name} (${material.unit_symbol})`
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
            <Alert variant="warning" title="Confirm material archive">
              <div className="space-y-3">
                <p>
                  Archive <strong>{material.name}</strong>? Archived materials
                  remain hidden from active catalogue views and can be restored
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
              <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3">
                <dt className="text-xs text-amber-900">Purchase Price</dt>
                <dd className="font-semibold mt-0.5 text-slate-900">
                  {material.purchase_price !== null &&
                  material.purchase_price !== undefined
                    ? `${currencyCode} ${material.purchase_price}`
                    : '—'}
                </dd>
              </div>
            )}
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Selling Price</dt>
              <dd className="font-semibold mt-0.5">
                {currencyCode} {material.selling_price}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">GST Rate</dt>
              <dd className="font-semibold mt-0.5">{material.gst_rate}%</dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Brand</dt>
              <dd className="font-medium mt-0.5">{material.brand || '—'}</dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">Model Number</dt>
              <dd className="font-medium mt-0.5">
                {material.model_number || '—'}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <dt className="text-xs text-slate-500">HSN Code</dt>
              <dd className="font-medium mt-0.5">{material.hsn_code || '—'}</dd>
            </div>
          </dl>

          <div className="space-y-3">
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-medium text-slate-500">Specifications</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {material.specifications || 'Not provided'}
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 p-3">
              <p className="text-xs font-medium text-slate-500">Description</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {material.description || 'Not provided'}
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-6 py-4">
          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <Button variant="outline" onClick={() => onEdit(material)}>
                Edit Material
              </Button>
            )}
            {canArchive && material.is_active && !confirmingArchive && (
              <Button
                variant="outline"
                onClick={() => setConfirmingArchive(true)}
              >
                Archive Material
              </Button>
            )}
            {canArchive && !material.is_active && (
              <Button
                variant="secondary"
                loading={actionBusy}
                onClick={() => void handleRestore()}
              >
                Restore Material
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
