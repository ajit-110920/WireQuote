import { Button } from '@/components/ui/Button'
import type { AssistantProposalResponse } from '@/types/assistant'

interface AssistantProposalCardProps {
  proposal: AssistantProposalResponse
  canEdit: boolean
  busy: boolean
  onResolve: (action: 'accept' | 'reject' | 'undo' | 'redo') => void
}

export function AssistantProposalCard({
  proposal,
  canEdit,
  busy,
  onResolve,
}: AssistantProposalCardProps) {
  const preview = proposal.preview_summary ?? {}
  const affected = preview.affected_items ?? []
  const warnings = preview.warnings ?? []
  const assumptions = preview.assumptions ?? []

  return (
    <div
      data-testid="assistant-proposal-card"
      className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">
            Proposed Quotation Change
          </p>
          <p className="text-xs text-slate-600">
            Status:{' '}
            <span className="font-semibold capitalize text-slate-900">
              {proposal.status}
            </span>
          </p>
        </div>
        {preview.previous_total && preview.updated_total && (
          <div className="rounded-lg border border-amber-200 bg-white px-3 py-1.5 text-right text-xs">
            <div className="text-slate-500">
              {preview.previous_total} →{' '}
              <span className="font-semibold text-slate-900">
                {preview.updated_total}
              </span>
            </div>
            {preview.financial_difference && (
              <div className="font-medium text-amber-900">
                Diff: {preview.financial_difference}
              </div>
            )}
          </div>
        )}
      </div>

      <ul className="space-y-1.5 text-sm text-slate-800">
        {proposal.action_batch.map((act, idx) => (
          <li
            key={`${act.action_type}-${idx}`}
            className="rounded-lg border border-amber-100 bg-white px-3 py-2"
          >
            <p className="font-medium text-slate-900">{act.summary}</p>
            {(act.current_value || act.proposed_value) && (
              <p className="mt-0.5 text-xs text-slate-600">
                {act.current_value ? `Current: ${act.current_value}` : ''}
                {act.current_value && act.proposed_value ? ' · ' : ''}
                {act.proposed_value ? `Proposed: ${act.proposed_value}` : ''}
              </p>
            )}
          </li>
        ))}
      </ul>

      {affected.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-amber-200 bg-white">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-slate-600">
              <tr>
                <th className="px-3 py-1.5 text-left font-semibold">Item</th>
                <th className="px-3 py-1.5 text-left font-semibold">Field</th>
                <th className="px-3 py-1.5 text-left font-semibold">Current</th>
                <th className="px-3 py-1.5 text-left font-semibold">Proposed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {affected.map((item, idx) => (
                <tr key={`${item.item_id ?? item.name}-${idx}`}>
                  <td className="px-3 py-1.5 font-medium text-slate-900">
                    {item.name}
                  </td>
                  <td className="px-3 py-1.5 text-slate-600">{item.field}</td>
                  <td className="px-3 py-1.5 text-slate-600">
                    {item.current_value ?? '—'}
                  </td>
                  <td className="px-3 py-1.5 font-medium text-slate-900">
                    {item.proposed_value ?? '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(warnings.length > 0 || assumptions.length > 0) && (
        <div className="space-y-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700">
          {warnings.map((w, i) => (
            <p key={`w-${i}`} className="text-amber-800">
              Warning: {w}
            </p>
          ))}
          {assumptions.map((a, i) => (
            <p key={`a-${i}`} className="text-slate-600">
              Assumption: {a}
            </p>
          ))}
        </div>
      )}

      {canEdit && proposal.status === 'pending' && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Button
            type="button"
            disabled={busy}
            onClick={() => onResolve('accept')}
          >
            Accept Changes
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={busy}
            onClick={() => onResolve('reject')}
          >
            Reject
          </Button>
        </div>
      )}

      {canEdit &&
        (proposal.status === 'accepted' ||
          proposal.status === 'applied' ||
          proposal.status === 'saved') && (
          <div className="flex flex-wrap gap-2 pt-1">
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => onResolve('undo')}
            >
              Undo Change
            </Button>
          </div>
        )}

      {canEdit && proposal.status === 'undone' && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Button
            type="button"
            variant="secondary"
            disabled={busy}
            onClick={() => onResolve('redo')}
          >
            Redo Change
          </Button>
        </div>
      )}
    </div>
  )
}
