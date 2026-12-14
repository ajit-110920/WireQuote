import { Link } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'

const WORKSPACE_MODULES = [
  {
    to: '/customers',
    title: 'Customers',
    status: 'Active' as const,
    cta: 'Open Customers',
    description:
      'Manage builders, commercial clients, and project site contacts per company.',
  },
  {
    to: '/quotations',
    title: 'Quotations',
    status: 'Active' as const,
    cta: 'Open Quotations',
    description:
      'Create sectioned electrical quotations with customer snapshots, GST breakdown, and atomic quote numbering.',
  },
  {
    to: '/products',
    title: 'Products & Materials',
    status: 'Active' as const,
    cta: 'Open Materials Catalogue',
    description:
      'Company-specific electrical work items, cable/switchgear catalogs, and historical rates.',
  },
  {
    to: '/services',
    title: 'Labour & Services',
    status: 'Active' as const,
    cta: 'Open Services Catalogue',
    description:
      'Company-specific electrical installation tasks, labour rates, SAC codes, and internal cost tracking.',
  },
]

export function DashboardPage() {
  const { user, backendAuth } = useAuth()
  const {
    activeCompany,
    activeMembership,
    activeRole,
    canManageCompany,
    companyLoading,
    companyError,
    logoUrl,
    refreshCompany,
  } = useTenant()

  const companyName =
    activeCompany?.name ?? activeMembership?.company?.name ?? 'Your Company'

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-center gap-3.5">
            {logoUrl ? (
              <img
                src={logoUrl}
                alt={`${companyName} logo`}
                className="h-12 w-12 rounded-xl border border-slate-200 bg-white object-contain p-1"
              />
            ) : (
              <span
                aria-hidden="true"
                className="inline-flex h-12 w-12 items-center justify-center rounded-xl border border-amber-200 bg-amber-100 text-lg font-semibold text-amber-900"
              >
                {companyName.charAt(0).toUpperCase() || 'W'}
              </span>
            )}
            <div>
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
                {companyName}
              </h1>
              <p className="text-sm text-slate-600">
                Signed in as{' '}
                <span className="font-medium text-slate-800">
                  {backendAuth?.profile?.full_name || user?.email}
                </span>{' '}
                • Role:{' '}
                <span className="capitalize font-medium text-slate-800">
                  {activeRole ?? 'member'}
                </span>
              </p>
            </div>
          </div>

          <Link
            to="/settings/company"
            className="inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50 transition-colors"
          >
            {canManageCompany ? 'Manage Company Settings' : 'View Company Profile'}
          </Link>
        </div>

        {companyError && (
          <Alert variant="error" title="Could not load active company details">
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

        {companyLoading && !activeCompany ? (
          <Card className="p-6">
            <p role="status" className="text-sm text-slate-600">
              Loading company profile...
            </p>
          </Card>
        ) : (
          activeCompany && (
            <Card className="p-6 space-y-4">
              <div className="flex items-center justify-between gap-4">
                <h2 className="text-base font-semibold">
                  Active Workspace Configuration
                </h2>
                <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                  Tenant Isolated
                </span>
              </div>

              <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <dt className="text-xs text-slate-500">Default Currency</dt>
                  <dd className="font-semibold mt-0.5">
                    {activeCompany.currency_code}
                  </dd>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <dt className="text-xs text-slate-500">Default Tax Rate</dt>
                  <dd className="font-semibold mt-0.5">
                    {activeCompany.default_tax_rate}%
                  </dd>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <dt className="text-xs text-slate-500">Quote Prefix</dt>
                  <dd className="font-mono font-semibold mt-0.5">
                    {activeCompany.quote_prefix}
                  </dd>
                </div>
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <dt className="text-xs text-slate-500">Company Logo</dt>
                  <dd className="font-medium mt-0.5">
                    {activeCompany.logo_path ? 'Uploaded' : 'Not configured'}
                  </dd>
                </div>
              </dl>
            </Card>
          )
        )}

        <section className="space-y-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Workspace Modules
            </h2>
            <p className="text-sm text-slate-600">
              Access active company tools and preview upcoming quotation and
              catalog modules.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            {WORKSPACE_MODULES.map((mod) => (
              <Card key={mod.to} className="p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">
                      {mod.title}
                    </h3>
                    <span
                      className={
                        mod.status === 'Active'
                          ? 'rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-900'
                          : 'rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900'
                      }
                    >
                      {mod.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 leading-relaxed">
                    {mod.description}
                  </p>
                </div>

                <Link
                  to={mod.to}
                  className="text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-slate-900"
                >
                  {mod.cta}
                </Link>
              </Card>
            ))}
          </div>
        </section>
      </div>
    </DashboardLayout>
  )
}
