import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { CatalogueMatchAssistant } from '@/components/quotations/CatalogueMatchAssistant'
import * as api from '@/lib/api'

describe('CatalogueMatchAssistant', () => {
  it('supports batch matching, ambiguous confirmation, conflict warnings, historical context, manual search & applying selections', async () => {
    vi.spyOn(api, 'fetchCatalogueMatchStatus').mockResolvedValue({
      company_id: 'comp-1',
      active_materials_count: 10,
      active_services_count: 4,
      total_active_catalogue_items: 14,
      indexed_embeddings_count: 12,
      stale_or_unindexed_count: 2,
      embedding_config_version: 'gemini-embedding-001:d1536:l2:v1',
      ai_enabled: true,
      ai_available: true,
    })

    vi.spyOn(api, 'matchCatalogueRequirements').mockResolvedValue({
      company_id: 'comp-1',
      total_queries: 3,
      matched_count: 1,
      ambiguous_count: 1,
      unmatched_count: 1,
      deterministic_resolved_count: 1,
      semantic_search_used: true,
      semantic_notice: null,
      historical_context_used: true,
      ai_requests_made: 1,
      catalogue_items_indexed: 2,
      latency_ms: 42.5,
      results: [
        {
          query_index: 0,
          raw_text: '4C 16 sq mm XLPE Cable',
          detected_intent: 'material',
          parsed_unit: 'Mtr',
          parsed_specs: { cores: '4', cross_section_sqmm: '16' },
          match_status: 'matched',
          confidence_level: 'high',
          requires_confirmation: false,
          primary_candidate: {
            item_id: 'mat-4c16',
            item_type: 'material',
            code: 'CBL-4C16',
            name: '4 Core 16 sq mm XLPE Armoured Cable',
            brand: 'Polycab',
            model_number: 'PC-4C16',
            specifications: '4C 16 sq mm Copper',
            description: '4 Core 16 sq mm Cable',
            category_name: 'Cables',
            unit_id: 'unit-mtr',
            unit_name: 'Meter',
            unit_symbol: 'Mtr',
            hsn_sac_code: '8544',
            selling_price: '450.00',
            gst_rate: '18.00',
            is_active: true,
            score: 0.96,
            confidence_level: 'high',
            matched_signals: ['exact_code', 'electrical_spec_match'],
            explanation: "Matched code 'CBL-4C16' • Matched specs: 16 sq mm, 4C",
            matched_specs: ['16 sq mm', '4C'],
            conflicting_specs: [],
            unit_compatibility: 'exact',
            unit_warning: null,
            historical_hints: [],
          },
          alternatives: [],
          combined_notice: null,
          historical_evidence: [],
          warnings: [],
          explanation: "Matched code 'CBL-4C16'",
        },
        {
          query_index: 1,
          raw_text: '32A SP MCB',
          detected_intent: 'material',
          parsed_unit: 'Nos',
          parsed_specs: { current_a: '32', poles: '1p', device_family: 'mcb' },
          match_status: 'ambiguous',
          confidence_level: 'medium',
          requires_confirmation: true,
          primary_candidate: {
            item_id: 'mat-mcb-sch',
            item_type: 'material',
            code: 'MCB-32A-SC',
            name: '32A SP MCB C-Curve (Schneider)',
            brand: 'Schneider',
            model_number: 'A9N32SP',
            specifications: '32A 1P MCB',
            description: '32A MCB Schneider',
            category_name: 'Switchgear',
            unit_id: 'unit-nos',
            unit_name: 'Nos',
            unit_symbol: 'Nos',
            hsn_sac_code: '8536',
            selling_price: '385.00',
            gst_rate: '18.00',
            is_active: true,
            score: 0.78,
            confidence_level: 'medium',
            matched_signals: ['electrical_spec_match'],
            explanation: 'Multiple brands share rating',
            matched_specs: ['32A', 'MCB'],
            conflicting_specs: [],
            unit_compatibility: 'exact',
            unit_warning: null,
            historical_hints: [],
          },
          alternatives: [
            {
              item_id: 'mat-mcb-hav',
              item_type: 'material',
              code: 'MCB-32A-HV',
              name: '32A SP MCB C-Curve (Havells)',
              brand: 'Havells',
              model_number: 'HV-32SP',
              specifications: '32A 1P MCB',
              description: '32A MCB Havells',
              category_name: 'Switchgear',
              unit_id: 'unit-nos',
              unit_name: 'Nos',
              unit_symbol: 'Nos',
              hsn_sac_code: '8536',
              selling_price: '340.00',
              gst_rate: '18.00',
              is_active: true,
              score: 0.77,
              confidence_level: 'medium',
              matched_signals: ['electrical_spec_match'],
              explanation: 'Havells alternative',
              matched_specs: ['32A', 'MCB'],
              conflicting_specs: [],
              unit_compatibility: 'exact',
              unit_warning: null,
              historical_hints: [],
            },
          ],
          combined_notice: null,
          historical_evidence: [
            {
              document_id: 'hist-1',
              document_title: 'Approved Metro DB Quote',
              document_date: '2026-04-01',
              source_reference: 'WQ-H-10',
              source_locator: 'Page 1',
              excerpt: '[material_item] 32A SP MCB Schneider A9N',
              review_status: 'approved',
            },
          ],
          warnings: ['Multiple close catalogue candidates found — please confirm selection.'],
          explanation: 'Multiple brands share rating',
        },
        {
          query_index: 2,
          raw_text: '1.5 sq mm Copper Wire',
          detected_intent: 'material',
          parsed_unit: 'Mtr',
          parsed_specs: { cross_section_sqmm: '1.5' },
          match_status: 'unmatched',
          confidence_level: 'none',
          requires_confirmation: true,
          primary_candidate: null,
          alternatives: [
            {
              item_id: 'mat-25',
              item_type: 'material',
              code: 'WIR-2.5',
              name: '2.5 sq mm Copper Wire',
              brand: 'Polycab',
              model_number: 'FR-25',
              specifications: '2.5 sq mm Copper',
              description: '2.5 sq mm Wire',
              category_name: 'Wires',
              unit_id: 'unit-mtr',
              unit_name: 'Meter',
              unit_symbol: 'Mtr',
              hsn_sac_code: '8544',
              selling_price: '28.00',
              gst_rate: '18.00',
              is_active: true,
              score: 0.41,
              confidence_level: 'low',
              matched_signals: ['spec_conflict'],
              explanation: 'Cross-section conflict',
              matched_specs: ['Copper'],
              conflicting_specs: ['Cross-section mismatch: requested 1.5 sq mm, catalogue is 2.5 sq mm'],
              unit_compatibility: 'exact',
              unit_warning: null,
              historical_hints: [],
            },
          ],
          combined_notice: null,
          historical_evidence: [],
          warnings: ['Cross-section mismatch: requested 1.5 sq mm, catalogue is 2.5 sq mm'],
          explanation: 'Incompatible spec; manual review required',
        },
      ],
    })

    vi.spyOn(api, 'fetchMaterials').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 8,
      total_pages: 1,
      available_brands: [],
    })
    vi.spyOn(api, 'fetchServices').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 8,
      total_pages: 1,
    })

    const onApply = vi.fn()
    render(
      <CatalogueMatchAssistant
        accessToken="tok"
        companyId="comp-1"
        currencyCode="INR"
        defaultTaxRate="18.00"
        canEditEmbeddings={true}
        onApplySelections={onApply}
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Match Requirements' }))
    await waitFor(() => expect(screen.getByText(/Index: 12\/14/)).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText(/Requirements/), {
      target: { value: '4C 16 sq mm XLPE Cable | 50 | Mtr\n32A SP MCB\n1.5 sq mm Copper Wire' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Run Catalogue Match' }))

    await waitFor(() =>
      expect(screen.getByText(/Approved Metro DB Quote/)).toBeInTheDocument(),
    )

    // Unmatched warning & spec conflict visible
    expect(
      screen.getAllByText(/Cross-section mismatch: requested 1\.5 sq mm, catalogue is 2\.5 sq mm/).length,
    ).toBeGreaterThanOrEqual(1)

    // Ambiguous row starts unconfirmed: initially only 1 auto-confirmed item
    expect(screen.getByText(/1 confirmed selection\(s\) ready to add/)).toBeInTheDocument()

    // Select Havells alternative on ambiguous row & confirm it
    const ambRow = screen.getByTestId('match-result-row-1')
    const selectBtns = ambRow.querySelectorAll('button')
    const havellsBtn = Array.from(selectBtns).find((b) =>
      b.textContent?.includes('Select & Confirm'),
    )
    expect(havellsBtn).toBeTruthy()
    fireEvent.click(havellsBtn!)

    // Mark unmatched 1.5 sq mm wire as Custom Item
    const unmRow = screen.getByTestId('match-result-row-2')
    const keepCustomBtn = Array.from(unmRow.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('Keep Custom'),
    )
    fireEvent.click(keepCustomBtn!)

    await waitFor(() =>
      expect(screen.getByText(/3 confirmed selection\(s\) ready to add/)).toBeInTheDocument(),
    )

    fireEvent.click(screen.getByRole('button', { name: /Add 3 Confirmed Item\(s\) to Quotation/ }))
    expect(onApply).toHaveBeenCalledTimes(1)
    const applied = onApply.mock.calls[0][0]
    expect(applied).toHaveLength(3)
    expect(applied[0].candidate.code).toBe('CBL-4C16')
    expect(applied[0].quantity).toBe('50')
    expect(applied[1].candidate.code).toBe('MCB-32A-HV')
    expect(applied[2].kind).toBe('custom')
  })
})
