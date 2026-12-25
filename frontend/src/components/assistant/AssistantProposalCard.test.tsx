import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

afterEach(() => {
  cleanup()
})
import { AssistantProposalCard } from '@/components/assistant/AssistantProposalCard'
import type { AssistantProposalResponse } from '@/types/assistant'

const SAMPLE_PROPOSAL: AssistantProposalResponse = {
  id: 'prop-1',
  conversation_id: 'conv-1',
  target_quotation_id: 'q-1',
  expected_quotation_version: 2,
  action_batch: [
    {
      action_type: 'apply_discount',
      summary: 'Apply 5% quotation-level discount.',
      requires_confirmation: true,
      current_value: '0 (none)',
      proposed_value: '5% (percentage)',
    },
  ],
  preview_summary: {
    previous_total: 'INR 10,000.00',
    updated_total: 'INR 9,500.00',
    financial_difference: 'INR -500.00',
    currency_code: 'INR',
    affected_items: [],
    warnings: ['Manual rates remain unchanged.'],
    assumptions: [],
    preserves_manual_rates: true,
  },
  status: 'pending',
}

describe('AssistantProposalCard', () => {
  it('displays financial preview, diff, warnings and triggers accept/reject', () => {
    const onResolve = vi.fn()
    render(
      <AssistantProposalCard
        proposal={SAMPLE_PROPOSAL}
        canEdit={true}
        busy={false}
        onResolve={onResolve}
      />,
    )

    expect(screen.getByText(/INR 10,000\.00/)).toBeInTheDocument()
    expect(screen.getByText(/INR 9,500\.00/)).toBeInTheDocument()
    expect(screen.getByText(/INR -500\.00/)).toBeInTheDocument()
    expect(screen.getByText(/Manual rates remain unchanged\./)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Accept Changes' }))
    expect(onResolve).toHaveBeenCalledWith('accept')

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(onResolve).toHaveBeenCalledWith('reject')
  })

  it('hides edit controls for read-only viewer and shows Undo when accepted', () => {
    const { rerender } = render(
      <AssistantProposalCard
        proposal={SAMPLE_PROPOSAL}
        canEdit={false}
        busy={false}
        onResolve={vi.fn()}
      />,
    )
    expect(screen.queryByRole('button', { name: 'Accept Changes' })).not.toBeInTheDocument()

    rerender(
      <AssistantProposalCard
        proposal={{ ...SAMPLE_PROPOSAL, status: 'saved' }}
        canEdit={true}
        busy={false}
        onResolve={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: 'Undo Change' })).toBeInTheDocument()

    rerender(
      <AssistantProposalCard
        proposal={{ ...SAMPLE_PROPOSAL, status: 'undone' }}
        canEdit={true}
        busy={false}
        onResolve={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: 'Redo Change' })).toBeInTheDocument()
  })
})
