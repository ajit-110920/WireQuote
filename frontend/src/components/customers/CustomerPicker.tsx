import { useMemo, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { ApiError, createCustomer } from '@/lib/api'
import type { CustomerResponse, CustomerType } from '@/types/customer'

export interface CustomerPickerProps {
  id: string
  ariaLabel?: string
  label?: string
  accessToken: string
  companyId: string
  customers: CustomerResponse[]
  value: string
  onChange: (customerId: string, customer: CustomerResponse | null) => void
  onCustomerCreated?: (customer: CustomerResponse) => void
  disabled?: boolean
  required?: boolean
  canCreate?: boolean
  placeholder?: string
  statusBadge?: string
}

export function CustomerPicker({
  id,
  ariaLabel = 'Select customer',
  label = 'Customer',
  accessToken,
  companyId,
  customers,
  value,
  onChange,
  onCustomerCreated,
  disabled = false,
  required = false,
  canCreate = true,
  placeholder = 'Choose a customer...',
  statusBadge,
}: CustomerPickerProps) {
  const [search, setSearch] = useState('')
  const [creating, setCreating] = useState(false)
  const [showInlineForm, setShowInlineForm] = useState(false)
  const [newType, setNewType] = useState<CustomerType>('business')
  const [newName, setNewName] = useState('')
  const [newPhone, setNewPhone] = useState('')
  const [newCity, setNewCity] = useState('')
  const [newState, setNewState] = useState('')
  const [newGstin, setNewGstin] = useState('')
  const [createError, setCreateError] = useState<string | null>(null)

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return customers
    return customers.filter((c) => {
      const hay = `${c.name} ${c.business_name ?? ''} ${c.city ?? ''} ${c.state ?? ''} ${c.phone ?? ''}`.toLowerCase()
      return hay.includes(q)
    })
  }, [customers, search])

  const duplicateNameCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const c of filtered) {
      const key = `${c.name.trim().toLowerCase()}|${(c.business_name ?? '').trim().toLowerCase()}`
      counts.set(key, (counts.get(key) ?? 0) + 1)
    }
    return counts
  }, [filtered])

  const duplicateMatch = useMemo(() => {
    const needle = newName.trim().toLowerCase()
    if (needle.length < 3) return null
    return (
      customers.find(
        (c) =>
          c.name.trim().toLowerCase() === needle ||
          (c.business_name ?? '').trim().toLowerCase() === needle,
      ) ?? null
    )
  }, [customers, newName])

  const handleCreate = async () => {
    const cleaned = newName.trim()
    if (!cleaned) {
      setCreateError('Please enter a customer name.')
      return
    }
    setCreating(true)
    setCreateError(null)
    try {
      const created = await createCustomer(accessToken, companyId, {
        customer_type: newType,
        name: cleaned,
        business_name: newType === 'business' ? cleaned : null,
        phone: newPhone.trim() || null,
        city: newCity.trim() || null,
        state: newState.trim() || null,
        tax_id: newGstin.trim() || null,
        country: 'India',
      })
      onCustomerCreated?.(created)
      onChange(created.id, created)
      setShowInlineForm(false)
      setNewName('')
      setNewPhone('')
      setNewCity('')
      setNewState('')
      setNewGstin('')
      setSearch('')
    } catch (err: unknown) {
      setCreateError(
        err instanceof ApiError ? err.message : 'Unable to create customer.',
      )
    } finally {
      setCreating(false)
    }
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={id} className="block text-xs font-medium text-[#566982]">
          {label} {required && <span className="text-red-600">*</span>}
          {statusBadge && (
            <span className="ml-1.5 rounded-full bg-[#EAF1FF] px-1.5 py-0.5 text-[10px] font-medium text-[#225BDC]">
              {statusBadge}
            </span>
          )}
        </label>
        {canCreate && !disabled && (
          <button
            type="button"
            onClick={() => {
              setCreateError(null)
              setShowInlineForm((prev) => !prev)
            }}
            className="text-[11px] font-medium text-[#225BDC] hover:underline cursor-pointer"
          >
            {showInlineForm ? 'Cancel' : '+ New customer'}
          </button>
        )}
      </div>

      {customers.length > 6 && !disabled && (
        <input
          type="search"
          aria-label={`Search ${label.toLowerCase()}`}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter customers by name, city, or phone..."
          className="w-full rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] px-2.5 py-1 text-xs text-[#192943] placeholder:text-[#889AB3] focus-visible:border-[#225BDC]"
        />
      )}

      <select
        id={id}
        aria-label={ariaLabel}
        required={required}
        disabled={disabled}
        value={value}
        onChange={(e) => {
          const idVal = e.target.value
          const matched = customers.find((c) => c.id === idVal) ?? null
          onChange(idVal, matched)
        }}
        className="w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#192943] focus-visible:border-[#225BDC] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#225BDC]/20"
      >
        <option value="">{placeholder}</option>
        {filtered.map((c) => {
          const dupKey = `${c.name.trim().toLowerCase()}|${(c.business_name ?? '').trim().toLowerCase()}`
          const isDuplicateName = (duplicateNameCounts.get(dupKey) ?? 0) > 1
          const locationParts = [c.city, c.state].filter(Boolean).join(', ')
          const shortRef = isDuplicateName ? `#${c.id.slice(0, 6)}` : ''
          const contactHint = isDuplicateName && c.phone ? c.phone : ''
          const disambiguator = [locationParts, contactHint, shortRef].filter(Boolean).join(' · ')
          return (
            <option key={c.id} value={c.id}>
              {c.name}
              {c.business_name && c.business_name !== c.name ? ` (${c.business_name})` : ''}
              {disambiguator ? ` — ${disambiguator}` : ''}
            </option>
          )
        })}
      </select>

      {showInlineForm && (
        <div
          data-testid="inline-customer-form"
          className="mt-2 rounded-xl border border-[#DFE6EF] bg-[#F5F7FB] p-3 space-y-2.5"
        >
          <p className="text-xs font-semibold text-[#192943]">
            Quick add customer (keeps your quotation intact)
          </p>
          {createError && (
            <p role="alert" className="text-xs text-red-600 font-medium">
              {createError}
            </p>
          )}
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <select
              aria-label="New customer type"
              value={newType}
              onChange={(e) => setNewType(e.target.value as CustomerType)}
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            >
              <option value="business">Business</option>
              <option value="individual">Individual</option>
            </select>
            <input
              type="text"
              aria-label="New customer name"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Customer / company name *"
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            />
            <input
              type="text"
              aria-label="New customer phone"
              value={newPhone}
              onChange={(e) => setNewPhone(e.target.value)}
              placeholder="Phone (optional)"
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            />
            <input
              type="text"
              aria-label="New customer city"
              value={newCity}
              onChange={(e) => setNewCity(e.target.value)}
              placeholder="City (optional)"
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            />
            <input
              type="text"
              aria-label="New customer state"
              value={newState}
              onChange={(e) => setNewState(e.target.value)}
              placeholder="State (for GST)"
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            />
            <input
              type="text"
              aria-label="New customer GSTIN"
              value={newGstin}
              onChange={(e) => setNewGstin(e.target.value)}
              placeholder="GSTIN (optional)"
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs text-[#192943]"
            />
          </div>

          {duplicateMatch && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-[#FFF8E7] px-2.5 py-1.5 text-[11px] text-[#8C5508]">
              <span>Similar customer exists: {duplicateMatch.name}</span>
              <button
                type="button"
                className="font-semibold underline cursor-pointer"
                onClick={() => {
                  onChange(duplicateMatch.id, duplicateMatch)
                  setShowInlineForm(false)
                }}
              >
                Use existing
              </button>
            </div>
          )}

          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setShowInlineForm(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              loading={creating}
              onClick={() => void handleCreate()}
            >
              Create &amp; Select
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
