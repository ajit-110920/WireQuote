import type { ReactNode } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '@/context/auth-context'
import { sanitizeRedirectPath } from '@/lib/redirects'

export function PublicOnlyRoute({ children }: { children: ReactNode }) {
  const { session, loading } = useAuth()
  const [searchParams] = useSearchParams()

  if (loading) {
    return (
      <main className="min-h-[60vh] flex items-center justify-center p-6">
        <div role="status" className="text-sm text-slate-600">
          Checking session...
        </div>
      </main>
    )
  }

  if (session) {
    const nextPath = sanitizeRedirectPath(searchParams.get('next'), '/dashboard')
    return <Navigate to={nextPath} replace />
  }

  return <>{children}</>
}
