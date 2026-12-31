import { useRef, useState, type FormEvent } from 'react'
import { focusFirstFormError } from '@/lib/formFocus'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import type {
  MaterialCategoryResponse,
  MaterialPayload,
  MaterialResponse,
  MaterialUnitResponse,
} from '@/types/material'

export interface MaterialFormModalProps {
  initialMaterial: MaterialResponse | null
  categories: MaterialCategoryResponse[]
  units: MaterialUnitResponse[]
  currencyCode: string
  canManageCosts: boolean
  onClose: () => void
  onSubmit: (payload: MaterialPayload) => Promise<void>
}

const DECIMAL_PATTERN = /^\d+(\.\d{1,2})?$/

export function MaterialFormModal({
  initialMaterial,
  categories,
  units,
  currencyCode,
  canManageCosts,
  onClose,
  onSubmit,
}: MaterialFormModalProps) {
  const isEdit = initialMaterial !== null

  const [name, setName] = useState(initialMaterial?.name ?? '')
  const [materialCode, setMaterialCode] = useState(
    initialMaterial?.material_code ?? '',
  )
  const [categoryId, setCategoryId] = useState(
    initialMaterial?.category_id ?? '',
  )
  const [unitId, setUnitId] = useState(initialMaterial?.unit_id ?? '')
  const [brand, setBrand] = useState(initialMaterial?.brand ?? '')
  const [modelNumber, setModelNumber] = useState(
    initialMaterial?.model_number ?? '',
  )
  const [hsnCode, setHsnCode] = useState(initialMaterial?.hsn_code ?? '')
  const [specifications, setSpecifications] = useState(
    initialMaterial?.specifications ?? '',
  )
  const [description, setDescription] = useState(
    initialMaterial?.description ?? '',
  )
  const [purchasePrice, setPurchasePrice] = useState(
    initialMaterial?.purchase_price ?? '',
  )
  const [sellingPrice, setSellingPrice] = useState(
    initialMaterial?.selling_price ?? '0.00',
  )
  const [gstRate, setGstRate] = useState(initialMaterial?.gst_rate ?? '18.00')

  const [nameError, setNameError] = useState<string | null>(null)
  const [purchaseError, setPurchaseError] = useState<string | null>(null)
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
      setNameError('Material name must be between 2 and 160 characters.')
      valid = false
    } else {
      setNameError(null)
    }

    const cleanSelling = sellingPrice.trim()
    if (!cleanSelling || !DECIMAL_PATTERN.test(cleanSelling)) {
      setSellingError('Selling price must be a non-negative decimal (max 2 decimals).')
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
      const cleanPurchase = purchasePrice.trim()
      if (cleanPurchase && !DECIMAL_PATTERN.test(cleanPurchase)) {
        setPurchaseError(
          'Purchase price must be a non-negative decimal (max 2 decimals).',
        )
        valid = false
      } else {
        setPurchaseError(null)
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
      const payload: MaterialPayload = {
        category_id: categoryId || null,
        unit_id: unitId || null,
        name: name.trim(),
        material_code: materialCode.trim() || null,
        brand: brand.trim() || null,
        model_number: modelNumber.trim() || null,
        specifications: specifications.trim() || null,
        description: description.trim() || null,
        selling_price: sellingPrice.trim(),
        gst_rate: gstRate.trim(),
        hsn_code: hsnCode.trim() || null,
      }

      if (canManageCosts) {
        payload.purchase_price = purchasePrice.trim() || null
      }

      await onSubmit(payload)
    } catch (error: unknown) {
      setFormError(
        error instanceof Error
          ? error.message
          : 'Unable to save material details.',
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
      aria-labelledby="material-form-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2
              id="material-form-title"
              className="text-lg font-semibold text-slate-900"
            >
              {isEdit ? 'Edit Material' : 'Add Material'}
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Monetary fields use exact decimal precision in {currencyCode}.
            </p>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Close
          </Button>
        </div>

        <form
          ref={formRef}
          onSubmit={(e) => void handleSubmit(e)}
          noValidate
          className="p-6 space-y-5 max-h-[75vh] overflow-y-auto"
        >
          {formError && <Alert variant="error">{formError}</Alert>}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Material name"
              name="name"
              required
              placeholder="e.g. 2.5 sqmm FR Copper Wire"
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                if (nameError) setNameError(null)
              }}
              error={nameError}
            />

            <Input
              label="SKU / Material code"
              name="material_code"
              placeholder="e.g. WIRE-FR-2.5"
              value={materialCode}
              onChange={(e) => setMaterialCode(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="material-category"
                className="block text-sm font-medium text-slate-800"
              >
                Category
              </label>
              <select
                id="material-category"
                value={categoryId}
                onChange={(e) => setCategoryId(e.target.value)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
              >
                <option value="">Uncategorized</option>
                {categories.map((cat) => (
                  <option key={cat.id} value={cat.id}>
                    {cat.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="material-unit"
                className="block text-sm font-medium text-slate-800"
              >
                Unit of measure
              </label>
              <select
                id="material-unit"
                value={unitId}
                onChange={(e) => setUnitId(e.target.value)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-amber-500 focus:outline-none focus:ring-2 focus:ring-amber-500/20"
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

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Input
              label="Brand"
              name="brand"
              placeholder="e.g. Polycab"
              value={brand}
              onChange={(e) => setBrand(e.target.value)}
            />
            <Input
              label="Model number"
              name="model_number"
              placeholder="e.g. PC-FR-25"
              value={modelNumber}
              onChange={(e) => setModelNumber(e.target.value)}
            />
            <Input
              label="HSN code"
              name="hsn_code"
              placeholder="e.g. 8544"
              value={hsnCode}
              onChange={(e) => setHsnCode(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {canManageCosts && (
              <Input
                label={`Purchase price (${currencyCode})`}
                name="purchase_price"
                inputMode="decimal"
                placeholder="0.00"
                value={purchasePrice}
                onChange={(e) => {
                  setPurchasePrice(e.target.value)
                  if (purchaseError) setPurchaseError(null)
                }}
                error={purchaseError}
              />
            )}
            <Input
              label={`Selling price (${currencyCode})`}
              name="selling_price"
              inputMode="decimal"
              required
              placeholder="0.00"
              value={sellingPrice}
              onChange={(e) => {
                setSellingPrice(e.target.value)
                if (sellingError) setSellingError(null)
              }}
              error={sellingError}
            />
            <Input
              label="GST rate (%)"
              name="gst_rate"
              inputMode="decimal"
              required
              placeholder="18.00"
              value={gstRate}
              onChange={(e) => {
                setGstRate(e.target.value)
                if (gstError) setGstError(null)
              }}
              error={gstError}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="material-specifications"
              className="block text-sm font-medium text-slate-800"
            >
              Specifications
            </label>
            <textarea
              id="material-specifications"
              rows={2}
              placeholder="Voltage rating, core count, breaking capacity, insulation type"
              value={specifications}
              onChange={(e) => setSpecifications(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="material-description"
              className="block text-sm font-medium text-slate-800"
            >
              Description
            </label>
            <textarea
              id="material-description"
              rows={2}
              placeholder="Usage context or installation notes"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            />
          </div>

          <div className="flex items-center justify-end gap-3 border-t border-slate-200 pt-4">
            <Button variant="outline" onClick={onClose} disabled={submitting}>
              Cancel
            </Button>
            <Button type="submit" loading={submitting}>
              {submitting
                ? 'Saving...'
                : isEdit
                  ? 'Save Material'
                  : 'Create Material'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}
