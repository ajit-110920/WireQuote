import { useRef, useState, type FormEvent } from 'react'
import { focusFirstFormError } from '@/lib/formFocus'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import type {
  CustomerCreatePayload,
  CustomerResponse,
  CustomerType,
} from '@/types/customer'

export interface CustomerFormModalProps {
  initialCustomer: CustomerResponse | null
  onClose: () => void
  onSubmit: (payload: CustomerCreatePayload) => Promise<void>
}

export function CustomerFormModal({
  initialCustomer,
  onClose,
  onSubmit,
}: CustomerFormModalProps) {
  const isEdit = initialCustomer !== null

  const [customerType, setCustomerType] = useState<CustomerType>(
    initialCustomer?.customer_type ?? 'individual',
  )
  const [name, setName] = useState(initialCustomer?.name ?? '')
  const [businessName, setBusinessName] = useState(
    initialCustomer?.business_name ?? '',
  )
  const [contactPerson, setContactPerson] = useState(
    initialCustomer?.contact_person ?? '',
  )
  const [email, setEmail] = useState(initialCustomer?.email ?? '')
  const [phone, setPhone] = useState(initialCustomer?.phone ?? '')
  const [alternatePhone, setAlternatePhone] = useState(
    initialCustomer?.alternate_phone ?? '',
  )
  const [taxId, setTaxId] = useState(initialCustomer?.tax_id ?? '')
  const [billingAddress, setBillingAddress] = useState(
    initialCustomer?.billing_address ?? '',
  )
  const [siteAddress, setSiteAddress] = useState(
    initialCustomer?.site_address ?? '',
  )
  const [city, setCity] = useState(initialCustomer?.city ?? '')
  const [stateName, setStateName] = useState(initialCustomer?.state ?? '')
  const [postalCode, setPostalCode] = useState(
    initialCustomer?.postal_code ?? '',
  )
  const [country, setCountry] = useState(initialCustomer?.country ?? 'India')
  const [notes, setNotes] = useState(initialCustomer?.notes ?? '')

  const [nameError, setNameError] = useState<string | null>(null)
  const [emailError, setEmailError] = useState<string | null>(null)
  const [countryError, setCountryError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)
  const formRef = useRef<HTMLFormElement | null>(null)

  const validate = (): boolean => {
    let valid = true
    const cleanName = name.trim()
    if (!cleanName || cleanName.length > 160) {
      setNameError('Customer name is required (max 160 characters).')
      valid = false
    } else {
      setNameError(null)
    }

    const cleanEmail = email.trim()
    if (cleanEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setEmailError('Enter a valid email address.')
      valid = false
    } else {
      setEmailError(null)
    }

    const cleanCountry = country.trim()
    if (!cleanCountry) {
      setCountryError('Country is required.')
      valid = false
    } else {
      setCountryError(null)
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
      await onSubmit({
        customer_type: customerType,
        name: name.trim(),
        business_name: businessName.trim() || null,
        contact_person: contactPerson.trim() || null,
        email: email.trim() || null,
        phone: phone.trim() || null,
        alternate_phone: alternatePhone.trim() || null,
        tax_id: taxId.trim() || null,
        billing_address: billingAddress.trim() || null,
        site_address: siteAddress.trim() || null,
        city: city.trim() || null,
        state: stateName.trim() || null,
        postal_code: postalCode.trim() || null,
        country: country.trim() || 'India',
        notes: notes.trim() || null,
      })
    } catch (error: unknown) {
      setFormError(
        error instanceof Error
          ? error.message
          : 'Unable to save customer details.',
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
      aria-labelledby="customer-form-title"
    >
      <div className="w-full max-w-2xl rounded-xl border border-slate-200 bg-white shadow-xl my-8">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2
              id="customer-form-title"
              className="text-lg font-semibold text-slate-900"
            >
              {isEdit ? 'Edit Customer' : 'Add Customer'}
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Only customer name and type are required. All other fields are
              optional.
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

          {/* Customer Type */}
          <div className="space-y-1.5">
            <span className="block text-sm font-medium text-slate-800">
              Customer type
            </span>
            <div className="grid grid-cols-2 gap-3">
              {(['individual', 'business'] as const).map((typeOption) => (
                <button
                  key={typeOption}
                  type="button"
                  onClick={() => setCustomerType(typeOption)}
                  aria-pressed={customerType === typeOption}
                  className={`rounded-lg border px-3 py-2 text-sm font-medium capitalize transition-colors cursor-pointer ${
                    customerType === typeOption
                      ? 'border-slate-900 bg-slate-900 text-white'
                      : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {typeOption}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label={
                customerType === 'business'
                  ? 'Primary customer / display name'
                  : 'Customer name'
              }
              name="name"
              required
              placeholder={
                customerType === 'business'
                  ? 'e.g. Apex Tech Park'
                  : 'e.g. Aarav Mehta'
              }
              value={name}
              onChange={(e) => {
                setName(e.target.value)
                if (nameError) setNameError(null)
              }}
              error={nameError}
            />

            <Input
              label="Business name"
              name="business_name"
              placeholder="Registered company / firm name"
              value={businessName}
              onChange={(e) => setBusinessName(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Contact person"
              name="contact_person"
              placeholder="Site or billing contact"
              value={contactPerson}
              onChange={(e) => setContactPerson(e.target.value)}
            />
            <Input
              label="Email"
              type="email"
              name="email"
              placeholder="client@example.com"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value)
                if (emailError) setEmailError(null)
              }}
              error={emailError}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Input
              label="Phone"
              type="tel"
              name="phone"
              placeholder="+91 98000 00000"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
            <Input
              label="Alternate phone"
              type="tel"
              name="alternate_phone"
              placeholder="Optional secondary number"
              value={alternatePhone}
              onChange={(e) => setAlternatePhone(e.target.value)}
            />
            <Input
              label="Tax / GST ID"
              name="tax_id"
              placeholder="Optional GSTIN / Tax ID"
              value={taxId}
              onChange={(e) => setTaxId(e.target.value)}
            />
          </div>

          <div className="space-y-4">
            <Input
              label="Billing address"
              name="billing_address"
              placeholder="Office or billing street address"
              value={billingAddress}
              onChange={(e) => setBillingAddress(e.target.value)}
            />

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="customer-site-address"
                  className="block text-sm font-medium text-slate-800"
                >
                  Site address
                </label>
                <button
                  type="button"
                  onClick={() => setSiteAddress(billingAddress)}
                  className="text-xs font-medium text-slate-600 underline underline-offset-2 hover:text-slate-900 cursor-pointer"
                >
                  Copy from billing address
                </button>
              </div>
              <input
                id="customer-site-address"
                name="site_address"
                placeholder="Electrical installation / job site address"
                value={siteAddress}
                onChange={(e) => setSiteAddress(e.target.value)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
            <Input
              label="City"
              name="city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
            />
            <Input
              label="State"
              name="state"
              value={stateName}
              onChange={(e) => setStateName(e.target.value)}
            />
            <Input
              label="Postal code"
              name="postal_code"
              value={postalCode}
              onChange={(e) => setPostalCode(e.target.value)}
            />
            <Input
              label="Country"
              name="country"
              required
              value={country}
              onChange={(e) => setCountry(e.target.value)}
              error={countryError}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="customer-notes"
              className="block text-sm font-medium text-slate-800"
            >
              Notes
            </label>
            <textarea
              id="customer-notes"
              name="notes"
              rows={2}
              placeholder="Site access notes, preferred contact times, or billing instructions"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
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
                  ? 'Save Customer'
                  : 'Create Customer'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  )
}
