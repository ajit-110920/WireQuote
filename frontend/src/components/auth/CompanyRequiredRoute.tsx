import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'

export function CompanyRequiredRoute({ children }: { children: ReactNode }) {
  const { loading, backendLoading, backendAuth, backendError, refreshBackendAuth } =
    useAuth()

  if (loading || (backendLoading && !backendAuth)) {
    return (
      <main className="min-h-[60vh] flex items-center justify-center p-6">
        <div role="status" className="text-sm text-slate-600">
          Loading company workspace...
        </div>
      </main>
    )
  }

  if (backendError && !backendAuth) {
    return (
      <main className="min-h-[60vh] flex items-center justify-center p-6">
        <Card className="w-full max-w-md p-6 space-y-4">
          <Alert variant="error" title="Unable to load company workspace">
            {backendError}
          </Alert>
          <Button
            type="button"
            className="w-full"
            onClick={() => void refreshBackendAuth()}
          >
            Retry
          </Button>
        </Card>
      </main>
    )
  }

  const activeMemberships = (backendAuth?.memberships ?? []).filter(
    (m) => m.is_active,
  )

  if (backendAuth && activeMemberships.length === 0) {
    return <Navigate to="/onboarding" replace />
  }

  return <>{children}</>
}
