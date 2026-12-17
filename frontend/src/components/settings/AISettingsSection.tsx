import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import {
  fetchAiStatus,
  fetchAiUsage,
  runAiSmokeTest,
  updateAiSettings,
} from '@/lib/api'
import type { AISmokeTestResponse, AIStatusResponse, AIUsageResponse } from '@/types/ai'

export interface AISettingsSectionProps {
  companyId: string
  canManageCompany: boolean
  activeRole: string | null
}

function formatCost(value: string | number | null): string {
  if (value === null || value === undefined || value === '') {
    return 'Not tracked / N/A'
  }
  const num = Number(value)
  if (!Number.isFinite(num)) {
    return String(value)
  }
  return `$${num.toFixed(6)}`
}

export function AISettingsSection({
  companyId,
  canManageCompany,
  activeRole,
}: AISettingsSectionProps) {
  const { session } = useAuth()
  const accessToken = session?.access_token ?? null

  const [statusData, setStatusData] = useState<AIStatusResponse | null>(null)
  const [usageData, setUsageData] = useState<AIUsageResponse | null>(null)
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const [manualLoading, setManualLoading] = useState<boolean>(false)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [isEnabled, setIsEnabled] = useState<boolean>(true)
  const [monthlyRequestLimit, setMonthlyRequestLimit] = useState<string>('500')
  const [monthlyTokenLimit, setMonthlyTokenLimit] = useState<string>('2000000')
  const [maxConcurrentRequests, setMaxConcurrentRequests] = useState<string>('5')

  const [saving, setSaving] = useState<boolean>(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null)

  const [testing, setTesting] = useState<boolean>(false)
  const [smokeResult, setSmokeResult] = useState<AISmokeTestResponse | null>(null)
  const [smokeError, setSmokeError] = useState<string | null>(null)

  const requestKey = accessToken && companyId ? `${accessToken}:${companyId}` : null
  const loading = manualLoading || Boolean(requestKey && loadedKey !== requestKey && !loadError)

  const applyFetchedData = useCallback(
    (aiStatus: AIStatusResponse, aiUsage: AIUsageResponse, key: string) => {
      setStatusData(aiStatus)
      setUsageData(aiUsage)
      setIsEnabled(aiStatus.settings.is_ai_enabled)
      setMonthlyRequestLimit(String(aiStatus.settings.monthly_request_limit))
      setMonthlyTokenLimit(
        aiStatus.settings.monthly_token_limit !== null
          ? String(aiStatus.settings.monthly_token_limit)
          : '',
      )
      setMaxConcurrentRequests(String(aiStatus.settings.max_concurrent_requests))
      setLoadError(null)
      setLoadedKey(key)
    },
    [],
  )

  const reloadData = useCallback(async () => {
    if (!accessToken || !companyId || !requestKey) {
      return
    }
    setManualLoading(true)
    setLoadError(null)
    try {
      const [aiStatus, aiUsage] = await Promise.all([
        fetchAiStatus(accessToken, companyId),
        fetchAiUsage(accessToken, companyId, 10),
      ])
      applyFetchedData(aiStatus, aiUsage, requestKey)
    } catch (err: unknown) {
      setLoadError(
        err instanceof Error
          ? err.message
          : 'Unable to load AI infrastructure status.',
      )
    } finally {
      setManualLoading(false)
    }
  }, [accessToken, companyId, requestKey, applyFetchedData])

  useEffect(() => {
    if (!accessToken || !companyId || !requestKey) {
      return
    }
    const controller = new AbortController()
    let active = true

    Promise.all([
      fetchAiStatus(accessToken, companyId, controller.signal),
      fetchAiUsage(accessToken, companyId, 10, controller.signal),
    ])
      .then(([aiStatus, aiUsage]) => {
        if (!active) {
          return
        }
        applyFetchedData(aiStatus, aiUsage, requestKey)
      })
      .catch((err: unknown) => {
        if (!active || (err instanceof DOMException && err.name === 'AbortError')) {
          return
        }
        setLoadedKey(requestKey)
        setLoadError(
          err instanceof Error
            ? err.message
            : 'Unable to load AI infrastructure status.',
        )
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [accessToken, companyId, requestKey, applyFetchedData])

  const handleSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!canManageCompany || !accessToken) {
      return
    }
    setSaveError(null)
    setSaveSuccess(null)

    const reqLimit = Number(monthlyRequestLimit)
    const concLimit = Number(maxConcurrentRequests)
    const trimmedTok = monthlyTokenLimit.trim()
    const tokLimit = trimmedTok ? Number(trimmedTok) : null

    if (!Number.isInteger(reqLimit) || reqLimit < 0 || reqLimit > 1_000_000) {
      setSaveError('Monthly request limit must be a whole number between 0 and 1,000,000.')
      return
    }
    if (!Number.isInteger(concLimit) || concLimit < 1 || concLimit > 50) {
      setSaveError('Concurrent request limit must be a whole number between 1 and 50.')
      return
    }
    if (
      tokLimit !== null &&
      (!Number.isInteger(tokLimit) || tokLimit < 0 || tokLimit > 1_000_000_000)
    ) {
      setSaveError('Monthly token limit must be empty or a whole number between 0 and 1,000,000,000.')
      return
    }

    setSaving(true)
    try {
      await updateAiSettings(accessToken, companyId, {
        is_ai_enabled: isEnabled,
        monthly_request_limit: reqLimit,
        monthly_token_limit: tokLimit,
        clear_monthly_token_limit: tokLimit === null,
        max_concurrent_requests: concLimit,
      })
      await reloadData()
      setSaveSuccess('Company AI usage controls updated.')
    } catch (err: unknown) {
      setSaveError(
        err instanceof Error ? err.message : 'Unable to save AI settings.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleSmokeTest = async () => {
    if (!canManageCompany || !accessToken) {
      return
    }
    setSmokeError(null)
    setSmokeResult(null)
    setTesting(true)
    try {
      const result = await runAiSmokeTest(accessToken, companyId)
      setSmokeResult(result)
      await reloadData()
    } catch (err: unknown) {
      setSmokeError(
        err instanceof Error ? err.message : 'AI provider connectivity check failed.',
      )
    } finally {
      setTesting(false)
    }
  }

  const statusBadge = !statusData
    ? null
    : statusData.company_available
      ? { label: 'Available', classes: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
      : statusData.ai_enabled && statusData.provider_configured && !statusData.settings.is_ai_enabled
        ? { label: 'Paused for Company', classes: 'bg-amber-50 text-amber-800 border-amber-200' }
        : { label: 'Disabled / Unavailable', classes: 'bg-slate-100 text-slate-700 border-slate-200' }

  return (
    <Card className="p-6 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            AI Infrastructure &amp; Usage Controls
          </h2>
          <p className="text-xs text-slate-600 mt-0.5">
            Monitor provider availability, monthly tenant quotas, and concurrency limits. API credentials never leave the server.
          </p>
        </div>
        {statusBadge && (
          <span
            data-testid="ai-availability-badge"
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusBadge.classes}`}
          >
            {statusBadge.label}
          </span>
        )}
      </div>

      {loading && !statusData && (
        <p role="status" className="text-sm text-slate-600">
          Loading AI infrastructure settings...
        </p>
      )}

      {loadError && (
        <Alert variant="error" title="AI status unavailable">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{loadError}</span>
            <Button type="button" variant="outline" size="sm" onClick={() => void reloadData()}>
              Retry
            </Button>
          </div>
        </Alert>
      )}

      {statusData && usageData && (
        <>
          {statusData.unavailable_reason && (
            <Alert variant="info" title="AI Status Notice">
              {statusData.unavailable_reason}
            </Alert>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <p className="text-xs text-slate-500">Requests (This Month)</p>
              <p className="text-lg font-semibold text-slate-900 mt-0.5" data-testid="ai-requests-used">
                {usageData.summary.requests_used} / {usageData.settings.monthly_request_limit}
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                {usageData.summary.succeeded_count} succeeded · {usageData.summary.failed_count} failed
              </p>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <p className="text-xs text-slate-500">Tokens Consumed</p>
              <p className="text-lg font-semibold text-slate-900 mt-0.5" data-testid="ai-tokens-used">
                {usageData.summary.total_tokens.toLocaleString()}
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Limit:{' '}
                {usageData.settings.monthly_token_limit !== null
                  ? usageData.settings.monthly_token_limit.toLocaleString()
                  : 'No limit'}
                {(usageData.summary.reserved_tokens ?? 0) > 0
                  ? ` · ${(usageData.summary.reserved_tokens ?? 0).toLocaleString()} reserved`
                  : ''}
              </p>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <p className="text-xs text-slate-500">Active Concurrency</p>
              <p className="text-lg font-semibold text-slate-900 mt-0.5" data-testid="ai-concurrency-used">
                {usageData.summary.active_concurrent_requests} / {usageData.settings.max_concurrent_requests}
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Period start: {usageData.summary.billing_period_start}
              </p>
            </div>

            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <p className="text-xs text-slate-500">Provider &amp; Models</p>
              <p className="text-sm font-semibold text-slate-900 mt-1 capitalize">
                {statusData.provider} ({statusData.generation_model})
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Est. cost: {formatCost(usageData.summary.estimated_cost_usd)}
              </p>
            </div>
          </div>

          {!canManageCompany && (
            <p className="text-xs text-slate-500">
              Your role (<span className="capitalize">{activeRole ?? 'member'}</span>) has read-only visibility into AI limits and usage.
            </p>
          )}

          {saveError && <Alert variant="error">{saveError}</Alert>}
          {saveSuccess && <Alert variant="success">{saveSuccess}</Alert>}
          {smokeError && <Alert variant="error">{smokeError}</Alert>}
          {smokeResult && (
            <Alert variant="success" title="AI Connectivity Verified">
              Provider {smokeResult.provider} ({smokeResult.model}) responded cleanly in{' '}
              {smokeResult.duration_ms} ms.
            </Alert>
          )}

          <form onSubmit={handleSave} className="space-y-4 border-t border-slate-200 pt-4">
            <label className="inline-flex items-center gap-2 text-sm font-medium text-slate-800">
              <input
                type="checkbox"
                checked={isEnabled}
                disabled={!canManageCompany || saving}
                onChange={(e) => setIsEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-900"
              />
              Enable AI features for this company
            </label>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Input
                id="ai_monthly_request_limit"
                name="monthly_request_limit"
                type="number"
                min={0}
                max={1000000}
                step={1}
                label="Monthly request limit"
                disabled={!canManageCompany || saving}
                value={monthlyRequestLimit}
                onChange={(e) => setMonthlyRequestLimit(e.target.value)}
                onWheel={(e) => e.currentTarget.blur()}
              />
              <Input
                id="ai_monthly_token_limit"
                name="monthly_token_limit"
                type="number"
                min={0}
                max={1000000000}
                step={1}
                label="Monthly token limit (optional)"
                disabled={!canManageCompany || saving}
                value={monthlyTokenLimit}
                onChange={(e) => setMonthlyTokenLimit(e.target.value)}
                onWheel={(e) => e.currentTarget.blur()}
              />
              <Input
                id="ai_max_concurrent_requests"
                name="max_concurrent_requests"
                type="number"
                min={1}
                max={50}
                step={1}
                label="Max concurrent AI requests"
                disabled={!canManageCompany || saving}
                value={maxConcurrentRequests}
                onChange={(e) => setMaxConcurrentRequests(e.target.value)}
                onWheel={(e) => e.currentTarget.blur()}
              />
            </div>

            {canManageCompany && (
              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!statusData.company_available || testing || saving}
                  loading={testing}
                  onClick={() => void handleSmokeTest()}
                >
                  {testing ? 'Checking provider...' : 'Run Connectivity Check'}
                </Button>
                <Button type="submit" size="md" loading={saving}>
                  {saving ? 'Saving AI limits...' : 'Save AI Settings'}
                </Button>
              </div>
            )}
          </form>
        </>
      )}
    </Card>
  )
}
