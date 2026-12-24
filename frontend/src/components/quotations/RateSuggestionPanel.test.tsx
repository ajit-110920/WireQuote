import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { RateSuggestionBadgeCard } from './RateSuggestionPanel'
import type { RateSuggestionResult } from '@/types/rateSuggestion'

function makeResult(overrides: Partial<RateSuggestionResult> = {}): RateSuggestionResult {
  return {
    query_index: 0,
    item_type: 'material',
    catalogue_item_id: 'mat-1',
    description: '4 Core 16 sq mm XLPE Armoured Cable',
    currency_code: 'INR',
    normalized_unit: 'mtr',
    suggested_rate: '465.00',
    suggested_range_low: '455.00',
    suggested_range_high: '470.00',
    catalogue_rate: '450.00',
    current_quotation_rate: '440.00',
    historical_median: '462.50',
    weighted_median: '465.00',
    latest_comparable_rate: '470.00',
    comparable_evidence_count: 3,
    accepted_evidence_count: 2,
    outlier_count: 0,
    stale_evidence_count: 0,
    confidence_category: 'high',
    evidence_oldest_date: '2026-09-01',
    evidence_latest_date: '2026-12-01',
    price_movement_pct: '3.30',
    catalogue_vs_historical_pct: '-2.70',
    scope_blocked: false,
    requires_manual_rate: false,
    reasons: ['Weighted median of 3 comparable rates.'],
    warnings: [],
    evidence: [
      {
        source_type: 'accepted_quotation',
        source_id: 'q-1',
        source_reference: 'WQ-26-27-0010',
        evidence_date: '2026-12-01',
        description: '4C 16 sq mm cable',
        unit: 'Mtr',
        quantity: '100',
        normalized_unit_rate: '470.00',
        original_unit_rate: '470.00',
        currency_code: 'INR',
        status_reliability_label: 'Accepted customer quotation',
        spec_similarity: 1,
        recency_weight: 0.92,
        total_weight: 0.92,
        is_outlier: false,
        is_stale: false,
        notes: [],
      },
    ],
    rejected_evidence: [
      {
        source_type: 'issued_quotation',
        source_reference: 'WQ-USD',
        reason: 'Currency mismatch: evidence is USD, requested INR.',
      },
    ],
    trend_points: [
      { evidence_date: '2026-09-01', normalized_unit_rate: '455.00', source_type: 'issued_quotation' },
      { evidence_date: '2026-12-01', normalized_unit_rate: '470.00', source_type: 'accepted_quotation' },
    ],
    profitability: null,
    ...overrides,
  }
}

describe('RateSuggestionBadgeCard', () => {
  afterEach(() => cleanup())

  it('displays confidence, range, evidence toggle, trend sparkline, and triggers accept/dismiss/undo', () => {
    const onAccept = vi.fn()
    const onDismiss = vi.fn()
    const onUndo = vi.fn()

    render(
      <RateSuggestionBadgeCard
        result={makeResult()}
        currencyCode="INR"
        onAccept={onAccept}
        onDismiss={onDismiss}
        onUndo={onUndo}
        canUndo
      />,
    )

    expect(screen.getByText('High Confidence')).toBeTruthy()
    expect(screen.getByText(/Suggested: INR 465.00/)).toBeTruthy()
    expect(screen.getByLabelText('Historical rate movement trend')).toBeTruthy()
    expect(screen.queryByTestId('rate-profitability-0')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'View Evidence' }))
    expect(screen.getByText('WQ-26-27-0010')).toBeTruthy()
    expect(screen.getByText(/Currency mismatch/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Accept Rate' }))
    expect(onAccept).toHaveBeenCalledWith('465.00')
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(onUndo).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(onDismiss).toHaveBeenCalledTimes(1)
  })

  it('renders confidential profitability block only when provided (owner/admin)', () => {
    render(
      <RateSuggestionBadgeCard
        result={makeResult({
          profitability: {
            known_cost: '300.00',
            cost_source: 'material_purchase_price',
            suggested_gross_profit: '165.00',
            suggested_gross_margin_pct: '35.48',
            suggested_markup_pct: '55.00',
            target_gross_margin_pct: '25.00',
            target_margin_price: '400.00',
            below_cost_warning: false,
            current_rate_below_cost_warning: false,
          },
        })}
        currencyCode="INR"
        onAccept={vi.fn()}
        onDismiss={vi.fn()}
      />,
    )

    expect(screen.getByTestId('rate-profitability-0')).toBeTruthy()
    expect(screen.getByText(/Est. Margin: 35.48%/)).toBeTruthy()
    expect(screen.getByText(/Markup: 55.00%/)).toBeTruthy()
  })
})
