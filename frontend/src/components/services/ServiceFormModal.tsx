import { useRef, useState, type FormEvent } from 'react'
import { focusFirstFormError } from '@/lib/formFocus'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import type {
  MaterialUnitResponse,
  ServiceCategoryResponse,
  ServicePayload,
  ServiceResponse,
} from '@/types/service'

export interface ServiceFormModalProps {
  initialService: ServiceResponse | null
  categories: ServiceCategoryResponse[]
  units: MaterialUnitResponse[]
  currencyCode: string
  canManageCosts: boolean
  onClose: () => void
  onSubmit: (payload: ServicePayload) => Promise<void>
}

const DECIMAL_PATTERN = /^\d+(\.\d{1,2})?$/

export function ServiceFormModal({
  initialService,
  categories,
  units,
  currencyCode,
  canManageCosts,
  onClose,
  onSubmit,
}: ServiceFormModalProps) {
  const isEdit = initialService !== null

  const [name, setName] = useState(initialService?.name ?? '')
  const [serviceCode, setServiceCode] = useState(
    initialService?.service_code ?? '',
  )
  const [categoryId, setCategoryId] = useState(
    initialService?.category_id ?? '',
  )
  const [unitId, setUnitId] = useState(initialService?.unit_id ?? '')
  const [sacCode, setSacCode] = useState(initialService?.sac_code ?? '')
  const [description, setDescription] = useState(
    initialService?.description ?? '',
  )
  const [costPrice, setCostPrice] = useState(initialService?.cost_price ?? '')
  const [sellingPrice, setSellingPrice] = useState(
    initialService?.selling_price ?? '0.00',
  )
  const [gstRate, setGstRate] = useState(initialService?.gst_rate ?? '18.00')

  const [nameError, setNameError] = useState<string | null>(null)
  const [costError, setCostError] = useState<string | null>(null)
  const [sellingError, setSellingError] = useState<string | null>(null)
  const [gstError, setGstError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)
  const formRef = useRef<HTMLFormElement | null>(null)

  const validate = (): boolean => {
    let valid = true
    const cleanName = name.trim()
    if (cleanName.length < 2 || cleanName.length > 160) {
      setNameError('Service name must be between 2 and 160 characters.')
      valid = false
    } else {
      setNameError(null)
    }

    const cleanSelling = sellingPrice.trim()
    if (!cleanSelling || !DECIMAL_PATTERN.test(cleanSelling)) {
      setSellingError(
        'Selling rate must be a non-negative decimal (max 2 decimals).',
      )
      valid = false
    } else {
      setSellingError(null)
    }

    const cleanGst = gstRate.trim()
    if (!cleanGst || !DECIMAL_PATTERN.test(cleanGst) || Number(cleanGst) > 100) {
      setGstError('GST rate must be between 0 and 100 (max 2 decimals).')
      valid = false
    } else {
      setGstError(null)
    }

    if (canManageCosts) {
      const cleanCost = costPrice.trim()
      if (cleanCost && !DECIMAL_PATTERN.test(cleanCost)) {
        setCostError(
          'Internal cost must be a non-negative decimal (max 2 decimals).',
        )
        valid = false
      } else {
        setCostError(null)
      }
    }

    return valid
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (submittingRef.current) {
      return
    }
    setFormError(null)
    if (!validate()) {
      focusFirstFormError(formRef.current)
      return
    }

    submittingRef.current = true
    setSubmitting(true)

    try {
      const payload: ServicePayload = {
        category_id: categoryId || null,
        unit_id: unitId || null,
        name: name.trim(),
        service_code: serviceCode.trim() || null,
        description: description.trim() || null,
        selling_price: sellingPrice.trim(),
        gst_rate: gstRate.trim(),
        sac_code: sacCode.trim() || null,
      }

      if (canManageCosts) {
        payload.cost_price = costPrice.trim() || null
      }

      await onSubmit(payload)
    } catch (error: unknown) {
      setFormError(
        error instanceof Error
          ? error.message
          : 'Unable to save service item. Please check all inputs.',
      )
      focusFirstFormError(formRef.current)
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 overflow-y-auto"
      role="dialog"
      aria-modal="true"
      aria-labelledby="service-form-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2
              id="service-form-title"
              className="text-lg font-semibold text-slate-900"
            >
              {isEdit ? 'Edit Service' : 'Add Service'}
            </h2>
            <p className="text-xs text-slate-500">
              {canManageCosts
                ? 'Company-scoped labour & service item with confidential internal cost.'
                : 'Company-scoped labour & service item (client selling rates & GST).'}
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={onClose}
            disabled={submitting}
          >
            Close
          </Button>
        </div>

        <form
          ref={formRef}
          onSubmit={(e) => void handleSubmit(e)}
          className="p-6 space-y-5 max-h-[75vh] overflow-y-auto"
          noValidate
        >
          {formError && (
            <Alert variant="error" title="Could not save service">
              {formError}
            </Alert>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <Input
                label="Service name *"
                value={name}
                onChange={(e) => {
                  setName(e.target.value)
                  if (nameError) setNameError(null)
                }}
                error={nameError ?? undefined}
                placeholder="e.g. Concealed Light Point Wiring"
                required
                disabled={submitting}
              />
            </div>

            <Input
              label="Service code"
              value={serviceCode}
              onChange={(e) => setServiceCode(e.target.value)}
              placeholder="e.g. SRV-PT-01"
              disabled={submitting}
            />

            <Input
              label="SAC code"
              value={sacCode}
              onChange={(e) => setSacCode(e.target.value)}
              placeholder="e.g. 995461"
              disabled={submitting}
            />

            <div>
              <label
                htmlFor="service-category-select"
                className="block text-sm font-medium text-slate-700 mb-1.5"
              >
                Category
              </label>
              <select
                id="service-category-select"
                value={categoryId}
                onChange={(e) => setCategoryId(e.target.value)}
                disabled={submitting}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              >
                <option value="">Uncategorized</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="service-unit-select"
                className="block text-sm font-medium text-slate-700 mb-1.5"
              >
                Measurement unit
              </label>
              <select
                id="service-unit-select"
                value={unitId}
                onChange={(e) => setUnitId(e.target.value)}
                disabled={submitting}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              >
                <option value="">No unit selected</option>
                {units.map((unit) => (
                  <option key={unit.id} value={unit.id}>
                    {unit.name} ({unit.symbol})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div
            className={`grid grid-cols-1 gap-4 ${canManageCosts ? 'sm:grid-cols-3' : 'sm:grid-cols-2'}`}
          >
            {canManageCosts && (
              <Input
                label={`Internal cost (${currencyCode})`}
                type="number"
                step="0.01"
                min="0"
                value={costPrice}
                onChange={(e) => {
                  setCostPrice(e.target.value)
                  if (costError) setCostError(null)
                }}
                onWheel={(e) => e.currentTarget.blur()}
                error={costError ?? undefined}
                placeholder="Optional (Owner/Admin)"
                disabled={submitting}
              />
            )}

            <Input
              label={`Selling rate (${currencyCode}) *`}
              type="number"
              step="0.01"
              min="0"
              value={sellingPrice}
              onChange={(e) => {
                setSellingPrice(e.target.value)
                if (sellingError) setSellingError(null)
              }}
              onWheel={(e) => e.currentTarget.blur()}
              error={sellingError ?? undefined}
              required
              disabled={submitting}
            />

            <Input
              label="GST rate (%) *"
              type="number"
              step="0.01"
              min="0"
              max="100"
              value={gstRate}
              onChange={(e) => {
                setGstRate(e.target.value)
                if (gstError) setGstError(null)
              }}
              onWheel={(e) => e.currentTarget.blur()}
              error={gstError ?? undefined}
              required
              disabled={submitting}
            />
          </div>

          <div>
            <label
              htmlFor="service-description"
              className="block text-sm font-medium text-slate-700 mb-1.5"
            >
              Scope & description
            </label>
            <textarea
              id="service-description"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Labour scope, testing deliverables, exclusions, and AI search keywords..."
              disabled={submitting}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            />
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-4">
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button type="submit" loading={submitting}>
              {isEdit ? 'Save Service' : 'Create Service'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}
