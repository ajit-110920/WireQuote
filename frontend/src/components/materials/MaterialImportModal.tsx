import { useRef, useState, type ChangeEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type {
  MaterialImportConfirmPayload,
  MaterialImportConfirmResponse,
  MaterialImportPreviewResponse,
} from '@/types/material'

export interface MaterialImportModalProps {
  onDownloadTemplate: () => Promise<void>
  onPreviewFile: (file: File) => Promise<MaterialImportPreviewResponse>
  onConfirmImport: (
    payload: MaterialImportConfirmPayload,
  ) => Promise<MaterialImportConfirmResponse>
  onClose: () => void
  onImportSuccess: (summary: MaterialImportConfirmResponse) => void
}

const MAX_IMPORT_BYTES = 2 * 1024 * 1024

export function MaterialImportModal({
  onDownloadTemplate,
  onPreviewFile,
  onConfirmImport,
  onClose,
  onImportSuccess,
}: MaterialImportModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<MaterialImportPreviewResponse | null>(
    null,
  )
  const [skipDuplicates, setSkipDuplicates] = useState(true)
  const [busy, setBusy] = useState(false)
  const [downloadingTpl, setDownloadingTpl] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    setError(null)
    setPreview(null)
    const file = event.target.files?.[0] ?? null
    if (!file) {
      setSelectedFile(null)
      return
    }
    if (!file.name.toLowerCase().endsWith('.xlsx')) {
      setSelectedFile(null)
      setError('Only .xlsx Excel workbooks are supported.')
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      return
    }
    if (file.size === 0 || file.size > MAX_IMPORT_BYTES) {
      setSelectedFile(null)
      setError('Excel file size must be between 1 byte and 2 MB.')
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      return
    }
    setSelectedFile(file)
  }

  const handleTemplateDownload = async () => {
    setError(null)
    setDownloadingTpl(true)
    try {
      await onDownloadTemplate()
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : 'Unable to download template.',
      )
    } finally {
      setDownloadingTpl(false)
    }
  }

  const handlePreview = async () => {
    if (!selectedFile) {
      return
    }
    setError(null)
    setBusy(true)
    try {
      const result = await onPreviewFile(selectedFile)
      setPreview(result)
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : 'Unable to preview Excel file.',
      )
    } finally {
      setBusy(false)
    }
  }

  const hasInFileDuplicates =
    preview?.rows.some((r) => r.status === 'duplicate_in_file') ?? false
  const hasErrors = (preview?.error_count ?? 0) > 0
  const hasExistingDuplicates =
    preview?.rows.some((r) => r.status === 'duplicate_existing') ?? false
  const canConfirm = Boolean(
    preview &&
      preview.valid_count > 0 &&
      !hasErrors &&
      !hasInFileDuplicates &&
      (!hasExistingDuplicates || skipDuplicates),
  )

  const handleConfirm = async () => {
    if (!preview || !canConfirm) {
      return
    }
    setError(null)
    setBusy(true)
    try {
      const rows = preview.rows
        .filter(
          (r) =>
            r.status === 'valid' ||
            (skipDuplicates && r.status === 'duplicate_existing'),
        )
        .map((r) => ({
          row_number: r.row_number,
          category_id: r.category_id,
          category_name: r.category_name,
          unit_id: r.unit_id,
          unit_name: r.unit_name,
          name: r.name,
          material_code: r.material_code,
          brand: r.brand,
          model_number: r.model_number,
          specifications: r.specifications,
          description: r.description,
          purchase_price: r.purchase_price,
          selling_price: r.selling_price ?? '0.00',
          gst_rate: r.gst_rate ?? '18.00',
          hsn_code: r.hsn_code,
        }))

      const result = await onConfirmImport({
        rows,
        skip_duplicates: skipDuplicates,
      })
      onImportSuccess(result)
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : 'Bulk import failed.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-labelledby="material-import-title"
    >
      <div className="w-full max-w-4xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2
              id="material-import-title"
              className="text-lg font-semibold text-slate-900"
            >
              Bulk Import Materials (.xlsx)
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Preview rows and validate duplicates before saving. Existing
              material prices are never overwritten.
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        <div className="p-6 space-y-5 max-h-[75vh] overflow-y-auto">
          {error && <Alert variant="error">{error}</Alert>}

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="space-y-1">
              <p className="text-sm font-medium text-slate-900">
                1. Download template & upload completed .xlsx workbook
              </p>
              <p className="text-xs text-slate-600">
                Max 2 MB, max 500 rows. Categories and units must match active
                company definitions.
              </p>
            </div>
            <Button
              variant="outline"
              size="sm"
              loading={downloadingTpl}
              onClick={() => void handleTemplateDownload()}
            >
              Download Template
            </Button>
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div className="flex-1 min-w-[240px]">
              <label
                htmlFor="materials-xlsx-input"
                className="block text-sm font-medium text-slate-800 mb-1.5"
              >
                Select Excel file (.xlsx)
              </label>
              <input
                ref={fileInputRef}
                id="materials-xlsx-input"
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                onChange={handleFileChange}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-slate-900 file:px-3 file:py-1 file:text-xs file:font-medium file:text-white hover:file:bg-slate-800"
              />
            </div>

            <Button
              type="button"
              disabled={!selectedFile}
              loading={busy && !preview}
              onClick={() => void handlePreview()}
            >
              Preview Import
            </Button>
          </div>

          {preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Total Rows</p>
                  <p className="text-base font-semibold">{preview.total_rows}</p>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3">
                  <p className="text-xs text-emerald-800">Valid New</p>
                  <p className="text-base font-semibold text-emerald-900">
                    {preview.valid_count}
                  </p>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                  <p className="text-xs text-amber-800">Duplicates</p>
                  <p className="text-base font-semibold text-amber-900">
                    {preview.duplicate_count}
                  </p>
                </div>
                <div className="rounded-lg border border-rose-200 bg-rose-50 p-3">
                  <p className="text-xs text-rose-800">Errors</p>
                  <p className="text-base font-semibold text-rose-900">
                    {preview.error_count}
                  </p>
                </div>
              </div>

              {preview.warnings.length > 0 && (
                <Alert variant="warning">{preview.warnings.join(' ')}</Alert>
              )}

              {hasExistingDuplicates && !hasErrors && !hasInFileDuplicates && (
                <label className="flex items-center gap-2 text-sm text-slate-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={skipDuplicates}
                    onChange={(e) => setSkipDuplicates(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  Skip existing catalogue duplicates and import only valid new
                  rows (existing prices remain unchanged)
                </label>
              )}

              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-50 text-left font-semibold text-slate-600">
                    <tr>
                      <th className="px-3 py-2">Row</th>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2">Name / SKU</th>
                      <th className="px-3 py-2">Prices</th>
                      <th className="px-3 py-2">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 bg-white">
                    {preview.rows.map((row) => (
                      <tr key={row.row_number}>
                        <td className="px-3 py-2 font-mono">{row.row_number}</td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 font-medium ${
                              row.status === 'valid'
                                ? 'bg-emerald-50 text-emerald-700'
                                : row.status === 'error'
                                  ? 'bg-rose-50 text-rose-700'
                                  : 'bg-amber-50 text-amber-800'
                            }`}
                          >
                            {row.status === 'valid'
                              ? 'Valid'
                              : row.status === 'error'
                                ? 'Error'
                                : row.status === 'duplicate_existing'
                                  ? 'Existing Duplicate'
                                  : 'File Duplicate'}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          <div className="font-medium text-slate-900">
                            {row.name || '—'}
                          </div>
                          {row.material_code && (
                            <div className="font-mono text-[11px] text-slate-500">
                              {row.material_code}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2 text-slate-700">
                          <div>Sell: {row.selling_price ?? '—'}</div>
                          {row.purchase_price !== null && (
                            <div className="text-slate-500">
                              Buy: {row.purchase_price}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2 text-slate-600">
                          {row.errors.length > 0 ? (
                            <span className="text-rose-700">
                              {row.errors.join(' ')}
                            </span>
                          ) : row.duplicate_reason ? (
                            <span className="text-amber-800">
                              {row.duplicate_reason}
                            </span>
                          ) : (
                            <span>
                              {[row.category_name, row.unit_name]
                                .filter(Boolean)
                                .join(' • ') || 'Ready'}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-slate-200 px-6 py-4">
          <Button variant="outline" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          {preview && (
            <Button
              type="button"
              disabled={!canConfirm}
              loading={busy}
              onClick={() => void handleConfirm()}
            >
              Confirm Import
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
