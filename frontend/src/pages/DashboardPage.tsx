import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import { fetchQuotationDashboardMetrics } from '@/lib/api'
import type { QuotationDashboardMetricsResponse } from '@/types/quotation'

function formatDashMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  return `${currencyCode} ${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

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
  const { user, backendAuth, session } = useAuth()
  const {
    activeCompanyId,
    activeCompany,
    activeMembership,
    activeRole,
    canManageCompany,
    companyLoading,
    companyError,
    logoUrl,
    refreshCompany,
  } = useTenant()

  const accessToken = session?.access_token ?? null
  const companyName =
    activeCompany?.name ?? activeMembership?.company?.name ?? 'Your Company'

  const [metrics, setMetrics] =
    useState<QuotationDashboardMetricsResponse | null>(null)
  const [metricsLoadedKey, setMetricsLoadedKey] = useState('')
  const metricsKey =
    accessToken && activeCompanyId ? `${activeCompanyId}:${accessToken.slice(-8)}` : ''
  const metricsLoading = Boolean(metricsKey) && metricsLoadedKey !== metricsKey

  useEffect(() => {
    if (!accessToken || !activeCompanyId || !metricsKey) return
    const controller = new AbortController()
    fetchQuotationDashboardMetrics(accessToken, activeCompanyId, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setMetrics(res)
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setMetrics(null)
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setMetricsLoadedKey(metricsKey)
        }
      })
    return () => controller.abort()
  }, [accessToken, activeCompanyId, metricsKey])

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-center gap-3.5">
            {logoUrl ? (
              <img
                src={logoUrl}
                alt={`${companyName} logo`}
                className="h-12 w-12 rounded-xl border border-[#DFE6EF] bg-white object-contain p-1"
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
              <h1 className="text-2xl font-semibold tracking-tight text-[#192943]">
                {companyName}
              </h1>
              <p className="text-sm text-[#566982]">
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
            className="inline-flex items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-[#F5F7FB] transition-colors"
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
            <p role="status" className="text-sm text-[#566982]">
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
                <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3">
                  <dt className="text-xs text-[#566982]">Default Currency</dt>
                  <dd className="font-semibold mt-0.5">
                    {activeCompany.currency_code}
                  </dd>
                </div>
                <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3">
                  <dt className="text-xs text-[#566982]">Default Tax Rate</dt>
                  <dd className="font-semibold mt-0.5">
                    {activeCompany.default_tax_rate}%
                  </dd>
                </div>
                <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3">
                  <dt className="text-xs text-[#566982]">Quote Prefix</dt>
                  <dd className="font-mono font-semibold mt-0.5">
                    {activeCompany.quote_prefix}
                  </dd>
                </div>
                <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-3">
                  <dt className="text-xs text-[#566982]">Company Logo</dt>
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
            <h2 className="text-base font-semibold text-[#192943]">
              Workspace Modules
            </h2>
            <p className="text-sm text-[#566982]">
              Access active company tools and preview upcoming quotation and
              catalog modules.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            {WORKSPACE_MODULES.map((mod) => (
              <Card key={mod.to} className="p-5 flex flex-col justify-between gap-4">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-[#192943]">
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
                  <p className="text-xs text-[#566982] leading-relaxed">
                    {mod.description}
                  </p>
                </div>

                <Link
                  to={mod.to}
                  className="text-xs font-medium text-slate-700 underline underline-offset-4 hover:text-[#192943]"
                >
                  {mod.cta}
                </Link>
              </Card>
            ))}
          </div>
        </section>

        {metricsLoading && !metrics && (
          <Card className="p-5">
            <p role="status" className="text-xs text-[#566982]">
              Loading live quotation metrics...
            </p>
          </Card>
        )}

        {metrics && (
          <section className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-[#192943]">
                  Quotation Pipeline &amp; Collections Overview
                </h2>
                <p className="text-xs text-[#566982]">
                  Authoritative company metrics as of {metrics.business_date} (superseded and archived quotations excluded from active totals).
                </p>
              </div>
              {metrics.counts.acceptance_rate_pct !== null &&
                metrics.counts.acceptance_rate_pct !== undefined && (
                  <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-900">
                    Acceptance Rate: {metrics.counts.acceptance_rate_pct}%
                  </span>
                )}
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              {[
                { label: 'Active Quotes', value: metrics.counts.total_quotations },
                { label: 'Drafts', value: metrics.counts.draft_count },
                { label: 'Sent', value: metrics.counts.sent_count },
                { label: 'Accepted', value: metrics.counts.accepted_count },
                { label: 'Rejected / Expired', value: metrics.counts.rejected_count + metrics.counts.expired_count },
                { label: 'Past Validity (Sent)', value: metrics.counts.overdue_sent_count },
              ].map((stat) => (
                <Card key={stat.label} className="p-3.5">
                  <div className="text-[11px] text-[#566982]">{stat.label}</div>
                  <div className="text-xl font-bold text-[#192943] mt-1">
                    {stat.value}
                  </div>
                </Card>
              ))}
            </div>

            {metrics.currency_metrics.length > 0 && (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {metrics.currency_metrics.map((cm) => (
                  <Card key={cm.currency_code} className="p-4 space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-semibold text-[#192943]">
                        {cm.currency_code} Financial Summary
                      </h3>
                      <span className="text-[11px] text-[#566982]">
                        {cm.quoted_count} quoted • {cm.accepted_count} accepted
                      </span>
                    </div>
                    <dl className="grid grid-cols-2 gap-3 text-xs">
                      <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-2.5">
                        <dt className="text-[#566982]">Quoted Value (Sent + Outcomes)</dt>
                        <dd className="font-semibold text-[#192943] mt-0.5">
                          {formatDashMoney(cm.quoted_value, cm.currency_code)}
                        </dd>
                      </div>
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-2.5">
                        <dt className="text-emerald-800">
                          Accepted Quotation Value (Not Realized Revenue)
                        </dt>
                        <dd className="font-semibold text-emerald-950 mt-0.5">
                          {formatDashMoney(cm.accepted_value, cm.currency_code)}
                        </dd>
                      </div>
                      <div className="rounded-lg border border-[#DFE6EF] bg-[#F5F7FB] p-2.5">
                        <dt className="text-[#566982]">Total Payments Received</dt>
                        <dd className="font-semibold text-[#192943] mt-0.5">
                          {formatDashMoney(cm.total_received, cm.currency_code)}
                        </dd>
                      </div>
                      <div className="rounded-lg border border-amber-200 bg-amber-50 p-2.5">
                        <dt className="text-amber-900">Outstanding Balance</dt>
                        <dd className="font-semibold text-amber-950 mt-0.5">
                          {formatDashMoney(cm.outstanding_balance, cm.currency_code)}
                        </dd>
                      </div>
                    </dl>
                  </Card>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <Card className="p-4 space-y-3">
                <h3 className="text-sm font-semibold text-[#192943]">
                  Recent Quotations
                </h3>
                {metrics.recent_quotations.length === 0 ? (
                  <p className="text-xs text-[#566982]">No quotations created yet.</p>
                ) : (
                  <div className="divide-y divide-slate-100 text-xs">
                    {metrics.recent_quotations.map((q) => (
                      <div key={q.id} className="py-2 flex items-center justify-between gap-2">
                        <div>
                          <Link
                            to={`/quotations/${q.id}`}
                            className="font-mono font-semibold text-amber-800 hover:underline"
                          >
                            {q.quotation_number}
                          </Link>
                          <div className="text-slate-700">
                            {q.title} • {q.customer_name}
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="font-semibold text-[#192943]">
                            {formatDashMoney(q.grand_total, q.currency_code)}
                          </div>
                          <div className="capitalize text-[#566982]">{q.status}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              <Card className="p-4 space-y-3">
                <h3 className="text-sm font-semibold text-[#192943]">
                  Monthly Quotation Trend &amp; Activity
                </h3>
                {metrics.monthly_trends.length === 0 ? (
                  <p className="text-xs text-[#566982]">
                    Monthly quotation trend data will populate as quotes are created.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="min-w-full text-xs">
                      <thead>
                        <tr className="border-b border-[#DFE6EF] text-left text-[#566982]">
                          <th className="py-1.5 pr-3">Month</th>
                          <th className="py-1.5 pr-3">Currency</th>
                          <th className="py-1.5 pr-3 text-right">Quotes</th>
                          <th className="py-1.5 pr-3 text-right">Quoted</th>
                          <th className="py-1.5 text-right">Accepted</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {metrics.monthly_trends.map((m) => (
                          <tr key={`${m.month}-${m.currency_code}`}>
                            <td className="py-1.5 pr-3 font-medium">{m.month}</td>
                            <td className="py-1.5 pr-3">{m.currency_code}</td>
                            <td className="py-1.5 pr-3 text-right">
                              {m.quotation_count} ({m.accepted_count} acc.)
                            </td>
                            <td className="py-1.5 pr-3 text-right">
                              {formatDashMoney(m.quoted_value, m.currency_code)}
                            </td>
                            <td className="py-1.5 text-right font-medium text-emerald-800">
                              {formatDashMoney(m.accepted_value, m.currency_code)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            </div>
          </section>
        )}
      </div>
    </DashboardLayout>
  )
}
