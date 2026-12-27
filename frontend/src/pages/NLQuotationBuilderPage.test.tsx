import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { NLQuotationBuilderPage } from './NLQuotationBuilderPage'
import type { NLQuotationProposalResponse } from '@/types/nlQuotation'

const COMPANY_ID = 'aaaaaaaa-0000-0000-0000-000000000001'
const CUSTOMER_ID = 'bbbbbbbb-0000-0000-0000-000000000001'
const QUOTE_ID = 'cccccccc-0000-0000-0000-000000000001'

const mockFetchCustomers = vi.fn()
const mockGenerateQuotationFromNL = vi.fn()
const mockCalculateQuotationPreview = vi.fn()
const mockCreateQuotationDraft = vi.fn()

vi.mock('@/components/layout/DashboardLayout', () => ({
  DashboardLayout: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/context/auth-context', () => ({
  useAuth: () => ({
    session: { access_token: 'mock-jwt' },
    user: { id: 'user-1', email: 'owner@example.com' },
  }),
}))

vi.mock('@/context/tenant-context', () => ({
  useTenant: () => ({
    activeCompanyId: COMPANY_ID,
    activeCompany: { id: COMPANY_ID, name: 'Spark Grid Electricals', currency_code: 'INR' },
    activeRole: 'owner',
  }),
}))

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>()
  return {
    ...actual,
    fetchCustomers: (...args: unknown[]) => mockFetchCustomers(...args),
    generateQuotationFromNL: (...args: unknown[]) => mockGenerateQuotationFromNL(...args),
    calculateQuotationPreview: (...args: unknown[]) => mockCalculateQuotationPreview(...args),
    createQuotationDraft: (...args: unknown[]) => mockCreateQuotationDraft(...args),
  }
})

function makeProposal(overrides: Partial<NLQuotationProposalResponse> = {}): NLQuotationProposalResponse {
  return {
    company_id: COMPANY_ID,
    extraction_mode: 'deterministic_fallback',
    detected_languages: ['en', 'hi'],
    ai_requests_made: 0,
    ai_total_tokens: 0,
    ai_notice: null,
    historical_context_used: true,
    customer_resolution: {
      mentioned_name: 'Apex Industrial Park',
      status: 'resolved',
      selected_customer: {
        id: CUSTOMER_ID,
        name: 'Apex Industrial Park',
        business_name: 'Apex Industrial Park Pvt Ltd',
        city: 'Pune',
        state: 'Maharashtra',
        score: 0.96,
      },
      candidates: [],
    },
    commercial_terms: {
      quotation_title: 'Main LT Cable Upgrade',
      project_name: 'Block A',
      place_of_supply_state: 'Maharashtra',
      gst_pricing_mode: 'exclusive',
      tax_mode: 'auto',
      quote_discount_type: 'none',
      quote_discount_value: '0.00',
      requested_advance_type: 'percentage',
      requested_advance_value: '40.00',
      payment_terms: '40% advance',
      validity_days: 30,
      customer_notes: 'GST extra',
      conflicting_instructions: [],
    },
    sections: [
      {
        client_key: 'sec-1',
        title: 'Cable Supply',
        description: null,
        sort_order: 0,
      },
    ],
    items: [
      {
        item_index: 0,
        source_text: '100m 4C 16 sq mm XLPE cable',
        section_key: 'sec-1',
        item_intent: 'material',
        item_type: 'material',
        material_id: 'mat-1',
        service_id: null,
        item_code: 'CBL-4C16',
        name: '4C x 16 sq mm XLPE Cable',
        description: null,
        hsn_sac_code: '8544',
        unit_name: 'Meter',
        unit_symbol: 'Mtr',
        quantity: '100.000',
        unit_price: '450.00',
        rate_source: 'catalogue',
        explicit_rate: null,
        catalogue_rate: '450.00',
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: '18.00',
        match_status: 'matched',
        confidence_level: 'high',
        requires_confirmation: false,
        unit_compatibility: 'exact',
        primary_candidate: null,
        alternatives: [],
        matched_specs: ['4C', '16 sq mm'],
        conflicting_specs: [],
        missing_fields: [],
        warnings: [],
        historical_evidence: [],
        is_duplicate_of_index: null,
      },
      {
        item_index: 1,
        source_text: 'Schneider MCB',
        section_key: 'sec-1',
        item_intent: 'material',
        item_type: 'custom',
        material_id: null,
        service_id: null,
        item_code: null,
        name: 'Schneider MCB',
        description: null,
        hsn_sac_code: null,
        unit_name: 'Nos',
        unit_symbol: 'Nos',
        quantity: null,
        unit_price: null,
        rate_source: 'missing',
        explicit_rate: null,
        catalogue_rate: null,
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: '18.00',
        match_status: 'ambiguous',
        confidence_level: 'medium',
        requires_confirmation: true,
        unit_compatibility: 'unknown',
        primary_candidate: null,
        alternatives: [],
        matched_specs: [],
        conflicting_specs: [],
        missing_fields: ['quantity', 'rate'],
        warnings: ['Quantity missing'],
        historical_evidence: [],
        is_duplicate_of_index: null,
      },
    ],
    clarifications: [
      {
        question_id: 'q-qty-1',
        category: 'missing_quantity',
        target_item_index: 1,
        prompt: 'What quantity is required for Schneider MCB?',
        options: [],
        allow_custom_input: true,
      },
    ],
    historical_work_suggestions: [
      {
        document_id: 'doc-1',
        document_title: 'Approved Past Project',
        source_reference: 'REF-1',
        source_locator: 'Page 2',
        suggested_scope: 'Add insulation testing checklist',
        review_status: 'approved',
      },
    ],
    financial_preview: {
      calculable_items_count: 1,
      incomplete_items_count: 1,
      subtotal_gross: '45000.00',
      item_discount_total: '0.00',
      quote_discount_amount: '0.00',
      taxable_amount: '45000.00',
      cgst_amount: '4050.00',
      sgst_amount: '4050.00',
      igst_amount: '0.00',
      tax_amount: '8100.00',
      grand_total: '53100.00',
      requested_advance_amount: '21240.00',
      amount_in_words: 'Rupees Fifty Three Thousand One Hundred Only',
    },
    warnings: [],
    ready_to_create_draft: false,
    latency_ms: 18.2,
    ...overrides,
  }
}

describe('NLQuotationBuilderPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockFetchCustomers.mockResolvedValue({
      items: [
        {
          id: CUSTOMER_ID,
          name: 'Apex Industrial Park',
          city: 'Pune',
          state: 'Maharashtra',
        },
      ],
      total: 1,
    })
    mockCalculateQuotationPreview.mockResolvedValue({
      gross_subtotal: '48500.00',
      taxable_amount: '48500.00',
      tax_amount: '8730.00',
      grand_total: '57230.00',
      requested_advance_amount: '22892.00',
    })
    mockCreateQuotationDraft.mockResolvedValue({
      id: QUOTE_ID,
      quotation_number: 'WQ-2026-0001',
    })
  })

  afterEach(() => {
    cleanup()
  })

  it('fills example prompt, shows rate-source badges, disables draft save on incomplete items, and preserves manual edits across clarification', async () => {
    mockGenerateQuotationFromNL.mockResolvedValueOnce(makeProposal())

    render(
      <MemoryRouter initialEntries={['/quotations/ai']}>
        <Routes>
          <Route path="/quotations/ai" element={<NLQuotationBuilderPage />} />
          <Route path="/quotations/:id" element={<div>Saved Draft Detail</div>} />
        </Routes>
      </MemoryRouter>,
    )

    fireEvent.click(screen.getByRole('button', { name: 'English Commercial BOQ' }))
    fireEvent.click(screen.getByRole('button', { name: 'Generate Quotation Proposal' }))

    await waitFor(() => {
      expect(screen.getByTestId('nl-item-row-0')).toBeTruthy()
    })

    // Rate-source badges rendered
    expect(screen.getByText('Catalogue Rate')).toBeTruthy()
    expect(screen.getByText('Missing Rate')).toBeTruthy()

    // Draft button disabled while item 2 lacks quantity and rate
    const createBtn = screen.getByRole('button', { name: 'Review & Create Draft' }) as HTMLButtonElement
    expect(createBtn.disabled).toBe(true)

    // Redundant missing-rate/missing-quantity text boxes are removed from Clarifications Needed
    expect(screen.queryByPlaceholderText('Enter value...')).toBeNull()
    expect(screen.getByTestId('nl-missing-inline-banner')).toBeTruthy()

    // Inline fields are highlighted as missing/invalid
    const item2Qty = screen.getByLabelText('Proposal item 2 quantity') as HTMLInputElement
    const item2Rate = screen.getByLabelText('Proposal item 2 rate') as HTMLInputElement
    expect(item2Qty.getAttribute('aria-invalid')).toBe('true')
    expect(item2Rate.getAttribute('aria-invalid')).toBe('true')

    // Edit item 1 name manually and fill item 2 quantity & rate inline -> zero AI regeneration!
    const item1Name = screen.getByLabelText('Proposal item 1 name') as HTMLInputElement
    fireEvent.change(item1Name, { target: { value: 'Edited Cable Name' } })
    fireEvent.change(item2Qty, { target: { value: '10' } })
    fireEvent.change(item2Rate, { target: { value: '350.00' } })

    // Entering missing values inline auto-resolves the missing banner without re-calling generateQuotationFromNL
    await waitFor(() => {
      expect(screen.queryByTestId('nl-missing-inline-banner')).toBeNull()
    })
    expect(mockGenerateQuotationFromNL).toHaveBeenCalledTimes(1)
    expect((screen.getByLabelText('Proposal item 1 name') as HTMLInputElement).value).toBe('Edited Cable Name')
    expect(item2Qty.getAttribute('aria-invalid')).toBeNull()
    expect(item2Rate.getAttribute('aria-invalid')).toBeNull()

    // Still requires explicit confirmation on item 2 before draft save is unlocked
    expect((screen.getByRole('button', { name: 'Review & Create Draft' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))

    // Now all items complete & confirmed -> create draft explicitly
    await waitFor(() => {
      expect((screen.getByRole('button', { name: 'Review & Create Draft' }) as HTMLButtonElement).disabled).toBe(false)
    })
    fireEvent.click(screen.getByRole('button', { name: 'Review & Create Draft' }))

    await waitFor(() => {
      expect(mockCreateQuotationDraft).toHaveBeenCalledTimes(1)
      expect(screen.getByText('Saved Draft Detail')).toBeTruthy()
    })
  })
})
