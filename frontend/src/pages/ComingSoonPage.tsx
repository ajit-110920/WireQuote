import { Link } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Card } from '@/components/ui/Card'
import { useTenant } from '@/context/tenant-context'

export interface ComingSoonPageProps {
  title: string
  description: string
}

export function ComingSoonPage({ title, description }: ComingSoonPageProps) {
  const { activeCompany, activeMembership } = useTenant()
  const companyName =
    activeCompany?.name ?? activeMembership?.company?.name ?? 'Active Company'

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {title}
          </h1>
          <span className="rounded-full bg-amber-100 px-3 py-0.5 text-xs font-semibold text-amber-900">
            Coming Soon
          </span>
        </div>

        <Card className="p-6 space-y-4">
          <p className="text-sm text-slate-700">{description}</p>
          <Alert variant="info">
            This module is scheduled for an upcoming milestone and will be
            strictly scoped to <strong>{companyName}</strong>.
          </Alert>
          <div>
            <Link
              to="/dashboard"
              className="text-sm font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
            >
              Back to Dashboard
            </Link>
          </div>
        </Card>
      </div>
    </DashboardLayout>
  )
}
