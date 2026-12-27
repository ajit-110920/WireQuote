import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { AISettingsSection } from '@/components/settings/AISettingsSection'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useTenant } from '@/context/tenant-context'
import { validateLogoFile } from '@/lib/storage'
import type { CompanyResponse, CompanyUpdatePayload } from '@/types/auth'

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

const TIMEZONE_OPTIONS = [
  'Asia/Kolkata',
  'UTC',
  'Asia/Dubai',
  'Asia/Singapore',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
]

interface CompanySettingsFormProps {
  company: CompanyResponse
  canManageCompany: boolean
  activeRole: string | null
  logoUrl: string | null
  onUpdateCompany: (payload: CompanyUpdatePayload) => Promise<CompanyResponse>
  onUploadLogo: (file: File) => Promise<CompanyResponse>
  onRemoveLogo: () => Promise<CompanyResponse>
}

function CompanySettingsForm({
  company,
  canManageCompany,
  activeRole,
  logoUrl,
  onUpdateCompany,
  onUploadLogo,
  onRemoveLogo,
}: CompanySettingsFormProps) {
  const [name, setName] = useState(company.name)
  const [email, setEmail] = useState(company.email ?? '')
  const [phone, setPhone] = useState(company.phone ?? '')
  const [address, setAddress] = useState(company.address ?? '')
  const [website, setWebsite] = useState(company.website ?? '')
  const [taxId, setTaxId] = useState(company.tax_id ?? '')
  const [currencyCode, setCurrencyCode] = useState(company.currency_code)
  const [defaultTaxRate, setDefaultTaxRate] = useState(
    String(company.default_tax_rate ?? 0),
  )
  const [quotePrefix, setQuotePrefix] = useState(company.quote_prefix)
  const [timezone, setTimezone] = useState(company.timezone || 'Asia/Kolkata')
  const [terms, setTerms] = useState(company.terms_and_conditions ?? '')

  const [nameError, setNameError] = useState<string | null>(null)
  const [taxError, setTaxError] = useState<string | null>(null)
  const [prefixError, setPrefixError] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [localPreviewUrl, setLocalPreviewUrl] = useState<string | null>(null)
  const [logoError, setLogoError] = useState<string | null>(null)
  const [logoSuccess, setLogoSuccess] = useState<string | null>(null)
  const [uploadingLogo, setUploadingLogo] = useState(false)
  const [removingLogo, setRemovingLogo] = useState(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    return () => {
      if (localPreviewUrl) {
        URL.revokeObjectURL(localPreviewUrl)
      }
    }
  }, [localPreviewUrl])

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

  const handleProfileSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canManageCompany) {
      return
    }
    setSaveError(null)
    setSaveSuccess(null)

    if (!validate()) {
      return
    }

    setSaving(true)
    try {
      await onUpdateCompany({
        name: name.trim(),
        email: email.trim() || null,
        phone: phone.trim() || null,
        address: address.trim() || null,
        website: website.trim() || null,
        tax_id: taxId.trim() || null,
        currency_code: currencyCode,
        default_tax_rate: Number(defaultTaxRate),
        quote_prefix: quotePrefix.trim(),
        timezone,
        terms_and_conditions: terms.trim() || null,
      })
      setSaveSuccess('Company profile updated.')
    } catch (error: unknown) {
      setSaveError(
        error instanceof Error
          ? error.message
          : 'Unable to update company profile.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleFileSelect = (event: ChangeEvent<HTMLInputElement>) => {
    setLogoError(null)
    setLogoSuccess(null)
    const file = event.target.files?.[0] ?? null

    if (localPreviewUrl) {
      URL.revokeObjectURL(localPreviewUrl)
      setLocalPreviewUrl(null)
    }

    if (!file) {
      setSelectedFile(null)
      return
    }

    const validationError = validateLogoFile(file)
    if (validationError) {
      setSelectedFile(null)
      setLogoError(validationError)
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      return
    }

    setSelectedFile(file)
    if (typeof URL.createObjectURL === 'function') {
      setLocalPreviewUrl(URL.createObjectURL(file))
    }
  }

  const handleLogoUpload = async () => {
    if (!canManageCompany || !selectedFile) {
      return
    }
    setLogoError(null)
    setLogoSuccess(null)
    setUploadingLogo(true)
    try {
      await onUploadLogo(selectedFile)
      setSelectedFile(null)
      if (localPreviewUrl) {
        URL.revokeObjectURL(localPreviewUrl)
        setLocalPreviewUrl(null)
      }
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
      setLogoSuccess('Company logo updated in private storage.')
    } catch (error: unknown) {
      setLogoError(
        error instanceof Error
          ? error.message
          : 'Failed to upload company logo. Previous logo remains intact.',
      )
    } finally {
      setUploadingLogo(false)
    }
  }

  const handleLogoRemove = async () => {
    if (!canManageCompany || !company.logo_path) {
      return
    }
    setLogoError(null)
    setLogoSuccess(null)
    setRemovingLogo(true)
    try {
      await onRemoveLogo()
      setLogoSuccess('Company logo removed.')
    } catch (error: unknown) {
      setLogoError(
        error instanceof Error ? error.message : 'Failed to remove logo.',
      )
    } finally {
      setRemovingLogo(false)
    }
  }

  const previewSrc = localPreviewUrl ?? logoUrl

  return (
    <div className="space-y-6">
      {!canManageCompany && (
        <Alert variant="info" title="Read-only access">
          Your role in this company is{' '}
          <strong className="capitalize">{activeRole ?? 'member'}</strong>. Only
          company owners and admins can edit company details or upload a logo.
        </Alert>
      )}

      {/* Company Logo Section */}
      <Card className="p-6 space-y-4">
        <div>
          <h2 className="text-base font-semibold">Company Branding Logo</h2>
          <p className="text-xs text-[#566982] mt-0.5">
            Stored privately per company. Accepts PNG, JPEG, or WebP up to 2 MB.
          </p>
        </div>

        {logoError && <Alert variant="error">{logoError}</Alert>}
        {logoSuccess && <Alert variant="success">{logoSuccess}</Alert>}

        <div className="flex flex-wrap items-center gap-5">
          {previewSrc ? (
            <img
              src={previewSrc}
              alt={`${company.name} logo preview`}
              className="h-20 w-20 rounded-xl border border-[#DFE6EF] bg-white object-contain p-1.5"
            />
          ) : (
            <div
              aria-label="No logo uploaded"
              className="flex h-20 w-20 items-center justify-center rounded-xl border border-dashed border-slate-300 bg-[#F5F7FB] text-xs text-[#566982] text-center p-2"
            >
              No logo
            </div>
          )}

          {canManageCompany && (
            <div className="space-y-2.5 flex-1 min-w-[220px]">
              <div>
                <label
                  htmlFor="company-logo-input"
                  className="block text-xs font-medium text-slate-700 mb-1"
                >
                  Select logo image (PNG, JPEG, or WebP, max 2 MB)
                </label>
                <input
                  ref={fileInputRef}
                  id="company-logo-input"
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={handleFileSelect}
                  className="block w-full text-xs text-[#566982] file:mr-3 file:rounded-lg file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-slate-800 hover:file:bg-[#F5F7FB] cursor-pointer"
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  disabled={!selectedFile}
                  loading={uploadingLogo}
                  onClick={() => void handleLogoUpload()}
                >
                  {uploadingLogo ? 'Uploading...' : 'Upload Logo'}
                </Button>

                {company.logo_path && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    loading={removingLogo}
                    onClick={() => void handleLogoRemove()}
                  >
                    {removingLogo ? 'Removing...' : 'Remove Logo'}
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      </Card>

      {/* Company Profile Form */}
      <Card className="p-6 space-y-5">
        <h2 className="text-base font-semibold">Company Profile &amp; Defaults</h2>

        {saveError && <Alert variant="error">{saveError}</Alert>}
        {saveSuccess && <Alert variant="success">{saveSuccess}</Alert>}

        <form
          onSubmit={(e) => void handleProfileSubmit(e)}
          noValidate
          className="space-y-4"
        >
          <Input
            label="Company name"
            name="name"
            required
            disabled={!canManageCompany}
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={nameError}
          />

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Business email"
              type="email"
              name="email"
              disabled={!canManageCompany}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <Input
              label="Phone"
              type="tel"
              name="phone"
              disabled={!canManageCompany}
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
          </div>

          <Input
            label="Business address"
            name="address"
            disabled={!canManageCompany}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Website"
              type="url"
              name="website"
              disabled={!canManageCompany}
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
            />
            <Input
              label="Tax / Business Registration ID"
              name="tax_id"
              disabled={!canManageCompany}
              value={taxId}
              onChange={(e) => setTaxId(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label
                htmlFor="settings_currency_code"
                className="block text-sm font-medium text-slate-800"
              >
                Currency
              </label>
              <select
                id="settings_currency_code"
                name="currency_code"
                disabled={!canManageCompany}
                value={currencyCode}
                onChange={(e) => setCurrencyCode(e.target.value)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] shadow-xs disabled:bg-slate-100 disabled:text-[#566982] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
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
              disabled={!canManageCompany}
              value={defaultTaxRate}
              onChange={(e) => setDefaultTaxRate(e.target.value)}
              error={taxError}
            />

            <Input
              label="Quote prefix"
              name="quote_prefix"
              required
              disabled={!canManageCompany}
              value={quotePrefix}
              onChange={(e) => setQuotePrefix(e.target.value)}
              error={prefixError}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="settings_timezone"
              className="block text-sm font-medium text-slate-800"
            >
              Company Business Timezone
            </label>
            <select
              id="settings_timezone"
              name="timezone"
              disabled={!canManageCompany}
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] shadow-xs disabled:bg-slate-100 disabled:text-[#566982] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            >
              {TIMEZONE_OPTIONS.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
            <p className="text-xs text-[#566982]">
              Used for authoritative quotation validity date expiry checks and business-day defaults.
            </p>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="settings_terms"
              className="block text-sm font-medium text-slate-800"
            >
              Default quotation terms &amp; conditions
            </label>
            <textarea
              id="settings_terms"
              name="terms_and_conditions"
              rows={3}
              disabled={!canManageCompany}
              value={terms}
              onChange={(e) => setTerms(e.target.value)}
              className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-slate-400 shadow-xs disabled:bg-slate-100 disabled:text-[#566982] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
            />
          </div>

          {canManageCompany && (
            <div className="flex justify-end pt-2">
              <Button type="submit" size="lg" loading={saving}>
                {saving ? 'Saving changes...' : 'Save Company Profile'}
              </Button>
            </div>
          )}
        </form>
      </Card>
    </div>
  )
}

export function CompanySettingsPage() {
  const {
    activeCompany,
    activeRole,
    canManageCompany,
    companyLoading,
    companyError,
    logoUrl,
    refreshCompany,
    updateCompany,
    uploadLogo,
    removeLogo,
  } = useTenant()

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#192943]">
            Company Settings
          </h1>
          <p className="text-sm text-[#566982] mt-1">
            Manage branding, tax defaults, and company profile details for your
            active tenant workspace.
          </p>
        </div>

        {companyError && (
          <Alert variant="error" title="Unable to load company settings">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span>{companyError}</span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void refreshCompany()}
              >
                Retry
              </Button>
            </div>
          </Alert>
        )}

        {companyLoading && !activeCompany && (
          <Card className="p-6">
            <p role="status" className="text-sm text-[#566982]">
              Loading company settings...
            </p>
          </Card>
        )}

        {activeCompany && (
          <CompanySettingsForm
            key={activeCompany.id}
            company={activeCompany}
            canManageCompany={canManageCompany}
            activeRole={activeRole}
            logoUrl={logoUrl}
            onUpdateCompany={updateCompany}
            onUploadLogo={uploadLogo}
            onRemoveLogo={removeLogo}
          />
        )}

        <Card className="p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-[#192943]">
              Quotation Document Templates &amp; Letterheads
            </h2>
            <p className="text-xs text-[#566982] mt-0.5">
              Customize PDF and Word quotation layouts, letterhead images, authorized signatures, colors, and terms.
            </p>
          </div>
          <Link
            to="/settings/document-templates"
            className="inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-[#F5F7FB]"
          >
            Manage Document Templates
          </Link>
        </Card>

        {activeCompany && (
          <AISettingsSection
            key={`ai-${activeCompany.id}`}
            companyId={activeCompany.id}
            canManageCompany={canManageCompany}
            activeRole={activeRole}
          />
        )}
      </div>
    </DashboardLayout>
  )
}
