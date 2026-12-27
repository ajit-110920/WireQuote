import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Navbar } from '@/components/layout/Navbar'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'

export function AccountPage() {
  const {
    user,
    backendAuth,
    backendLoading,
    backendError,
    refreshBackendAuth,
    signOut,
  } = useAuth()
  const navigate = useNavigate()
  const [signingOut, setSigningOut] = useState(false)

  const handleSignOut = async () => {
    setSigningOut(true)
    try {
      await signOut()
      navigate('/login', { replace: true })
    } finally {
      setSigningOut(false)
    }
  }

  const verifiedAt = user?.email_confirmed_at
    ? new Date(user.email_confirmed_at).toLocaleString()
    : null

  return (
    <div className="min-h-screen bg-[#F5F7FB] text-[#192943] flex flex-col">
      <Navbar />

      <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-8 sm:px-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">
              Authenticated Account
            </h1>
            <p className="text-sm text-[#566982] mt-1">
              Supabase session and FastAPI backend JWT integration status.
            </p>
          </div>
          <Button
            variant="outline"
            loading={signingOut}
            onClick={() => void handleSignOut()}
          >
            Sign out
          </Button>
        </div>

        <Card className="p-6 space-y-4">
          <div className="flex items-center justify-between gap-4">
            <h2 className="text-base font-semibold">Supabase Identity</h2>
            <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
              {verifiedAt ? 'Email Verified' : 'Authenticated'}
            </span>
          </div>

          <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
            <div className="rounded-lg bg-[#F5F7FB] p-3 border border-[#DFE6EF]">
              <dt className="text-xs text-[#566982]">Email</dt>
              <dd className="font-medium mt-0.5 break-all">
                {user?.email ?? '—'}
              </dd>
            </div>
            <div className="rounded-lg bg-[#F5F7FB] p-3 border border-[#DFE6EF]">
              <dt className="text-xs text-[#566982]">User ID</dt>
              <dd className="font-mono text-xs mt-1 break-all">
                {user?.id ?? '—'}
              </dd>
            </div>
          </dl>
        </Card>

        <Card className="p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold">
                Backend Session Verification (<code>GET /api/v1/auth/me</code>)
              </h2>
              <p className="text-xs text-[#566982] mt-0.5">
                Verifies your Supabase JWT with FastAPI and loads active tenant
                memberships.
              </p>
            </div>

            <Button
              variant="outline"
              size="sm"
              loading={backendLoading}
              onClick={() => void refreshBackendAuth()}
            >
              {backendLoading ? 'Verifying...' : 'Refresh Session'}
            </Button>
          </div>

          {backendError && (
            <Alert variant="error" title="Backend verification issue">
              {backendError}
            </Alert>
          )}

          {backendLoading && !backendAuth && (
            <p role="status" className="text-sm text-[#566982]">
              Verifying JWT with FastAPI backend...
            </p>
          )}

          {backendAuth && (
            <div className="space-y-4">
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-4 text-sm grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div>
                  <p className="text-xs text-emerald-700">JWT Status</p>
                  <p className="font-semibold text-emerald-900">Verified</p>
                </div>
                <div>
                  <p className="text-xs text-emerald-700">Profile Name</p>
                  <p className="font-medium text-emerald-950">
                    {backendAuth.profile?.full_name || 'Not provided'}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-emerald-700">Companies Linked</p>
                  <p className="font-semibold text-emerald-900">
                    {backendAuth.memberships.length}
                  </p>
                </div>
              </div>

              {backendAuth.memberships.length === 0 ? (
                <Alert variant="info" title="No company workspace yet">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <span>
                      Your account is verified. Create your first contracting
                      company workspace to continue.
                    </span>
                    <Link
                      to="/onboarding"
                      className="font-medium text-sky-950 underline underline-offset-4"
                    >
                      Set up company
                    </Link>
                  </div>
                </Alert>
              ) : (
                <ul className="divide-y divide-slate-200 rounded-lg border border-[#DFE6EF]">
                  {backendAuth.memberships.map((membership) => (
                    <li
                      key={membership.id}
                      className="flex items-center justify-between gap-4 px-4 py-3 text-sm"
                    >
                      <span className="font-medium">
                        {membership.company?.name ?? membership.company_id}
                      </span>
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium capitalize text-slate-700">
                        {membership.role}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </Card>

        <div className="text-sm text-[#566982]">
          <Link
            to="/health"
            className="font-medium text-[#192943] underline underline-offset-4 hover:text-slate-700"
          >
            View Backend Health Check
          </Link>
        </div>
      </main>
    </div>
  )
}
