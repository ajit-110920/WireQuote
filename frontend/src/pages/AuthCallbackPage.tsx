import { Link, Navigate, useLocation, useSearchParams } from 'react-router-dom'
import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/Alert'
import { useAuth } from '@/context/auth-context'
import { parseAuthUrlError, sanitizeRedirectPath } from '@/lib/redirects'

export function AuthCallbackPage() {
  const { session, loading, authEvent } = useAuth()
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const urlError = parseAuthUrlError(location.search, location.hash)
  const linkType = searchParams.get('type')
  const nextPath = sanitizeRedirectPath(searchParams.get('next'), '/dashboard')

  if (urlError) {
    return (
      <AuthLayout
        title="Authentication link error"
        subtitle="The link may have expired or already been used."
      >
        <Alert variant="error" title="Could not complete verification">
          {urlError}
        </Alert>
        <div className="flex flex-col gap-2">
          <Link
            to="/login"
            className="inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
          >
            Go to Sign in
          </Link>
          <Link
            to="/register"
            className="inline-flex w-full items-center justify-center rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-800 hover:bg-slate-50"
          >
            Back to Registration
          </Link>
        </div>
      </AuthLayout>
    )
  }

  if (loading) {
    return (
      <AuthLayout
        title="Completing sign-in"
        subtitle="Finalizing your authentication session."
      >
        <p role="status" className="text-sm text-slate-600">
          Verifying authentication callback...
        </p>
      </AuthLayout>
    )
  }

  if (authEvent === 'PASSWORD_RECOVERY' || linkType === 'recovery') {
    return <Navigate to="/reset-password" replace />
  }

  if (session) {
    return <Navigate to={nextPath} replace />
  }

  return (
    <AuthLayout
      title="Email verification incomplete"
      subtitle="No active session was established from this link."
    >
      <Alert variant="info">
        Your link may have expired or already been confirmed. Try signing in
        with your email and password, or request a new verification email from
        the sign-in page.
      </Alert>
      <Link
        to="/login"
        className="inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
      >
        Continue to Sign in
      </Link>
    </AuthLayout>
  )
}
