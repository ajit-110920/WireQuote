import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import type {
  RateConfidenceCategory,
  RateSuggestionResult,
  RateTrendPoint,
} from '@/types/rateSuggestion'

function confidenceStyle(category: RateConfidenceCategory): {
  label: string
  className: string
} {
  switch (category) {
    case 'high':
      return { label: 'High Confidence', className: 'bg-emerald-50 text-emerald-800 border-emerald-200' }
    case 'medium':
      return { label: 'Medium Confidence', className: 'bg-sky-50 text-sky-800 border-sky-200' }
    case 'low':
      return { label: 'Low Confidence', className: 'bg-amber-50 text-amber-800 border-amber-200' }
    default:
      return {
        label: 'Insufficient Evidence',
        className: 'bg-slate-100 text-slate-700 border-slate-300',
      }
  }
}

function TrendSparkline({ points }: { points: RateTrendPoint[] }) {
  if (points.length < 2) return null
  const vals = points.map((p) => Number(p.normalized_unit_rate))
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1
  const w = 110
  const h = 24
  const coords = vals
    .map((v, idx) => {
      const x = (idx / (vals.length - 1)) * w
      const y = h - ((v - min) / span) * (h - 4) - 2
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
  return (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      aria-label="Historical rate movement trend"
      className="inline-block"
    >
      <polyline
        fill="none"
        stroke="#0f766e"
        strokeWidth="1.75"
        points={coords}
      />
    </svg>
  )
}

export function RateSuggestionBadgeCard({
  result,
  currencyCode,
  onAccept,
  onDismiss,
  onUndo,
  canUndo = false,
}: {
  result: RateSuggestionResult
  currencyCode: string
  onAccept: (rate: string) => void
  onDismiss: () => void
  onUndo?: () => void
  canUndo?: boolean
}) {
  const [showEvidence, setShowEvidence] = useState(false)
  const badge = confidenceStyle(result.confidence_category)

  return (
    <div
      data-testid={`rate-suggestion-card-${result.query_index}`}
      className="rounded-md border border-slate-200 bg-slate-50 p-2.5 text-xs space-y-2"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`rounded border px-1.5 py-0.5 font-medium ${badge.className}`}>
            {badge.label}
          </span>
          {result.suggested_rate ? (
            <span className="font-semibold text-slate-900">
              Suggested: {currencyCode} {result.suggested_rate}
            </span>
          ) : (
            <span className="font-medium text-amber-800">Manual rate required</span>
          )}
          {result.suggested_range_low && result.suggested_range_high && (
            <span className="text-slate-600">
              Range: {result.suggested_range_low} – {result.suggested_range_high}
            </span>
          )}
          {result.catalogue_rate && (
            <span className="text-slate-500">Catalogue: {result.catalogue_rate}</span>
          )}
          <span className="text-slate-500">
            Evidence: {result.comparable_evidence_count} ({result.accepted_evidence_count} accepted)
          </span>
          {result.trend_points.length >= 2 && <TrendSparkline points={result.trend_points} />}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {result.suggested_rate && !result.scope_blocked && (
            <Button
              type="button"
              size="sm"
              onClick={() => onAccept(result.suggested_rate as string)}
            >
              Accept Rate
            </Button>
          )}
          {canUndo && onUndo && (
            <Button type="button" variant="outline" size="sm" onClick={onUndo}>
              Undo
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setShowEvidence((prev) => !prev)}
          >
            {showEvidence ? 'Hide Evidence' : 'View Evidence'}
          </Button>
          <Button type="button" variant="outline" size="sm" onClick={onDismiss}>
            Dismiss
          </Button>
        </div>
      </div>

      {/* Confidential owner/admin-only profitability summary */}
      {result.profitability && (
        <div
          data-testid={`rate-profitability-${result.query_index}`}
          className={`rounded border px-2 py-1 text-[11px] ${
            result.profitability.below_cost_warning ||
            result.profitability.current_rate_below_cost_warning
              ? 'border-rose-200 bg-rose-50 text-rose-900'
              : 'border-emerald-200 bg-emerald-50 text-emerald-900'
          }`}
        >
          Internal Cost: {currencyCode} {result.profitability.known_cost}
          {result.profitability.suggested_gross_margin_pct !== null && (
            <> · Est. Margin: {result.profitability.suggested_gross_margin_pct}%</>
          )}
          {result.profitability.suggested_markup_pct !== null && (
            <> · Markup: {result.profitability.suggested_markup_pct}%</>
          )}
          {result.profitability.target_margin_price !== null && (
            <> · Target Price: {currencyCode} {result.profitability.target_margin_price}</>
          )}
          {result.profitability.below_cost_warning && (
            <strong className="ml-2">Below known cost!</strong>
          )}
        </div>
      )}

      {result.reasons.length > 0 && (
        <p className="text-[11px] text-slate-600">{result.reasons.join(' ')}</p>
      )}
      {result.warnings.length > 0 && (
        <ul className="list-disc pl-4 text-[11px] text-amber-800 space-y-0.5">
          {result.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}

      {showEvidence && (
        <div className="space-y-1.5 border-t border-slate-200 pt-2 text-[11px]">
          {result.evidence.length === 0 ? (
            <p className="text-slate-500">No compatible historical evidence rows found.</p>
          ) : (
            <div className="space-y-1">
              {result.evidence.map((ev, idx) => (
                <div
                  key={`${ev.source_id}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded bg-white border border-slate-200 px-2 py-1"
                >
                  <div>
                    <strong className="text-slate-800">{ev.source_reference || ev.source_type}</strong>
                    {ev.evidence_date && <span className="text-slate-500"> · {ev.evidence_date}</span>}
                    <span className="text-slate-600"> — {ev.status_reliability_label}</span>
                    {ev.is_outlier && <span className="ml-1 text-rose-700">(Outlier downweighted)</span>}
                    {ev.is_stale && <span className="ml-1 text-amber-700">(Stale)</span>}
                  </div>
                  <div className="font-mono font-semibold text-slate-900">
                    {ev.currency_code} {ev.normalized_unit_rate} / {ev.unit || 'unit'}
                  </div>
                </div>
              ))}
            </div>
          )}
          {result.rejected_evidence.length > 0 && (
            <div className="text-[10px] text-slate-500">
              Rejected incompatible evidence ({result.rejected_evidence.length}):{' '}
              {result.rejected_evidence.map((r) => r.reason).slice(0, 3).join(' | ')}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
