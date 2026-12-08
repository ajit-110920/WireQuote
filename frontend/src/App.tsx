import { useCallback, useEffect, useState } from 'react'
import { fetchHealthStatus, getApiBaseUrl } from '@/lib/api'
import type { HealthStatus } from '@/types/health'

type ConnectionState = 'loading' | 'connected' | 'error'

export function App() {
  const appName = import.meta.env.VITE_APP_NAME?.trim() || 'WireQuote'
  const apiBaseUrl = getApiBaseUrl()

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
    <main className="min-h-screen bg-slate-50 text-slate-900 flex items-center justify-center p-6">
      <section className="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
        <header className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">{appName}</h1>
            <p className="text-sm text-slate-600 mt-1">
              Phase 1 Foundation &amp; System Health Check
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

        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleRecheck}
            disabled={state === 'loading'}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
          >
            {state === 'loading' ? 'Checking...' : 'Re-check Health'}
          </button>
        </div>
      </section>
    </main>
  )
}

export default App
