import { useState, type FormEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { ApiError, updateQuotationNumbering } from '@/lib/api'
import type {
  FinancialYearFormat,
  QuotationNumberConfigResponse,
} from '@/types/quotation'

interface QuotationNumberingModalProps {
  accessToken: string
  companyId: string
  config: QuotationNumberConfigResponse
  canManage: boolean
  onClose: () => void
  onSaved: (updated: QuotationNumberConfigResponse) => void
}

function computeLocalFyPreview(format: FinancialYearFormat): string {
  const now = new Date()
  const month = now.getMonth() + 1
  const startYear = month >= 4 ? now.getFullYear() : now.getFullYear() - 1
  const endYear = startYear + 1
  if (format === 'YYYY-YY') {
    return `${startYear}-${String(endYear % 100).padStart(2, '0')}`
  }
  return `${String(startYear % 100).padStart(2, '0')}-${String(endYear % 100).padStart(2, '0')}`
}

export function QuotationNumberingModal({
  accessToken,
  companyId,
  config,
  canManage,
  onClose,
  onSaved,
}: QuotationNumberingModalProps) {
  const [prefix, setPrefix] = useState(config.prefix)
  const [separator, setSeparator] = useState(config.separator)
  const [useFinancialYear, setUseFinancialYear] = useState(config.use_financial_year)
  const [fyFormat, setFyFormat] = useState<FinancialYearFormat>(
    config.financial_year_format,
  )
  const [padding, setPadding] = useState(String(config.sequence_padding))
  const [startingNumber, setStartingNumber] = useState(String(config.starting_number))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const trimmedPrefix = prefix.trim() || 'WQ-'
  const numericPad = Math.max(2, Math.min(8, Number(padding) || 4))
  const numericStart = Math.max(1, Number(startingNumber) || 1)
  const nextSeq = Math.max(config.next_sequence_number, numericStart)
  const paddedSeq = String(nextSeq).padStart(numericPad, '0')
  const tailSep = separator || '-'
  const prefixEndsDelim = ['-', '/', '_'].includes(trimmedPrefix.slice(-1))
  const joiner =
    prefixEndsDelim && separator && trimmedPrefix.slice(-1) === separator[0]
      ? separator.slice(1)
      : separator || (prefixEndsDelim ? '' : '-')
  const livePreview = useFinancialYear
    ? `${trimmedPrefix}${joiner}${computeLocalFyPreview(fyFormat)}${tailSep}${paddedSeq}`
    : `${trimmedPrefix}${joiner}${paddedSeq}`

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canManage) return
    setError(null)
    if (!prefix.trim()) {
      setError('Quotation prefix is required.')
      return
    }
    setSaving(true)
    try {
      const updated = await updateQuotationNumbering(accessToken, companyId, {
        prefix: prefix.trim(),
        separator,
        use_financial_year: useFinancialYear,
        financial_year_format: fyFormat,
        sequence_padding: numericPad,
        starting_number: numericStart,
      })
      onSaved(updated)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to update quotation numbering configuration.',
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="numbering-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4"
    >
      <Card className="w-full max-w-lg p-6 space-y-5 bg-white">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="numbering-modal-title" className="text-lg font-semibold text-slate-900">
              Quotation Numbering Settings
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              Numbers are allocated atomically when a draft quotation is created.
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        {error && <Alert variant="error">{error}</Alert>}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-500">
              Next Number Preview
            </span>
            <p className="mt-1 font-mono text-base font-semibold text-slate-900">
              {livePreview}
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Quote prefix"
              value={prefix}
              disabled={!canManage}
              maxLength={16}
              onChange={(e) => setPrefix(e.target.value)}
              required
            />
            <Input
              label="Delimiter"
              value={separator}
              disabled={!canManage}
              maxLength={4}
              onChange={(e) => setSeparator(e.target.value)}
              placeholder="-"
            />
            <Input
              label="Number zero-padding (2-8)"
              type="number"
              min={2}
              max={8}
              value={padding}
              disabled={!canManage}
              onChange={(e) => setPadding(e.target.value)}
            />
            <Input
              label="Minimum starting number"
              type="number"
              min={1}
              value={startingNumber}
              disabled={!canManage}
              onChange={(e) => setStartingNumber(e.target.value)}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3">
            <label className="inline-flex items-center gap-2 text-sm text-slate-800">
              <input
                type="checkbox"
                checked={useFinancialYear}
                disabled={!canManage}
                onChange={(e) => setUseFinancialYear(e.target.checked)}
              />
              Include financial year (Apr–Mar)
            </label>

            {useFinancialYear && (
              <select
                aria-label="Financial year format"
                value={fyFormat}
                disabled={!canManage}
                onChange={(e) => setFyFormat(e.target.value as FinancialYearFormat)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900"
              >
                <option value="YY-YY">YY-YY (e.g., 26-27)</option>
                <option value="YYYY-YY">YYYY-YY (e.g., 2026-27)</option>
              </select>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            {canManage && (
              <Button type="submit" loading={saving}>
                Save Numbering
              </Button>
            )}
          </div>
        </form>
      </Card>
    </div>
  )
}
