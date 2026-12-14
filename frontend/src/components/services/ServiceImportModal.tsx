import { useRef, useState, type ChangeEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type {
  ServiceImportConfirmPayload,
  ServiceImportConfirmResponse,
  ServiceImportPreviewResponse,
} from '@/types/service'

export interface ServiceImportModalProps {
  onDownloadTemplate: () => Promise<void>
  onPreviewFile: (file: File) => Promise<ServiceImportPreviewResponse>
  onConfirmImport: (
    payload: ServiceImportConfirmPayload,
  ) => Promise<ServiceImportConfirmResponse>
  onClose: () => void
  onImportSuccess: (summary: ServiceImportConfirmResponse) => void
}

const MAX_IMPORT_BYTES = 2 * 1024 * 1024

export function ServiceImportModal({
  onDownloadTemplate,
  onPreviewFile,
  onConfirmImport,
  onClose,
  onImportSuccess,
}: ServiceImportModalProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ServiceImportPreviewResponse | null>(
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
          service_code: r.service_code,
          description: r.description,
          cost_price: r.cost_price,
          selling_price: r.selling_price ?? '0.00',
          gst_rate: r.gst_rate ?? '18.00',
          sac_code: r.sac_code,
        }))

      const result = await onConfirmImport({
        rows,
        skip_duplicates: skipDuplicates,
      })
      onImportSuccess(result)
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : 'Unable to confirm Excel import.',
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
      aria-labelledby="service-import-title"
    >
      <div className="w-full max-w-4xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2
              id="service-import-title"
              className="text-lg font-semibold text-slate-900"
            >
              Bulk Excel Import (.xlsx) — Labour & Services
            </h2>
            <p className="text-xs text-slate-500">
              Preview rows before saving. Existing service rates are never
              overwritten silently.
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>
            Close
          </Button>
        </div>

        <div className="p-6 space-y-5 max-h-[75vh] overflow-y-auto">
          {error && (
            <Alert variant="error" title="Import validation error">
              {error}
            </Alert>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="text-xs text-slate-700 space-y-1">
              <p className="font-semibold text-slate-900">
                1. Download template and upload completed .xlsx (max 2 MB / 500
                rows)
              </p>
              <p>
                Categories and measurement units must match active entries in
                this company. Formula cells are rejected.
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
            <div className="flex-1 min-w-[220px]">
              <label
                htmlFor="service-xlsx-input"
                className="block text-sm font-medium text-slate-700 mb-1.5"
              >
                Select Excel workbook (.xlsx)
              </label>
              <input
                ref={fileInputRef}
                id="service-xlsx-input"
                type="file"
                accept=".xlsx"
                onChange={handleFileChange}
                disabled={busy}
                className="block w-full text-sm text-slate-700 file:mr-3 file:rounded-lg file:border file:border-slate-300 file:bg-slate-50 file:px-3 file:py-1.5 file:text-xs file:font-medium hover:file:bg-slate-100"
              />
            </div>

            <Button
              variant="secondary"
              disabled={!selectedFile || busy}
              loading={busy && !preview}
              onClick={() => void handlePreview()}
            >
              Preview Workbook
            </Button>
          </div>

          {preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">Total rows</p>
                  <p className="text-base font-semibold text-slate-900">
                    {preview.total_rows}
                  </p>
                </div>
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3">
                  <p className="text-emerald-800">Valid new rows</p>
                  <p className="text-base font-semibold text-emerald-900">
                    {preview.valid_count}
                  </p>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                  <p className="text-amber-800">Duplicates</p>
                  <p className="text-base font-semibold text-amber-900">
                    {preview.duplicate_count}
                  </p>
                </div>
                <div className="rounded-lg border border-red-200 bg-red-50 p-3">
                  <p className="text-red-800">Validation errors</p>
                  <p className="text-base font-semibold text-red-900">
                    {preview.error_count}
                  </p>
                </div>
              </div>

              {hasExistingDuplicates && (
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={skipDuplicates}
                    onChange={(e) => setSkipDuplicates(e.target.checked)}
                    className="h-4 w-4 rounded border-slate-300"
                  />
                  Skip duplicates matching existing services without modifying
                  their stored rates
                </label>
              )}

              {(hasErrors || hasInFileDuplicates) && (
                <Alert variant="warning" title="Fix workbook rows before import">
                  Correct validation errors or in-file duplicate rows and upload
                  the workbook again.
                </Alert>
              )}

              <div className="overflow-x-auto rounded-lg border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-50 text-left text-slate-600">
                    <tr>
                      <th className="px-3 py-2 font-medium">Row</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 font-medium">Service</th>
                      <th className="px-3 py-2 font-medium">Code</th>
                      <th className="px-3 py-2 font-medium">Selling</th>
                      <th className="px-3 py-2 font-medium">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 bg-white">
                    {preview.rows.map((row) => (
                      <tr key={row.row_number}>
                        <td className="px-3 py-2 text-slate-500">
                          {row.row_number}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 font-medium ${
                              row.status === 'valid'
                                ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                                : row.status === 'error'
                                  ? 'bg-red-50 text-red-800 border border-red-200'
                                  : 'bg-amber-50 text-amber-800 border border-amber-200'
                            }`}
                          >
                            {row.status}
                          </span>
                        </td>
                        <td className="px-3 py-2 font-medium text-slate-900">
                          {row.name || '—'}
                        </td>
                        <td className="px-3 py-2 font-mono text-slate-600">
                          {row.service_code || '—'}
                        </td>
                        <td className="px-3 py-2 text-slate-700">
                          {row.selling_price ?? '—'}
                        </td>
                        <td className="px-3 py-2 text-slate-600">
                          {row.errors.length > 0
                            ? row.errors.join(' ')
                            : row.duplicate_reason || 'Ready'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-6 py-4">
          <Button variant="outline" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            loading={busy && preview !== null}
            disabled={!canConfirm}
            onClick={() => void handleConfirm()}
          >
            Confirm Import ({preview?.valid_count ?? 0} new)
          </Button>
        </div>
      </div>
    </div>
  )
}
