import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '@/context/auth-context'
import { sanitizeRedirectPath } from '@/lib/redirects'

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { session, loading } = useAuth()
  const location = useLocation()

  if (loading) {
    return (
      <main className="min-h-[60vh] flex items-center justify-center p-6">
        <div role="status" className="text-sm text-slate-600">
          Verifying your session...
        </div>
      </main>
    )
  }

  if (!session) {
    const requestedPath = sanitizeRedirectPath(
      `${location.pathname}${location.search}`,
      '/account',
    )
    const loginUrl = `/login?next=${encodeURIComponent(requestedPath)}`
    return <Navigate to={loginUrl} replace />
  }

  return <>{children}</>
}
