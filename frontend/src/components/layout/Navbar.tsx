import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { BrandMark } from '@/components/ui/BrandMark'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'

export function Navbar() {
  const appName = import.meta.env.VITE_APP_NAME?.trim() || 'WireQuote'
  const { user, backendAuth, loading, signOut } = useAuth()
  const navigate = useNavigate()
  const [signingOut, setSigningOut] = useState(false)

  const hasCompany = (backendAuth?.memberships ?? []).some((m) => m.is_active)
  const workspaceHref = hasCompany ? '/dashboard' : '/onboarding'

  const handleSignOut = async () => {
    setSigningOut(true)
    try {
      await signOut()
      navigate('/login', { replace: true })
    } finally {
      setSigningOut(false)
    }
  }

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
        <div className="flex items-center gap-6">
          <Link
            to="/"
            className="inline-flex items-center gap-2.5 text-base font-semibold tracking-tight text-slate-900"
          >
            <BrandMark />
            <span>{appName}</span>
          </Link>

          <nav aria-label="Primary navigation" className="hidden sm:flex items-center gap-4 text-sm">
            <Link
              to="/health"
              className="text-slate-600 hover:text-slate-900 transition-colors"
            >
              System Health
            </Link>
            {user && (
              <>
                <Link
                  to={workspaceHref}
                  className="text-slate-600 hover:text-slate-900 transition-colors"
                >
                  {hasCompany ? 'Dashboard' : 'Onboarding'}
                </Link>
                <Link
                  to="/account"
                  className="text-slate-600 hover:text-slate-900 transition-colors"
                >
                  Account
                </Link>
              </>
            )}
          </nav>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          {loading ? (
            <span className="text-xs text-slate-500">Checking session...</span>
          ) : user ? (
            <>
              <span className="hidden md:inline text-xs text-slate-600 truncate max-w-[200px]">
                {user.email}
              </span>
              <Link
                to={workspaceHref}
                className="sm:hidden text-xs font-medium text-slate-700 hover:text-slate-900 px-2 py-1"
              >
                {hasCompany ? 'Dashboard' : 'Onboarding'}
              </Link>
              <Button
                variant="outline"
                size="sm"
                loading={signingOut}
                onClick={() => void handleSignOut()}
              >
                Sign out
              </Button>
            </>
          ) : (
            <>
              <Link
                to="/login"
                className="rounded-lg px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100 transition-colors"
              >
                Sign in
              </Link>
              <Link
                to="/register"
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-800 transition-colors"
              >
                Create account
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
