import { useEffect, useState, type FormEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { ApiError, duplicateQuotation, fetchCustomers } from '@/lib/api'
import type { CustomerResponse } from '@/types/customer'
import type {
  QuotationDetailResponse,
  QuotationSummaryResponse,
} from '@/types/quotation'

export function QuotationDuplicateModal({
  accessToken,
  companyId,
  sourceQuote,
  onClose,
  onDuplicated,
}: {
  accessToken: string
  companyId: string
  sourceQuote: Pick<
    QuotationSummaryResponse,
    'id' | 'quotation_number' | 'customer_id' | 'title' | 'project_name' | 'reference_number'
  >
  onClose: () => void
  onDuplicated: (duplicated: QuotationDetailResponse) => void
}) {
  const [customers, setCustomers] = useState<CustomerResponse[]>([])
  const [customerId, setCustomerId] = useState(sourceQuote.customer_id)
  const [title, setTitle] = useState(`${sourceQuote.title} (Copy)`)
  const [projectName, setProjectName] = useState(sourceQuote.project_name ?? '')
  const [referenceNumber, setReferenceNumber] = useState(
    sourceQuote.reference_number ?? '',
  )
  const [refreshCatalogueRates, setRefreshCatalogueRates] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchCustomers(
      accessToken,
      companyId,
      { page: 1, pageSize: 100, status: 'active', sortBy: 'name', sortDir: 'asc' },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) {
          setCustomers(res.items)
        }
      })
      .catch(() => {
        // Source customer stays selected even if lookup slows down
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!title.trim()) {
      setError('Enter a quotation title for the duplicated draft.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const created = await duplicateQuotation(accessToken, companyId, sourceQuote.id, {
        customer_id: customerId || null,
        title: title.trim(),
        project_name: projectName.trim() || null,
        reference_number: referenceNumber.trim() || null,
        refresh_catalogue_rates: refreshCatalogueRates,
      })
      onDuplicated(created)
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to duplicate quotation.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="duplicate-quote-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
    >
      <Card className="w-full max-w-lg p-6 space-y-4 bg-white">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2
              id="duplicate-quote-title"
              className="text-lg font-semibold text-slate-900"
            >
              Duplicate Quotation {sourceQuote.quotation_number}
            </h2>
            <p className="text-xs text-slate-600 mt-0.5">
              Creates a fresh draft quotation with a newly allocated quotation number and clean lifecycle &amp; payment state.
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        {error && <Alert variant="error">{error}</Alert>}

        <form onSubmit={handleSubmit} className="space-y-3.5">
          {customers.length > 0 && (
            <div className="space-y-1">
              <label
                htmlFor="duplicate-customer-select"
                className="block text-sm font-medium text-slate-800"
              >
                Customer
              </label>
              <select
                id="duplicate-customer-select"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
              >
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.business_name ? `${c.name} (${c.business_name})` : c.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <Input
            label="New Quotation Title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Input
              label="Project Name"
              value={projectName}
              onChange={(e) => setProjectName(e.target.value)}
            />
            <Input
              label="Reference Number"
              value={referenceNumber}
              onChange={(e) => setReferenceNumber(e.target.value)}
            />
          </div>

          <label className="flex items-start gap-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={refreshCatalogueRates}
              onChange={(e) => setRefreshCatalogueRates(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-300"
            />
            <span>
              <strong className="text-slate-900">Refresh catalogue selling prices</strong>
              <span className="block text-slate-600 mt-0.5">
                Leave unchecked to preserve historical line rates from the source quote, or check to pull current selling rates from active Materials &amp; Services.
              </span>
            </span>
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={submitting}>
              Create Duplicate Draft
            </Button>
          </div>
        </form>
      </Card>
    </div>
  )
}
