import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Navbar } from '@/components/layout/Navbar'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { useAuth } from '@/context/auth-context'
import { fetchHealthStatus, getApiBaseUrl } from '@/lib/api'
import type { HealthStatus } from '@/types/health'

type ConnectionState = 'loading' | 'connected' | 'error'

export function HealthStatusPage() {
  const appName = import.meta.env.VITE_APP_NAME?.trim() || 'WireQuote'
  const apiBaseUrl = getApiBaseUrl()
  const { user, isConfigured } = useAuth()

  const [state, setState] = useState<ConnectionState>('loading')
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const applyHealthSuccess = useCallback((data: HealthStatus) => {
    setHealth(data)
    setErrorMessage(null)
    setState('connected')
  }, [])

  const applyHealthError = useCallback((error: unknown) => {
    if (error instanceof DOMException && error.name === 'AbortError') {
      return
    }
    setHealth(null)
    setState('error')
    setErrorMessage(
      error instanceof Error ? error.message : 'Unable to reach backend API',
    )
  }, [])

  const handleRecheck = useCallback(() => {
    setState('loading')
    setErrorMessage(null)
    fetchHealthStatus().then(applyHealthSuccess).catch(applyHealthError)
  }, [applyHealthSuccess, applyHealthError])

  useEffect(() => {
    const controller = new AbortController()
    fetchHealthStatus(controller.signal)
      .then(applyHealthSuccess)
      .catch(applyHealthError)
    return () => controller.abort()
  }, [applyHealthSuccess, applyHealthError])

  const statusBadgeClasses =
    state === 'connected'
      ? 'bg-emerald-100 text-emerald-800 border-emerald-200'
      : state === 'error'
        ? 'bg-red-100 text-red-800 border-red-200'
        : 'bg-amber-100 text-amber-800 border-amber-200'

  const statusLabel =
    state === 'connected'
      ? 'Backend Connected'
      : state === 'error'
        ? 'Backend Unreachable'
        : 'Checking Backend...'

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      <Navbar />

      <main className="flex-1 flex items-center justify-center p-6">
        <div className="w-full max-w-lg space-y-4">
          {!isConfigured && (
            <Alert variant="warning" title="Supabase environment not configured">
              Set <code>VITE_SUPABASE_URL</code> and{' '}
              <code>VITE_SUPABASE_PUBLISHABLE_KEY</code> in{' '}
              <code>frontend/.env</code> to enable authentication flows.
            </Alert>
          )}

          <Card className="p-6 space-y-5">
            <header className="flex items-start justify-between gap-4">
              <div>
                <h1 className="text-2xl font-semibold tracking-tight">
                  {appName}
                </h1>
                <p className="text-sm text-slate-600 mt-1">
                  System Health &amp; Authentication Entry
                </p>
              </div>
              <span
                data-testid="connection-status"
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusBadgeClasses}`}
              >
                {statusLabel}
              </span>
            </header>

            <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm space-y-2">
              <div className="flex justify-between gap-4">
                <span className="text-slate-500">API Base URL</span>
                <code className="font-mono text-xs text-slate-800">
                  {apiBaseUrl}
                </code>
              </div>

              {state === 'connected' && health && (
                <>
                  <div className="flex justify-between gap-4">
                    <span className="text-slate-500">Status</span>
                    <span className="font-medium text-emerald-700">
                      {health.status}
                    </span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-slate-500">Service</span>
                    <span className="font-medium">{health.service}</span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-slate-500">Environment</span>
                    <span className="font-medium">{health.environment}</span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-slate-500">Version</span>
                    <span className="font-medium">{health.version}</span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-slate-500">Timestamp</span>
                    <span className="font-mono text-xs text-slate-700">
                      {health.timestamp}
                    </span>
                  </div>
                </>
              )}

              {state === 'error' && errorMessage && (
                <p role="alert" className="text-red-700 pt-1">
                  {errorMessage}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3 text-sm">
                {user ? (
                  <Link
                    to="/dashboard"
                    className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
                  >
                    Go to Workspace
                  </Link>
                ) : (
                  <>
                    <Link
                      to="/login"
                      className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
                    >
                      Sign in
                    </Link>
                    <Link
                      to="/register"
                      className="font-medium text-slate-600 hover:text-slate-900"
                    >
                      Create account
                    </Link>
                  </>
                )}
              </div>

              <Button
                type="button"
                onClick={handleRecheck}
                loading={state === 'loading'}
              >
                {state === 'loading' ? 'Checking...' : 'Re-check Health'}
              </Button>
            </div>
          </Card>
        </div>
      </main>
    </div>
  )
}
