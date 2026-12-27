import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Navbar } from '@/components/layout/Navbar'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useTenant } from '@/context/tenant-context'

const CURRENCY_OPTIONS = [
  'USD',
  'AUD',
  'GBP',
  'EUR',
  'CAD',
  'NZD',
  'SGD',
  'JPY',
  'INR',
]

export function OnboardingPage() {
  const { memberships, createAndSelectCompany } = useTenant()
  const navigate = useNavigate()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [phone, setPhone] = useState('')
  const [address, setAddress] = useState('')
  const [website, setWebsite] = useState('')
  const [taxId, setTaxId] = useState('')
  const [currencyCode, setCurrencyCode] = useState('USD')
  const [defaultTaxRate, setDefaultTaxRate] = useState('0')
  const [quotePrefix, setQuotePrefix] = useState('WQ-')
  const [terms, setTerms] = useState('')

  const [nameError, setNameError] = useState<string | null>(null)
  const [taxError, setTaxError] = useState<string | null>(null)
  const [prefixError, setPrefixError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const submittingRef = useRef(false)

  const validate = (): boolean => {
    let valid = true
    const cleanName = name.trim()
    if (cleanName.length < 2 || cleanName.length > 160) {
      setNameError('Company name must be between 2 and 160 characters.')
      valid = false
    } else {
      setNameError(null)
    }

    const parsedTax = Number(defaultTaxRate)
    if (Number.isNaN(parsedTax) || parsedTax < 0 || parsedTax > 100) {
      setTaxError('Default tax rate must be between 0 and 100.')
      valid = false
    } else {
      setTaxError(null)
    }

    const cleanPrefix = quotePrefix.trim()
    if (cleanPrefix.length < 1 || cleanPrefix.length > 16) {
      setPrefixError('Quote prefix must be between 1 and 16 characters.')
      valid = false
    } else {
      setPrefixError(null)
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
      return
    }

    submittingRef.current = true
    setSubmitting(true)

    try {
      await createAndSelectCompany({
        name: name.trim(),
        email: email.trim() || null,
        phone: phone.trim() || null,
        address: address.trim() || null,
        website: website.trim() || null,
        tax_id: taxId.trim() || null,
        currency_code: currencyCode,
        default_tax_rate: Number(defaultTaxRate),
        quote_prefix: quotePrefix.trim(),
        terms_and_conditions: terms.trim() || null,
      })
      navigate('/dashboard', { replace: true })
    } catch (error: unknown) {
      setFormError(
        error instanceof Error
          ? error.message
          : 'Unable to register company. Please try again.',
      )
    } finally {
      submittingRef.current = false
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-[#F5F7FB] text-[#192943] flex flex-col">
      <Navbar />

      <main className="mx-auto w-full max-w-2xl flex-1 px-4 py-8 sm:px-6">
        <Card className="p-6 sm:p-8 space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1">
              <h1 className="text-2xl font-semibold tracking-tight">
                Set up your contracting company
              </h1>
              <p className="text-sm text-[#566982]">
                Create an isolated company workspace. You will be assigned as
                the company owner.
              </p>
            </div>
            {memberships.length > 0 && (
              <Link
                to="/dashboard"
                className="text-sm font-medium text-slate-700 underline underline-offset-4 hover:text-[#192943]"
              >
                Back to Dashboard
              </Link>
            )}
          </div>

          {formError && <Alert variant="error">{formError}</Alert>}

          <form
            onSubmit={(e) => void handleSubmit(e)}
            noValidate
            className="space-y-5"
          >
            <Input
              label="Company name"
              name="name"
              placeholder="e.g. Summit Electrical Contractors"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              error={nameError}
            />

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Business email"
                type="email"
                name="email"
                placeholder="quotes@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
              <Input
                label="Phone"
                type="tel"
                name="phone"
                placeholder="+1 555 0100"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </div>

            <Input
              label="Business address"
              name="address"
              placeholder="Street address, city, state/region, postal code"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
            />

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Website"
                type="url"
                name="website"
                placeholder="https://example.com"
                value={website}
                onChange={(e) => setWebsite(e.target.value)}
              />
              <Input
                label="Tax / Business Registration ID"
                name="tax_id"
                placeholder="Optional tax or license ID"
                value={taxId}
                onChange={(e) => setTaxId(e.target.value)}
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="space-y-1.5">
                <label
                  htmlFor="currency_code"
                  className="block text-sm font-medium text-slate-800"
                >
                  Currency
                </label>
                <select
                  id="currency_code"
                  name="currency_code"
                  value={currencyCode}
                  onChange={(e) => setCurrencyCode(e.target.value)}
                  className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
                >
                  {CURRENCY_OPTIONS.map((code) => (
                    <option key={code} value={code}>
                      {code}
                    </option>
                  ))}
                </select>
              </div>

              <Input
                label="Default tax rate (%)"
                type="number"
                name="default_tax_rate"
                min="0"
                max="100"
                step="0.01"
                value={defaultTaxRate}
                onChange={(e) => setDefaultTaxRate(e.target.value)}
                error={taxError}
              />

              <Input
                label="Quote prefix"
                name="quote_prefix"
                required
                value={quotePrefix}
                onChange={(e) => setQuotePrefix(e.target.value)}
                error={prefixError}
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="terms_and_conditions"
                className="block text-sm font-medium text-slate-800"
              >
                Default quotation terms &amp; conditions
              </label>
              <textarea
                id="terms_and_conditions"
                name="terms_and_conditions"
                rows={3}
                placeholder="Optional payment terms, validity period, or electrical compliance notes"
                value={terms}
                onChange={(e) => setTerms(e.target.value)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-slate-400 shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
              />
            </div>

            <div className="flex justify-end pt-2">
              <Button type="submit" size="lg" loading={submitting}>
                {submitting ? 'Creating company...' : 'Create Company Workspace'}
              </Button>
            </div>
          </form>
        </Card>
      </main>
    </div>
  )
}
