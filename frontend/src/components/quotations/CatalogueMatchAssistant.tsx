import { useCallback, useState } from 'react'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import {
  fetchCatalogueMatchStatus,
  fetchMaterials,
  fetchServices,
  matchCatalogueRequirements,
  reindexCatalogueEmbeddings,
} from '@/lib/api'
import type {
  CatalogueMatchBatchResponse,
  CatalogueMatchCandidate,
  CatalogueMatchItemResult,
  CatalogueMatchQueryItem,
  CatalogueMatchStatusResponse,
} from '@/types/catalogueMatch'
import type { MaterialResponse } from '@/types/material'
import type { ServiceResponse } from '@/types/service'

export interface MatchedDraftSelection {
  kind: 'candidate' | 'custom'
  candidate?: CatalogueMatchCandidate
  customText?: string
  parsedUnit?: string | null
  quantity?: string
}

interface CatalogueMatchAssistantProps {
  accessToken: string
  companyId: string
  currencyCode: string
  defaultTaxRate: string
  canEditEmbeddings: boolean
  onApplySelections: (selections: MatchedDraftSelection[]) => void
}

interface RowDecisionState {
  status: 'pending' | 'confirmed' | 'custom' | 'rejected'
  selectedCandidate: CatalogueMatchCandidate | null
  customManualSearchOpen: boolean
  manualQuery: string
  manualMaterials: MaterialResponse[]
  manualServices: ServiceResponse[]
  manualBusy: boolean
}

function formatMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  return `${currencyCode} ${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function confidenceBadgeClass(level: string): string {
  if (level === 'high') return 'bg-emerald-100 text-emerald-800 border-emerald-200'
  if (level === 'medium') return 'bg-amber-100 text-amber-800 border-amber-200'
  if (level === 'low') return 'bg-rose-100 text-rose-800 border-rose-200'
  return 'bg-slate-100 text-slate-700 border-slate-200'
}

function parseLineRequirement(rawLine: string, idx: number): CatalogueMatchQueryItem {
  const cleaned = rawLine.trim()
  // Allow optional "requirement | qty | unit" or plain text
  const pipeParts = cleaned.split('|').map((p) => p.trim())
  if (pipeParts.length >= 2 && pipeParts[0]) {
    const qtyVal = Number(pipeParts[1])
    return {
      query_index: idx,
      raw_text: pipeParts[0],
      quantity: Number.isFinite(qtyVal) && qtyVal > 0 ? String(qtyVal) : null,
      unit: pipeParts[2] || null,
    }
  }
  return { query_index: idx, raw_text: cleaned }
}

function buildManualCandidateFromMaterial(m: MaterialResponse): CatalogueMatchCandidate {
  return {
    item_id: m.id,
    item_type: 'material',
    code: m.material_code,
    name: m.name,
    brand: m.brand,
    model_number: m.model_number,
    specifications: m.specifications,
    description: m.description,
    category_name: m.category_name,
    unit_id: m.unit_id,
    unit_name: m.unit_name,
    unit_symbol: m.unit_symbol,
    hsn_sac_code: m.hsn_code,
    selling_price: m.selling_price,
    gst_rate: m.gst_rate,
    is_active: m.is_active,
    score: 1.0,
    confidence_level: 'high',
    matched_signals: ['manual_selection'],
    explanation: 'Manually selected by user from active materials catalogue',
    matched_specs: [],
    conflicting_specs: [],
    unit_compatibility: 'unknown',
    unit_warning: null,
    historical_hints: [],
  }
}

function buildManualCandidateFromService(s: ServiceResponse): CatalogueMatchCandidate {
  return {
    item_id: s.id,
    item_type: 'service',
    code: s.service_code,
    name: s.name,
    brand: null,
    model_number: null,
    specifications: null,
    description: s.description,
    category_name: s.category_name,
    unit_id: s.unit_id,
    unit_name: s.unit_name,
    unit_symbol: s.unit_symbol,
    hsn_sac_code: s.sac_code,
    selling_price: s.selling_price,
    gst_rate: s.gst_rate,
    is_active: s.is_active,
    score: 1.0,
    confidence_level: 'high',
    matched_signals: ['manual_selection'],
    explanation: 'Manually selected by user from active services catalogue',
    matched_specs: [],
    conflicting_specs: [],
    unit_compatibility: 'unknown',
    unit_warning: null,
    historical_hints: [],
  }
}

export function CatalogueMatchAssistant({
  accessToken,
  companyId,
  currencyCode,
  canEditEmbeddings,
  onApplySelections,
}: CatalogueMatchAssistantProps) {
  const [expanded, setExpanded] = useState(false)
  const [requirementsText, setRequirementsText] = useState('')
  const [useSemantic, setUseSemantic] = useState(true)
  const [includeHistory, setIncludeHistory] = useState(true)
  const [matchBusy, setMatchBusy] = useState(false)
  const [reindexBusy, setReindexBusy] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const [indexStatus, setIndexStatus] = useState<CatalogueMatchStatusResponse | null>(null)
  const [batchResult, setBatchResult] = useState<CatalogueMatchBatchResponse | null>(null)
  const [queryQuantities, setQueryQuantities] = useState<Record<number, string>>({})
  const [decisions, setDecisions] = useState<Record<number, RowDecisionState>>({})

  const visibleIndexStatus = indexStatus?.company_id === companyId ? indexStatus : null
  const visibleBatchResult = batchResult?.company_id === companyId ? batchResult : null

  const loadStatus = useCallback(async () => {
    try {
      const st = await fetchCatalogueMatchStatus(accessToken, companyId)
      if (st.company_id === companyId) {
        setIndexStatus(st)
      }
    } catch {
      // Non-blocking status check
    }
  }, [accessToken, companyId])

  const handleRunMatch = async () => {
    const lines = requirementsText
      .split(/\r?\n/)
      .map((ln) => ln.trim())
      .filter(Boolean)
    if (lines.length === 0) {
      setErrorMsg('Enter at least one electrical requirement line to match.')
      return
    }
    if (lines.length > 50) {
      setErrorMsg('Batch matching supports up to 50 lines per request.')
      return
    }

    setMatchBusy(true)
    setErrorMsg(null)
    setStatusMsg(null)
    try {
      const items = lines.map((ln, idx) => parseLineRequirement(ln, idx))
      const qtyMap: Record<number, string> = {}
      items.forEach((it) => {
        if (it.quantity) qtyMap[it.query_index ?? 0] = String(it.quantity)
      })
      setQueryQuantities(qtyMap)
      const res = await matchCatalogueRequirements(accessToken, companyId, {
        items,
        use_semantic: useSemantic,
        include_historical_context: includeHistory,
        max_candidates: 5,
      })
      if (res.company_id !== companyId) {
        return
      }
      setBatchResult(res)
      const nextDecisions: Record<number, RowDecisionState> = {}
      res.results.forEach((row) => {
        const autoConfirm =
          row.match_status === 'matched' &&
          !row.requires_confirmation &&
          row.primary_candidate !== null
        nextDecisions[row.query_index] = {
          status: autoConfirm ? 'confirmed' : 'pending',
          selectedCandidate: row.primary_candidate,
          customManualSearchOpen: row.match_status === 'unmatched',
          manualQuery: row.raw_text,
          manualMaterials: [],
          manualServices: [],
          manualBusy: false,
        }
      })
      setDecisions(nextDecisions)
      void loadStatus()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to match catalogue requirements.')
    } finally {
      setMatchBusy(false)
    }
  }

  const handleReindex = async () => {
    setReindexBusy(true)
    setErrorMsg(null)
    setStatusMsg(null)
    try {
      const res = await reindexCatalogueEmbeddings(accessToken, companyId, {
        batch_limit: 100,
        force_all: false,
      })
      setStatusMsg(
        `Indexed ${res.indexed_count} catalogue item(s)` +
          (res.remaining_unindexed > 0 ? ` (${res.remaining_unindexed} remaining).` : '.') +
          (res.notice ? ` ${res.notice}` : ''),
      )
      await loadStatus()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Catalogue reindex failed.')
    } finally {
      setReindexBusy(false)
    }
  }

  const runManualSearch = async (queryIndex: number, searchTerm: string) => {
    setDecisions((prev) => ({
      ...prev,
      [queryIndex]: { ...prev[queryIndex], manualBusy: true },
    }))
    try {
      const [mats, srvs] = await Promise.all([
        fetchMaterials(accessToken, companyId, {
          search: searchTerm.trim(),
          status: 'active',
          pageSize: 8,
        }),
        fetchServices(accessToken, companyId, {
          search: searchTerm.trim(),
          status: 'active',
          pageSize: 8,
        }),
      ])
      setDecisions((prev) => ({
        ...prev,
        [queryIndex]: {
          ...prev[queryIndex],
          manualMaterials: mats.items,
          manualServices: srvs.items,
          manualBusy: false,
        },
      }))
    } catch {
      setDecisions((prev) => ({
        ...prev,
        [queryIndex]: { ...prev[queryIndex], manualBusy: false },
      }))
    }
  }

  const selectCandidateForRow = (
    queryIndex: number,
    cand: CatalogueMatchCandidate,
    confirmImmediately = true,
  ) => {
    setDecisions((prev) => ({
      ...prev,
      [queryIndex]: {
        ...prev[queryIndex],
        selectedCandidate: cand,
        status: confirmImmediately ? 'confirmed' : 'pending',
      },
    }))
  }

  const setRowDecisionStatus = (
    queryIndex: number,
    status: RowDecisionState['status'],
  ) => {
    setDecisions((prev) => ({
      ...prev,
      [queryIndex]: {
        ...prev[queryIndex],
        status,
      },
    }))
  }

  const confirmedSelections: MatchedDraftSelection[] = []
  if (visibleBatchResult) {
    visibleBatchResult.results.forEach((row) => {
      const dec = decisions[row.query_index]
      if (!dec) return
      if (dec.status === 'confirmed' && dec.selectedCandidate) {
        confirmedSelections.push({
          kind: 'candidate',
          candidate: dec.selectedCandidate,
          parsedUnit: row.parsed_unit,
          quantity: queryQuantities[row.query_index],
        })
      } else if (dec.status === 'custom') {
        confirmedSelections.push({
          kind: 'custom',
          customText: row.raw_text,
          parsedUnit: row.parsed_unit,
          quantity: queryQuantities[row.query_index],
        })
      }
    })
  }

  const handleApplyToQuotation = () => {
    if (confirmedSelections.length === 0) return
    onApplySelections(confirmedSelections)
    setStatusMsg(
      `Added ${confirmedSelections.length} confirmed item(s) to this draft quotation.`,
    )
    setExpanded(false)
  }

  const renderCandidateCard = (
    row: CatalogueMatchItemResult,
    cand: CatalogueMatchCandidate,
    isSelected: boolean,
  ) => (
    <div
      key={`${cand.item_type}-${cand.item_id}`}
      className={`rounded-md border p-2.5 text-xs space-y-1.5 ${
        isSelected ? 'border-emerald-400 bg-emerald-50/40' : 'border-slate-200 bg-white'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium uppercase text-slate-700">
              {cand.item_type}
            </span>
            <span className="font-semibold text-slate-900">{cand.name}</span>
            {cand.code && <span className="text-slate-500">({cand.code})</span>}
          </div>
          <p className="text-slate-600 mt-0.5">
            {cand.brand ? `Brand: ${cand.brand} • ` : ''}
            {cand.model_number ? `Model: ${cand.model_number} • ` : ''}
            <strong>{formatMoney(cand.selling_price, currencyCode)}</strong> /{' '}
            {cand.unit_symbol || cand.unit_name || 'Nos'} ({cand.gst_rate}% GST)
          </p>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span
            className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold ${confidenceBadgeClass(cand.confidence_level)}`}
          >
            {Math.round(cand.score * 100)}% · {cand.confidence_level}
          </span>
          {!isSelected ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => selectCandidateForRow(row.query_index, cand, true)}
            >
              Select &amp; Confirm
            </Button>
          ) : (
            <span className="text-[11px] font-semibold text-emerald-700">Selected</span>
          )}
        </div>
      </div>

      <p className="text-slate-600">{cand.explanation}</p>

      {(cand.matched_specs.length > 0 || cand.conflicting_specs.length > 0 || cand.unit_warning) && (
        <div className="flex flex-wrap gap-1.5 pt-0.5">
          {cand.matched_specs.map((sp) => (
            <span
              key={sp}
              className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[11px] text-emerald-800"
            >
              ✓ {sp}
            </span>
          ))}
          {cand.conflicting_specs.map((cf) => (
            <span
              key={cf}
              className="rounded bg-rose-50 border border-rose-200 px-1.5 py-0.5 text-[11px] text-rose-800 font-medium"
            >
              ⚠ {cf}
            </span>
          ))}
          {cand.unit_warning && (
            <span className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[11px] text-amber-800">
              ⚠ {cand.unit_warning}
            </span>
          )}
        </div>
      )}
    </div>
  )

  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-3.5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Intelligent Catalogue Matcher
          </h3>
          <p className="text-xs text-slate-600">
            Paste one or more electrical BOQ lines to match existing materials &amp; services using
            spec guards, deterministic codes, and optional AI + approved history.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {visibleIndexStatus && (
            <span className="text-xs text-slate-600">
              Index: {visibleIndexStatus.indexed_embeddings_count}/{visibleIndexStatus.total_active_catalogue_items}
            </span>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              const next = !expanded
              setExpanded(next)
              if (next) {
                void loadStatus()
              }
            }}
          >
            {expanded ? 'Hide Matcher' : 'Match Requirements'}
          </Button>
        </div>
      </div>

      {statusMsg && <Alert variant="success">{statusMsg}</Alert>}
      {errorMsg && <Alert variant="error">{errorMsg}</Alert>}

      {expanded && (
        <div className="space-y-3 pt-1">
          <div className="space-y-1.5">
            <label
              htmlFor="catalogue-matcher-input"
              className="block text-xs font-medium text-slate-700"
            >
              Requirements (one item per line; optional <code>description | qty | unit</code>)
            </label>
            <textarea
              id="catalogue-matcher-input"
              rows={4}
              value={requirementsText}
              onChange={(e) => setRequirementsText(e.target.value)}
              placeholder={
                '4C 16 sq mm XLPE Armoured Cable\n32A SP MCB C-Curve\nCable Laying & Termination Labour | 100 | Mtr'
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700">
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={useSemantic}
                  onChange={(e) => setUseSemantic(e.target.checked)}
                />
                Use AI semantic fallback
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={includeHistory}
                  onChange={(e) => setIncludeHistory(e.target.checked)}
                />
                Cite approved historical matches
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {canEditEmbeddings && visibleIndexStatus && visibleIndexStatus.stale_or_unindexed_count > 0 && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={reindexBusy || !visibleIndexStatus.ai_available}
                  onClick={handleReindex}
                >
                  {reindexBusy
                    ? 'Indexing...'
                    : `Sync Embeddings (${visibleIndexStatus.stale_or_unindexed_count})`}
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                disabled={matchBusy}
                onClick={handleRunMatch}
              >
                {matchBusy ? 'Matching...' : 'Run Catalogue Match'}
              </Button>
            </div>
          </div>

          {visibleBatchResult && (
            <div className="space-y-3 border-t border-indigo-200 pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-700 bg-white rounded-md border border-slate-200 px-3 py-2">
                <span>
                  <strong>{visibleBatchResult.matched_count}</strong> matched ·{' '}
                  <strong>{visibleBatchResult.ambiguous_count}</strong> need review ·{' '}
                  <strong>{visibleBatchResult.unmatched_count}</strong> unmatched ({visibleBatchResult.latency_ms} ms,{' '}
                  {visibleBatchResult.ai_requests_made} AI request(s))
                </span>
                {visibleBatchResult.semantic_notice && (
                  <span className="text-slate-500">{visibleBatchResult.semantic_notice}</span>
                )}
              </div>

              <div className="space-y-3">
                {visibleBatchResult.results.map((row) => {
                  const dec = decisions[row.query_index]
                  const selected = dec?.selectedCandidate ?? null
                  const allCands = [
                    ...(row.primary_candidate ? [row.primary_candidate] : []),
                    ...row.alternatives,
                  ]
                  // Include manual candidate if user chose one not in original list
                  const manualExtra =
                    selected &&
                    !allCands.some(
                      (c) => c.item_id === selected.item_id && c.item_type === selected.item_type,
                    )
                      ? [selected]
                      : []
                  const displayCands = [...manualExtra, ...allCands]

                  return (
                    <div
                      key={row.query_index}
                      data-testid={`match-result-row-${row.query_index}`}
                      className="rounded-lg border border-slate-200 bg-white p-3 space-y-2.5"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="space-y-0.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-mono text-slate-400">
                              #{row.query_index + 1}
                            </span>
                            <span className="text-sm font-semibold text-slate-900">
                              {row.raw_text}
                            </span>
                            <span
                              className={`rounded border px-1.5 py-0.5 text-[11px] font-medium ${confidenceBadgeClass(row.confidence_level)}`}
                            >
                              {row.match_status} · {row.confidence_level}
                            </span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">
                              intent: {row.detected_intent}
                            </span>
                          </div>
                          <p className="text-xs text-slate-600">{row.explanation}</p>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {selected && dec?.status !== 'confirmed' && (
                            <Button
                              type="button"
                              size="sm"
                              onClick={() => setRowDecisionStatus(row.query_index, 'confirmed')}
                            >
                              Confirm Match
                            </Button>
                          )}
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setRowDecisionStatus(row.query_index, 'custom')}
                          >
                            {dec?.status === 'custom' ? 'Marked Custom ✓' : 'Keep Custom'}
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => setRowDecisionStatus(row.query_index, 'rejected')}
                          >
                            {dec?.status === 'rejected' ? 'Rejected' : 'Reject'}
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              const nextOpen = !dec?.customManualSearchOpen
                              setDecisions((prev) => ({
                                ...prev,
                                [row.query_index]: {
                                  ...prev[row.query_index],
                                  customManualSearchOpen: nextOpen,
                                },
                              }))
                              if (nextOpen) {
                                void runManualSearch(row.query_index, dec?.manualQuery || row.raw_text)
                              }
                            }}
                          >
                            Manual Search
                          </Button>
                        </div>
                      </div>

                      {row.combined_notice && (
                        <Alert variant="info">{row.combined_notice}</Alert>
                      )}

                      {row.warnings.length > 0 && (
                        <div className="rounded border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900 space-y-0.5">
                          {row.warnings.map((w) => (
                            <div key={w}>⚠ {w}</div>
                          ))}
                        </div>
                      )}

                      {dec?.status !== 'rejected' && dec?.status !== 'custom' && (
                        <div className="space-y-2">
                          {displayCands.length === 0 ? (
                            <p className="text-xs text-slate-500">
                              No active catalogue candidates met the threshold. Use Manual Search or Keep Custom.
                            </p>
                          ) : (
                            displayCands.map((cand) =>
                              renderCandidateCard(
                                row,
                                cand,
                                Boolean(
                                  selected &&
                                    selected.item_id === cand.item_id &&
                                    selected.item_type === cand.item_type,
                                ),
                              ),
                            )
                          )}
                        </div>
                      )}

                      {row.historical_evidence.length > 0 && (
                        <div className="rounded border border-slate-200 bg-slate-50 p-2 text-xs text-slate-700 space-y-1">
                          <div className="font-semibold text-slate-800">
                            Approved Historical Terminology Context (reference only — catalogue selling rate preserved):
                          </div>
                          {row.historical_evidence.map((ev) => (
                            <div key={`${ev.document_id}-${ev.source_locator}`}>
                              <span className="font-medium">{ev.document_title}</span> (
                              {ev.source_locator}): {ev.excerpt}
                            </div>
                          ))}
                        </div>
                      )}

                      {dec?.customManualSearchOpen && (
                        <div className="rounded border border-slate-200 bg-slate-50 p-2.5 space-y-2 text-xs">
                          <div className="flex gap-2">
                            <input
                              type="search"
                              value={dec.manualQuery}
                              onChange={(e) =>
                                setDecisions((prev) => ({
                                  ...prev,
                                  [row.query_index]: {
                                    ...prev[row.query_index],
                                    manualQuery: e.target.value,
                                  },
                                }))
                              }
                              placeholder="Search active company materials & services..."
                              className="flex-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                            />
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              disabled={dec.manualBusy}
                              onClick={() => void runManualSearch(row.query_index, dec.manualQuery)}
                            >
                              {dec.manualBusy ? 'Searching...' : 'Search'}
                            </Button>
                          </div>
                          <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2 max-h-40 overflow-y-auto">
                            {dec.manualMaterials.map((m) => (
                              <button
                                key={m.id}
                                type="button"
                                onClick={() =>
                                  selectCandidateForRow(
                                    row.query_index,
                                    buildManualCandidateFromMaterial(m),
                                    true,
                                  )
                                }
                                className="text-left rounded border border-slate-200 bg-white p-1.5 hover:border-indigo-400"
                              >
                                <span className="font-semibold">[Material] {m.name}</span> —{' '}
                                {formatMoney(m.selling_price, currencyCode)}
                              </button>
                            ))}
                            {dec.manualServices.map((s) => (
                              <button
                                key={s.id}
                                type="button"
                                onClick={() =>
                                  selectCandidateForRow(
                                    row.query_index,
                                    buildManualCandidateFromService(s),
                                    true,
                                  )
                                }
                                className="text-left rounded border border-slate-200 bg-white p-1.5 hover:border-indigo-400"
                              >
                                <span className="font-semibold">[Service] {s.name}</span> —{' '}
                                {formatMoney(s.selling_price, currencyCode)}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <span className="text-xs text-slate-600">
                  {confirmedSelections.length} confirmed selection(s) ready to add
                </span>
                <Button
                  type="button"
                  size="sm"
                  disabled={confirmedSelections.length === 0}
                  onClick={handleApplyToQuotation}
                >
                  Add {confirmedSelections.length} Confirmed Item(s) to Quotation
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
