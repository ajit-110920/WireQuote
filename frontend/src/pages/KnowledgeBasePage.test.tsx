import { describe, expect, it, vi, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { KnowledgeBasePage } from './KnowledgeBasePage'

const mockUseAuth = vi.fn()
const mockUseTenant = vi.fn()

vi.mock('@/context/auth-context', () => ({
  useAuth: () => mockUseAuth(),
}))

vi.mock('@/context/tenant-context', () => ({
  useTenant: () => mockUseTenant(),
}))

const mockDocsList = [
  {
    id: 'doc-1',
    company_id: 'comp-1',
    title: 'Hospital HT Panel BOQ 2026',
    original_filename: 'hospital-ht.pdf',
    safe_filename: 'hospital-ht.pdf',
    file_extension: 'pdf',
    mime_type: 'application/pdf',
    file_size_bytes: 14500,
    sha256_hash: 'a'.repeat(64),
    document_date: '2026-08-12',
    source_reference: 'WQ-HIST-99',
    external_ai_authorized: true,
    processing_status: 'completed',
    extraction_status: 'completed',
    review_status: 'unreviewed',
    indexing_status: 'completed',
    page_count: 2,
    ocr_used: false,
    ocr_status: 'not_needed',
    extraction_confidence: '0.880',
    attempt_count: 1,
    last_error_code: null,
    last_error_message: null,
    reviewed_by: null,
    reviewed_at: null,
    review_notes: null,
    is_active: true,
    version: 2,
    created_at: '2026-12-17T00:00:00Z',
    updated_at: '2026-12-17T00:00:00Z',
  },
]

describe('Milestone 4.2 KnowledgeBasePage', () => {
  beforeEach(() => {
    mockUseAuth.mockReturnValue({
      user: { id: 'u1', email: 'owner@test' },
      session: { access_token: 'jwt-token' },
      backendAuth: { profile: { full_name: 'Owner Test' } },
      signOut: vi.fn(),
    })
    mockUseTenant.mockReturnValue({
      memberships: [
        {
          id: 'm1',
          company_id: 'comp-1',
          user_id: 'u1',
          role: 'owner',
          is_active: true,
          company: { id: 'comp-1', name: 'Volt Co', default_tax_rate: 18, quote_prefix: 'VC-' },
        },
      ],
      activeCompanyId: 'comp-1',
      activeMembership: { role: 'owner', company: { name: 'Volt Co' } },
      activeCompany: { id: 'comp-1', name: 'Volt Co' },
      activeRole: 'owner',
      canManageCompany: true,
      logoUrl: null,
      selectCompany: vi.fn(),
    })
  })

  it('renders document library, inspects extracted items, approves extraction, and runs hybrid search with unreviewed warning badges', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/api/v1/historical-documents?') && (!init?.method || init.method === 'GET')) {
        return new Response(
          JSON.stringify({ items: mockDocsList, total: 1, page: 1, page_size: 15 }),
          { status: 200 },
        )
      }
      if (url.endsWith('/api/v1/historical-documents/doc-1') && (!init?.method || init.method === 'GET')) {
        return new Response(
          JSON.stringify({
            document: mockDocsList[0],
            latest_job: null,
            extraction: {
              document_id: 'doc-1',
              company_id: 'comp-1',
              extraction_method: 'deterministic',
              quotation_reference_raw: 'WQ-HIST-99',
              quotation_date_raw: '12-08-2026',
              quotation_date_normalized: '2026-08-12',
              currency_raw: 'INR',
              currency_normalized: 'INR',
              quoted_total_raw: '55000',
              quoted_total_normalized: '55000.00',
              tax_rate_normalized: '18.00',
              commercial_terms: [],
              source_locators: {},
              extraction_warnings: ['Verify unit rate for line 1'],
              financial_inconsistency_flagged: false,
            },
            items: [
              {
                id: 'item-1',
                company_id: 'comp-1',
                document_id: 'doc-1',
                line_index: 0,
                item_category: 'material',
                description: '4 Core 16 sq mm Armoured Cable',
                normalized_spec_tokens: ['4c', '16sqmm'],
                quantity_normalized: '100.0000',
                unit_normalized: 'Mtr',
                unit_rate_normalized: '450.00',
                line_amount_normalized: '45000.00',
                currency_code: 'INR',
                source_locator: 'Page 1, Table 1, Row 1',
                provenance: 'deterministic',
                needs_review: false,
                missing_value_flags: [],
                is_edited: false,
              },
            ],
            chunk_count: 2,
          }),
          { status: 200 },
        )
      }
      if (url.endsWith('/api/v1/historical-documents/doc-1/decision')) {
        return new Response(
          JSON.stringify({ ...mockDocsList[0], review_status: 'approved', version: 3 }),
          { status: 200 },
        )
      }
      if (url.endsWith('/api/v1/historical-documents/search')) {
        return new Response(
          JSON.stringify({
            query: '4 core 16 sq mm cable',
            exact_terms: ['4c', '16sqmm'],
            semantic_search_used: true,
            semantic_notice: null,
            embedding_config_version: 'gemini-embedding-001:d1536:l2:v1',
            total: 1,
            results: [
              {
                chunk_id: 'ch-1',
                document_id: 'doc-1',
                document_title: 'Hospital HT Panel BOQ 2026',
                document_date: '2026-08-12',
                currency_code: 'INR',
                source_reference: 'WQ-HIST-99',
                item_id: 'item-1',
                chunk_type: 'material_item',
                source_locator: 'Page 1, Table 1, Row 1',
                page_number: 1,
                section_title: 'Material',
                normalized_content: '4 Core 16 sq mm Armoured Cable | Qty 100 Mtr | INR 450.00',
                exact_codes: ['4c', '16sqmm'],
                review_status: 'unreviewed',
                is_trusted_approved: false,
                unreviewed_warning: 'Unreviewed historical evidence (unreviewed) — verify before quoting.',
                metadata: {},
                matched_signals: ['exact_spec', 'semantic_vector'],
                vector_similarity: 0.91,
                rrf_score: 0.039,
              },
            ],
          }),
          { status: 200 },
        )
      }
      return new Response('{}', { status: 404 })
    })
    vi.stubGlobal('fetch', fetchMock)

    render(
      <MemoryRouter>
        <KnowledgeBasePage />
      </MemoryRouter>,
    )

    expect(await screen.findByText('Hospital HT Panel BOQ 2026')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Inspect' }))
    expect(await screen.findByDisplayValue('4 Core 16 sq mm Armoured Cable')).toBeInTheDocument()
    expect(screen.getByText('Verify unit rate for line 1')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Approve Extraction' }))
    await waitFor(() =>
      expect(screen.getByText('Historical extraction approved as trusted reference evidence.')).toBeInTheDocument(),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Hybrid Search' }))
    fireEvent.change(screen.getByLabelText(/Search historical items/i), {
      target: { value: '4 core 16 sq mm cable' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Search Knowledge Base' }))
    expect(await screen.findByText(/Unreviewed historical evidence/)).toBeInTheDocument()
    expect(screen.getByText(/Page 1, Table 1, Row 1/)).toBeInTheDocument()
  })

  it('hides upload, approval, and editing controls for viewer role', async () => {
    mockUseTenant.mockReturnValue({
      memberships: [],
      activeCompanyId: 'comp-1',
      activeMembership: { role: 'viewer', company: { name: 'Volt Co' } },
      activeCompany: { id: 'comp-1', name: 'Volt Co' },
      activeRole: 'viewer',
      canManageCompany: false,
      logoUrl: null,
      selectCompany: vi.fn(),
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(JSON.stringify({ items: mockDocsList, total: 1, page: 1, page_size: 15 }), {
          status: 200,
        }),
      ),
    )

    render(
      <MemoryRouter>
        <KnowledgeBasePage />
      </MemoryRouter>,
    )

    expect(await screen.findByText('Hospital HT Panel BOQ 2026')).toBeInTheDocument()
    expect(screen.queryByText(/Bulk Historical Quotation Upload/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reprocess' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
  })
})
