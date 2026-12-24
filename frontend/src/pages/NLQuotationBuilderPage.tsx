import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import { RateSuggestionBadgeCard } from '@/components/quotations/RateSuggestionPanel'
import {
  ApiError,
  calculateQuotationPreview,
  createQuotationDraft,
  fetchCustomers,
  generateQuotationFromNL,
  recordRateFeedback,
  suggestRates,
} from '@/lib/api'
import type { RateSuggestionResult } from '@/types/rateSuggestion'
import {
  clearPendingDraftRequestId,
  getOrCreatePendingDraftRequestId,
} from '@/lib/idempotency'
import type { CustomerResponse } from '@/types/customer'
import type {
  NLClarificationAnswer,
  NLClarificationQuestion,
  NLPreservedItemInput,
  NLProposalItem,
  NLProposalSection,
  NLQuotationProposalResponse,
} from '@/types/nlQuotation'
import type {
  DiscountType,
  GstPricingMode,
  QuotationItemInput,
  QuotationPreviewResponse,
  RequestedAdvanceType,
  TaxMode,
} from '@/types/quotation'

const EXAMPLE_PROMPTS: Array<{ label: string; text: string }> = [
  {
    label: 'English Commercial BOQ',
    text:
      'Project: Main LT Cable & DB Upgrade\n' +
      '100 metres of 4 Core 16 sq mm XLPE Armoured Cable Polycab\n' +
      '5 units of 32A SP MCB C-Curve 10kA Schneider\n' +
      '100 metres of Armoured Cable Laying & Termination Labour\n' +
      '40% advance, valid for 30 days, GST extra',
  },
  {
    label: 'Mixed Hindi / Hinglish',
    text:
      '100 meter 2.5 sq mm Polycab copper taar chahiye\n' +
      '5 nag 32A SP MCB Schneider lagana hai\n' +
      '10 lights of 20W each\n' +
      '5% discount, payment 50% advance',
  },
  {
    label: 'Marathi + Ambiguity Demo',
    text:
      '40 meter 4C 16 sq mm XLPE Armoured Cable Polycab basavne\n' +
      'Schneider MCB\n' +
      'Polycab 2.5 sq mm copper wire',
  },
]

function todayIsoDate(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function addDaysIsoDate(baseIso: string, days: number): string {
  const dt = new Date(`${baseIso}T00:00:00`)
  if (Number.isNaN(dt.getTime())) return baseIso
  dt.setDate(dt.getDate() + days)
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function formatMoney(amount: string, currencyCode: string): string {
  const num = Number(amount)
  if (!Number.isFinite(num)) return `${currencyCode} ${amount}`
  return `${currencyCode} ${num.toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function rateSourceBadge(source: NLProposalItem['rate_source']): {
  label: string
  className: string
} {
  switch (source) {
    case 'catalogue':
      return {
        label: 'Catalogue Rate',
        className: 'bg-emerald-50 text-emerald-800 border-emerald-200',
      }
    case 'explicit_user_input':
      return {
        label: 'Explicit User Rate',
        className: 'bg-sky-50 text-sky-800 border-sky-200',
      }
    case 'manual_entry':
      return {
        label: 'Manual Entry',
        className: 'bg-indigo-50 text-indigo-800 border-indigo-200',
      }
    default:
      return {
        label: 'Missing Rate',
        className: 'bg-rose-50 text-rose-800 border-rose-200',
      }
  }
}

function NLQuotationWorkspace({
  accessToken,
  userId,
  companyId,
  companyName,
  activeRole,
  currencyCode,
}: {
  accessToken: string
  userId: string
  companyId: string
  companyName: string
  activeRole: string
  currencyCode: string
}) {
  const navigate = useNavigate()
  const canEdit =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  const [promptText, setPromptText] = useState('')
  const [useAi, setUseAi] = useState(true)
  const [useSemantic, setUseSemantic] = useState(true)
  const [includeHistory, setIncludeHistory] = useState(true)

  const [customers, setCustomers] = useState<CustomerResponse[]>([])
  const [selectedCustomerId, setSelectedCustomerId] = useState('')
  const [quotationTitle, setQuotationTitle] = useState('Electrical Works Quotation')
  const [projectName, setProjectName] = useState('')
  const [placeOfSupply, setPlaceOfSupply] = useState('')
  const [gstPricingMode, setGstPricingMode] = useState<GstPricingMode>('exclusive')
  const [taxMode, setTaxMode] = useState<TaxMode>('auto')
  const [quoteDiscountType, setQuoteDiscountType] = useState<DiscountType>('none')
  const [quoteDiscountValue, setQuoteDiscountValue] = useState('0.00')
  const [requestedAdvanceType, setRequestedAdvanceType] =
    useState<RequestedAdvanceType>('none')
  const [requestedAdvanceValue, setRequestedAdvanceValue] = useState('0.00')
  const [paymentTerms, setPaymentTerms] = useState('')
  const [validityDays, setValidityDays] = useState('30')
  const [customerNotes, setCustomerNotes] = useState('')

  const [proposal, setProposal] = useState<NLQuotationProposalResponse | null>(null)
  const [sections, setSections] = useState<NLProposalSection[]>([])
  const [items, setItems] = useState<NLProposalItem[]>([])
  const [clarificationDrafts, setClarificationDrafts] = useState<Record<string, string>>({})
  const [calcPreview, setCalcPreview] = useState<QuotationPreviewResponse | null>(null)
  const [rateSuggestions, setRateSuggestions] = useState<Record<number, RateSuggestionResult>>({})
  const [rateUndoMap, setRateUndoMap] = useState<Record<number, { rate: string | null; source: NLProposalItem['rate_source'] }>>({})
  const [suggestingRates, setSuggestingRates] = useState(false)
  const [showBulkRateConfirm, setShowBulkRateConfirm] = useState(false)

  const [generating, setGenerating] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const savingLockRef = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    fetchCustomers(
      accessToken,
      companyId,
      { page: 1, pageSize: 100, status: 'active', sortBy: 'name', sortDir: 'asc' },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) setCustomers(res.items)
      })
      .catch(() => {
        // Optional customer preload
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  const applyProposalState = useCallback((res: NLQuotationProposalResponse) => {
    setProposal(res)
    setSections(res.sections)
    setItems(res.items)
    setQuotationTitle(res.commercial_terms.quotation_title || 'Electrical Works Quotation')
    setProjectName(res.commercial_terms.project_name ?? '')
    setPlaceOfSupply(res.commercial_terms.place_of_supply_state ?? '')
    setGstPricingMode(res.commercial_terms.gst_pricing_mode)
    setTaxMode(res.commercial_terms.tax_mode)
    setQuoteDiscountType(res.commercial_terms.quote_discount_type)
    setQuoteDiscountValue(res.commercial_terms.quote_discount_value)
    setRequestedAdvanceType(res.commercial_terms.requested_advance_type)
    setRequestedAdvanceValue(res.commercial_terms.requested_advance_value)
    setPaymentTerms(res.commercial_terms.payment_terms ?? '')
    if (res.commercial_terms.validity_days) {
      setValidityDays(String(res.commercial_terms.validity_days))
    }
    setCustomerNotes(res.commercial_terms.customer_notes ?? '')
    if (res.customer_resolution.selected_customer) {
      setSelectedCustomerId(res.customer_resolution.selected_customer.id)
      if (!res.commercial_terms.place_of_supply_state && res.customer_resolution.selected_customer.state) {
        setPlaceOfSupply(res.customer_resolution.selected_customer.state)
      }
    }
  }, [])

  const runGenerate = async (opts?: {
    preserve?: NLPreservedItemInput[]
    answers?: NLClarificationAnswer[]
  }) => {
    const trimmed = promptText.trim()
    if (trimmed.length < 3) {
      setError('Please describe your electrical quotation requirements first.')
      return
    }
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setGenerating(true)
    setError(null)
    setNotice(null)
    try {
      const res = await generateQuotationFromNL(
        accessToken,
        companyId,
        {
          prompt_text: trimmed,
          customer_id: selectedCustomerId || null,
          use_ai: useAi,
          use_semantic_matching: useSemantic,
          include_historical_context: includeHistory,
          preserve_items: opts?.preserve ?? [],
          clarification_answers: opts?.answers ?? [],
        },
        controller.signal,
      )
      if (controller.signal.aborted || res.company_id !== companyId) return
      applyProposalState(res)
      setNotice(
        `Generated temporary working proposal via ${res.extraction_mode === 'ai_structured' ? 'AI structured extraction' : 'deterministic parser'} (${res.items.length} item(s), ${res.latency_ms} ms). No quotation draft or number has been created yet.`,
      )
    } catch (err: unknown) {
      if (controller.signal.aborted) {
        setNotice('Generation cancelled.')
        return
      }
      setError(
        err instanceof ApiError
          ? err.message
          : 'Failed to generate quotation proposal. You can switch to deterministic mode or create manually.',
      )
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        setGenerating(false)
      }
    }
  }

  const handleCancelGeneration = () => {
    abortRef.current?.abort()
    setGenerating(false)
  }

  const handlePasteClipboard = async () => {
    try {
      const text = await navigator.clipboard.readText()
      if (text) setPromptText((prev) => (prev ? `${prev}\n${text}` : text))
    } catch {
      setError('Clipboard read permission denied. Please paste directly using Ctrl+V.')
    }
  }

  const buildPreservedItems = (): NLPreservedItemInput[] =>
    items.map((it) => ({
      item_index: it.item_index,
      source_text: it.source_text,
      section_key: it.section_key,
      item_type: it.item_type,
      material_id: it.material_id,
      service_id: it.service_id,
      item_code: it.item_code,
      name: it.name,
      description: it.description,
      hsn_sac_code: it.hsn_sac_code,
      unit_name: it.unit_name,
      unit_symbol: it.unit_symbol,
      quantity: it.quantity,
      unit_price: it.unit_price,
      rate_source: it.rate_source,
      discount_type: it.discount_type,
      discount_value: it.discount_value,
      tax_treatment: it.tax_treatment,
      gst_rate: it.gst_rate,
      confirmed: !it.requires_confirmation,
    }))

  const handleAnswerClarification = (
    q: NLClarificationQuestion,
    answerText: string,
    selectedOptionId?: string | null,
  ) => {
    const cleaned = answerText.trim()
    if (!cleaned) return
    void runGenerate({
      preserve: buildPreservedItems(),
      answers: [
        {
          question_id: q.question_id,
          target_item_index: q.target_item_index,
          category: q.category,
          selected_option_id: selectedOptionId ?? null,
          answer_text: cleaned,
        },
      ],
    })
  }

  const updateItem = (idx: number, patch: Partial<NLProposalItem>) => {
    setItems((prev) =>
      prev.map((it, i) => (i === idx ? { ...it, ...patch } : it)),
    )
  }

  const removeItem = (idx: number) => {
    setItems((prev) => prev.filter((_, i) => i !== idx))
  }

  const moveItem = (idx: number, delta: number) => {
    setItems((prev) => {
      const target = idx + delta
      if (target < 0 || target >= prev.length) return prev
      const next = [...prev]
      const tmp = next[idx]
      next[idx] = next[target]
      next[target] = tmp
      return next
    })
  }

  const handleSuggestRates = async (onlyIdx?: number) => {
    const targets = onlyIdx !== undefined ? [{ it: items[onlyIdx], idx: onlyIdx }] : items.map((it, idx) => ({ it, idx }))
    if (targets.length === 0) return
    setSuggestingRates(true)
    setError(null)
    try {
      const res = await suggestRates(accessToken, companyId, {
        items: targets.map(({ it, idx }) => ({
          query_index: idx,
          item_type: it.item_intent === 'combined' ? 'combined' : it.item_type,
          catalogue_item_id: it.material_id || it.service_id || null,
          description: it.name,
          unit: it.unit_symbol || it.unit_name,
          quantity: it.quantity,
          currency_code: currencyCode,
          current_rate: it.unit_price,
          scope_confirmed: it.item_intent !== 'combined',
        })),
      })
      setRateSuggestions((prev) => {
        const next = { ...prev }
        for (const r of res.results) next[r.query_index] = r
        return next
      })
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : 'Unable to generate rate suggestions.')
    } finally {
      setSuggestingRates(false)
    }
  }

  const handleAcceptRate = (idx: number, rate: string, res: RateSuggestionResult) => {
    const prevIt = items[idx]
    if (!prevIt) return
    setRateUndoMap((prev) => ({
      ...prev,
      [idx]: { rate: prevIt.unit_price, source: prevIt.rate_source },
    }))
    updateItem(idx, {
      unit_price: rate,
      rate_source: 'manual_entry',
      missing_fields: prevIt.missing_fields.filter((f) => f !== 'rate'),
    })
    void recordRateFeedback(accessToken, companyId, {
      item_type: res.item_type,
      catalogue_item_id: res.catalogue_item_id,
      decision: 'accepted',
      suggested_rate: res.suggested_rate,
      chosen_rate: rate,
      currency_code: currencyCode,
      confidence_category: res.confidence_category,
      evidence_count: res.comparable_evidence_count,
    }).catch(() => undefined)
  }

  const handleUndoRate = (idx: number) => {
    const prevState = rateUndoMap[idx]
    if (!prevState) return
    updateItem(idx, { unit_price: prevState.rate, rate_source: prevState.source })
    setRateUndoMap((prev) => {
      const next = { ...prev }
      delete next[idx]
      return next
    })
  }

  const handleDismissRate = (idx: number, res: RateSuggestionResult) => {
    setRateSuggestions((prev) => {
      const next = { ...prev }
      delete next[idx]
      return next
    })
    void recordRateFeedback(accessToken, companyId, {
      item_type: res.item_type,
      catalogue_item_id: res.catalogue_item_id,
      decision: 'dismissed',
      suggested_rate: res.suggested_rate,
      currency_code: currencyCode,
      confidence_category: res.confidence_category,
      evidence_count: res.comparable_evidence_count,
    }).catch(() => undefined)
  }

  const eligibleBulkRateTargets = useMemo(() => {
    return Object.entries(rateSuggestions)
      .map(([k, res]) => ({ idx: Number(k), res, item: items[Number(k)] }))
      .filter(
        ({ res, item }) =>
          item &&
          !res.scope_blocked &&
          res.suggested_rate !== null &&
          item.item_intent !== 'combined' &&
          item.rate_source !== 'manual_entry' &&
          item.unit_price !== res.suggested_rate,
      )
  }, [items, rateSuggestions])

  const bulkImpactSummary = useMemo(() => {
    let before = 0
    let after = 0
    for (const { item, res } of eligibleBulkRateTargets) {
      const q = Number(item.quantity ?? 0)
      if (!Number.isFinite(q) || q <= 0) continue
      before += q * Number(item.unit_price ?? 0)
      after += q * Number(res.suggested_rate ?? 0)
    }
    return {
      count: eligibleBulkRateTargets.length,
      before: before.toFixed(2),
      after: after.toFixed(2),
      delta: (after - before).toFixed(2),
    }
  }, [eligibleBulkRateTargets])

  const handleConfirmBulkAcceptRates = () => {
    for (const { idx, res } of eligibleBulkRateTargets) {
      if (res.suggested_rate) {
        handleAcceptRate(idx, res.suggested_rate, res)
      }
    }
    setShowBulkRateConfirm(false)
  }

  const addBlankCustomItem = () => {
    setItems((prev) => [
      ...prev,
      {
        item_index: prev.length,
        source_text: 'Manual item added during review',
        section_key: sections[0]?.client_key ?? null,
        item_intent: 'unknown',
        item_type: 'custom',
        material_id: null,
        service_id: null,
        item_code: null,
        name: 'Custom Electrical Item',
        description: null,
        hsn_sac_code: null,
        unit_name: 'Nos',
        unit_symbol: 'Nos',
        quantity: null,
        unit_price: null,
        rate_source: 'manual_entry',
        explicit_rate: null,
        catalogue_rate: null,
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: '18.00',
        match_status: 'preserved',
        confidence_level: 'high',
        requires_confirmation: false,
        unit_compatibility: 'unknown',
        primary_candidate: null,
        alternatives: [],
        matched_specs: [],
        conflicting_specs: [],
        missing_fields: ['quantity', 'rate'],
        warnings: [],
        historical_evidence: [],
        is_duplicate_of_index: null,
      },
    ])
  }

  const validDraftItems: QuotationItemInput[] = useMemo(
    () =>
      items
        .filter((it) => {
          const q = Number(it.quantity)
          const r = Number(it.unit_price)
          return it.quantity !== null && it.unit_price !== null && Number.isFinite(q) && q > 0 && Number.isFinite(r) && r >= 0
        })
        .map((it, idx) => ({
          section_key: it.section_key ?? null,
          item_type: it.item_type,
          material_id: it.material_id,
          service_id: it.service_id,
          item_code: it.item_code,
          name: it.name,
          description: it.description,
          hsn_sac_code: it.hsn_sac_code,
          unit_name: it.unit_name || 'Nos',
          unit_symbol: it.unit_symbol,
          quantity: Number(it.quantity).toFixed(3),
          unit_price: Number(it.unit_price).toFixed(2),
          discount_type: it.discount_type,
          discount_value: it.discount_value || '0.00',
          tax_treatment: it.tax_treatment,
          gst_rate: Number(it.gst_rate || '18').toFixed(2),
          sort_order: idx,
        })),
    [items],
  )

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  const effectiveCalcPreview =
    proposal && validDraftItems.length > 0 ? calcPreview : null

  useEffect(() => {
    if (!proposal || validDraftItems.length === 0) {
      return
    }
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      calculateQuotationPreview(
        accessToken,
        companyId,
        {
          gst_pricing_mode: gstPricingMode,
          tax_mode: taxMode,
          place_of_supply_state: placeOfSupply || null,
          discount_type: quoteDiscountType,
          discount_value: quoteDiscountValue || '0.00',
          requested_advance_type: requestedAdvanceType,
          requested_advance_value: requestedAdvanceValue || '0.00',
          items: validDraftItems,
        },
        controller.signal,
      )
        .then((res) => {
          if (!controller.signal.aborted) setCalcPreview(res)
        })
        .catch(() => {
          // Non-blocking preview calculation
        })
    }, 250)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [
    accessToken,
    companyId,
    gstPricingMode,
    placeOfSupply,
    proposal,
    quoteDiscountType,
    quoteDiscountValue,
    requestedAdvanceType,
    requestedAdvanceValue,
    taxMode,
    validDraftItems,
  ])

  const incompleteItemsCount = items.length - validDraftItems.length
  const unconfirmedItemsCount = items.filter((it) => it.requires_confirmation).length
  const canCreatePersistedDraft =
    canEdit &&
    Boolean(selectedCustomerId) &&
    items.length > 0 &&
    incompleteItemsCount === 0 &&
    unconfirmedItemsCount === 0 &&
    !saving

  const handleCreateDraft = async () => {
    if (savingLockRef.current || !canCreatePersistedDraft) return
    savingLockRef.current = true
    setSaving(true)
    setError(null)
    try {
      const qDate = todayIsoDate()
      const parsedDays = Number(validityDays)
      const valDate =
        Number.isFinite(parsedDays) && parsedDays > 0
          ? addDaysIsoDate(qDate, Math.min(365, Math.round(parsedDays)))
          : null

      const clientRequestId = getOrCreatePendingDraftRequestId('nl', companyId, userId)
      const saved = await createQuotationDraft(accessToken, companyId, {
        customer_id: selectedCustomerId,
        client_request_id: clientRequestId,
        title: quotationTitle.trim() || 'Electrical Works Quotation',
        project_name: projectName.trim() || null,
        quotation_date: qDate,
        validity_date: valDate,
        place_of_supply_state: placeOfSupply.trim() || null,
        gst_pricing_mode: gstPricingMode,
        tax_mode: taxMode,
        discount_type: quoteDiscountType,
        discount_value: quoteDiscountValue || '0.00',
        requested_advance_type: requestedAdvanceType,
        requested_advance_value: requestedAdvanceValue || '0.00',
        payment_terms: paymentTerms.trim() || null,
        customer_notes: customerNotes.trim() || null,
        sections: sections.map((s, idx) => ({
          client_key: s.client_key,
          title: s.title,
          description: s.description,
          sort_order: idx,
        })),
        items: validDraftItems,
      })
      clearPendingDraftRequestId('nl', companyId, userId)
      navigate(`/quotations/${saved.id}`, {
        state: { notice: `Created draft quotation ${saved.quotation_number} from AI proposal.` },
      })
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409) {
        clearPendingDraftRequestId('nl', companyId, userId)
        setError(
          'A previous draft request ID conflicted with modified content. Please review your quotation and click Review & Create Draft to submit cleanly.',
        )
      } else if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        clearPendingDraftRequestId('nl', companyId, userId)
        setError(err.message)
      } else {
        setError(
          'Submission interrupted before confirmation. Your retry request ID is preserved so retrying safely avoids creating a duplicate draft.',
        )
      }
    } finally {
      savingLockRef.current = false
      setSaving(false)
    }
  }

  const materialCount = items.filter((it) => it.item_type === 'material').length
  const serviceCount = items.filter((it) => it.item_type === 'service').length
  const customCount = items.filter((it) => it.item_type === 'custom').length

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-indigo-700">
            Natural Language Quotation Builder
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Create Quotation with AI — {companyName}
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Describe work in English, Hindi, Marathi, or mixed BOQ notes. Proposals are temporary until you explicitly create a draft.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button type="button" variant="outline" onClick={() => navigate('/quotations')}>
            Back to Quotations
          </Button>
          <Button type="button" variant="outline" onClick={() => navigate('/quotations/new')}>
            Manual Builder
          </Button>
        </div>
      </div>

      {!canEdit && (
        <Alert variant="error" title="Insufficient permissions">
          Your role (<strong>{activeRole}</strong>) cannot generate or create AI quotation drafts.
        </Alert>
      )}

      {notice && <Alert variant="info">{notice}</Alert>}
      {error && <Alert variant="error">{error}</Alert>}

      <Card className="p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label
            htmlFor="nl-quotation-prompt"
            className="text-sm font-semibold text-slate-900"
          >
            Describe electrical work or paste BOQ
          </label>
          <div className="flex flex-wrap gap-2">
            {EXAMPLE_PROMPTS.map((ex) => (
              <Button
                key={ex.label}
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setPromptText(ex.text)}
              >
                {ex.label}
              </Button>
            ))}
          </div>
        </div>

        <textarea
          id="nl-quotation-prompt"
          rows={6}
          value={promptText}
          onChange={(e) => setPromptText(e.target.value)}
          disabled={!canEdit || generating}
          placeholder={
            'Example:\nCustomer: Apex Industrial Park\n100 metres of 4 Core 16 sq mm XLPE Armoured Cable\n5 units of 32A DP MCB\n40% advance, valid for 30 days'
          }
          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900"
        />

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={useAi}
                onChange={(e) => setUseAi(e.target.checked)}
              />
              Use AI extraction (Gemini)
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={useSemantic}
                disabled={!useAi}
                onChange={(e) => setUseSemantic(e.target.checked)}
              />
              Semantic catalogue match
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={includeHistory}
                onChange={(e) => setIncludeHistory(e.target.checked)}
              />
              Cite approved history
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={handlePasteClipboard}>
              Paste
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setPromptText('')
                setProposal(null)
                setItems([])
                setSections([])
                setCalcPreview(null)
                setError(null)
                setNotice(null)
              }}
            >
              Clear
            </Button>
            {generating ? (
              <Button type="button" variant="outline" size="sm" onClick={handleCancelGeneration}>
                Cancel
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                disabled={!canEdit || promptText.trim().length < 3}
                onClick={() => void runGenerate()}
              >
                Generate Quotation Proposal
              </Button>
            )}
          </div>
        </div>
      </Card>

      {proposal && (
        <div className="space-y-5">
          {proposal.ai_notice && <Alert variant="info">{proposal.ai_notice}</Alert>}
          {proposal.warnings.length > 0 && (
            <Alert variant="error" title="Review warnings">
              <ul className="list-disc pl-5 text-xs space-y-1">
                {proposal.warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Alert>
          )}

          {/* Customer & Commercial Details Confirmation */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-slate-900">
                1. Customer &amp; Commercial Terms Confirmation
              </h2>
              <span className="text-xs text-slate-500">
                Mode: {proposal.extraction_mode} · Languages:{' '}
                {proposal.detected_languages.join(', ')} · AI Calls: {proposal.ai_requests_made}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div>
                <label
                  htmlFor="nl-customer-select"
                  className="block text-xs font-medium text-slate-700 mb-1"
                >
                  Customer * ({proposal.customer_resolution.status})
                </label>
                <select
                  id="nl-customer-select"
                  value={selectedCustomerId}
                  onChange={(e) => {
                    setSelectedCustomerId(e.target.value)
                    const found = customers.find((c) => c.id === e.target.value)
                    if (found?.state && !placeOfSupply) {
                      setPlaceOfSupply(found.state)
                    }
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
                >
                  <option value="">-- Select active customer --</option>
                  {customers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                      {c.city ? ` (${c.city})` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <Input
                label="Quotation title"
                value={quotationTitle}
                onChange={(e) => setQuotationTitle(e.target.value)}
              />
              <Input
                label="Project / Site"
                value={projectName}
                onChange={(e) => setProjectName(e.target.value)}
              />
              <Input
                label="Place of supply state"
                value={placeOfSupply}
                onChange={(e) => setPlaceOfSupply(e.target.value)}
              />
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  GST Pricing Mode
                </label>
                <select
                  value={gstPricingMode}
                  onChange={(e) => setGstPricingMode(e.target.value as GstPricingMode)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="exclusive">Exclusive (GST extra)</option>
                  <option value="inclusive">Inclusive of GST</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Tax Split Mode
                </label>
                <select
                  value={taxMode}
                  onChange={(e) => setTaxMode(e.target.value as TaxMode)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="auto">Auto (based on states)</option>
                  <option value="cgst_sgst">CGST + SGST</option>
                  <option value="igst">IGST</option>
                </select>
              </div>
              <Input
                label="Payment terms"
                value={paymentTerms}
                onChange={(e) => setPaymentTerms(e.target.value)}
              />
              <Input
                label="Validity (days)"
                type="number"
                value={validityDays}
                onChange={(e) => setValidityDays(e.target.value)}
              />
              <Input
                label="Customer notes"
                value={customerNotes}
                onChange={(e) => setCustomerNotes(e.target.value)}
              />
            </div>
          </Card>

          {/* Intelligent Clarifications */}
          {proposal.clarifications.length > 0 && (
            <Card className="p-5 space-y-3 border-amber-200 bg-amber-50/40">
              <h2 className="text-base font-semibold text-amber-950">
                2. Clarifications Needed ({proposal.clarifications.length})
              </h2>
              <div className="space-y-3">
                {proposal.clarifications.map((q) => (
                  <div
                    key={q.question_id}
                    className="rounded-lg border border-amber-200 bg-white p-3 space-y-2 text-xs"
                  >
                    <p className="font-medium text-slate-900">{q.prompt}</p>
                    {q.options.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {q.options.map((opt) => (
                          <Button
                            key={opt.option_id}
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() =>
                              handleAnswerClarification(q, opt.label, opt.option_id)
                            }
                          >
                            {opt.label}
                          </Button>
                        ))}
                      </div>
                    )}
                    {q.allow_custom_input && (
                      <div className="flex gap-2 max-w-sm">
                        <input
                          type="text"
                          value={clarificationDrafts[q.question_id] ?? ''}
                          onChange={(e) =>
                            setClarificationDrafts((prev) => ({
                              ...prev,
                              [q.question_id]: e.target.value,
                            }))
                          }
                          placeholder="Enter value..."
                          className="flex-1 rounded border border-slate-300 px-2.5 py-1 text-xs"
                        />
                        <Button
                          type="button"
                          size="sm"
                          onClick={() =>
                            handleAnswerClarification(
                              q,
                              clarificationDrafts[q.question_id] ?? '',
                            )
                          }
                        >
                          Apply
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Editable Proposal Items */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  3. Review &amp; Edit Line Items ({items.length})
                </h2>
                <p className="text-xs text-slate-500">
                  Breakdown: {materialCount} material · {serviceCount} labour/service ·{' '}
                  {customCount} custom
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={suggestingRates || items.length === 0}
                  onClick={() => void handleSuggestRates()}
                >
                  {suggestingRates ? 'Suggesting Rates...' : 'Suggest Rates (Bulk)'}
                </Button>
                {eligibleBulkRateTargets.length > 0 && (
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => setShowBulkRateConfirm(true)}
                  >
                    Apply {eligibleBulkRateTargets.length} Suggested Rate(s)
                  </Button>
                )}
                <Button type="button" variant="outline" size="sm" onClick={addBlankCustomItem}>
                  + Add Custom Item
                </Button>
              </div>
            </div>

            {showBulkRateConfirm && (
              <div
                data-testid="nl-bulk-rate-confirm"
                className="rounded-lg border border-indigo-200 bg-indigo-50 p-3 text-xs space-y-2"
              >
                <p className="font-semibold text-indigo-950">
                  Confirm applying {bulkImpactSummary.count} suggested rate(s)?
                </p>
                <p className="text-indigo-900">
                  Estimated line subtotal impact: {formatMoney(bulkImpactSummary.before, currencyCode)} →{' '}
                  <strong>{formatMoney(bulkImpactSummary.after, currencyCode)}</strong> (delta{' '}
                  {Number(bulkImpactSummary.delta) >= 0 ? '+' : ''}
                  {formatMoney(bulkImpactSummary.delta, currencyCode)}). Manually entered rates and unresolved
                  supply-vs-labour items are preserved.
                </p>
                <div className="flex gap-2">
                  <Button type="button" size="sm" onClick={handleConfirmBulkAcceptRates}>
                    Confirm Apply Rates
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setShowBulkRateConfirm(false)}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            )}

            <div className="space-y-3">
              {items.map((it, idx) => {
                const badge = rateSourceBadge(it.rate_source)
                return (
                  <div
                    key={`${it.item_index}-${idx}`}
                    data-testid={`nl-item-row-${idx}`}
                    className="rounded-lg border border-slate-200 bg-white p-3 space-y-2.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-slate-400">#{idx + 1}</span>
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 uppercase font-medium text-slate-700">
                          {it.item_type}
                        </span>
                        <span className={`rounded border px-1.5 py-0.5 font-medium ${badge.className}`}>
                          {badge.label}
                        </span>
                        <span className="text-slate-500">
                          Match: {it.match_status} ({it.confidence_level})
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={suggestingRates}
                          onClick={() => void handleSuggestRates(idx)}
                        >
                          Suggest Rate
                        </Button>
                        {it.requires_confirmation && it.quantity !== null && it.unit_price !== null && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => updateItem(idx, { requires_confirmation: false })}
                          >
                            Confirm
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={idx === 0}
                          onClick={() => moveItem(idx, -1)}
                        >
                          Up
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={idx === items.length - 1}
                          onClick={() => moveItem(idx, 1)}
                        >
                          Down
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => removeItem(idx)}
                        >
                          Remove
                        </Button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 gap-2 md:grid-cols-6">
                      <div className="md:col-span-2">
                        <label className="block text-[11px] text-slate-600 mb-0.5">Name</label>
                        <input
                          type="text"
                          aria-label={`Proposal item ${idx + 1} name`}
                          value={it.name}
                          onChange={(e) => updateItem(idx, { name: e.target.value })}
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-0.5">Qty</label>
                        <input
                          type="number"
                          step="0.001"
                          aria-label={`Proposal item ${idx + 1} quantity`}
                          value={it.quantity ?? ''}
                          placeholder="Required"
                          onChange={(e) =>
                            updateItem(idx, {
                              quantity: e.target.value === '' ? null : e.target.value,
                            })
                          }
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-0.5">Unit</label>
                        <input
                          type="text"
                          aria-label={`Proposal item ${idx + 1} unit`}
                          value={it.unit_symbol || it.unit_name}
                          onChange={(e) =>
                            updateItem(idx, {
                              unit_name: e.target.value,
                              unit_symbol: e.target.value,
                            })
                          }
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-0.5">
                          Rate ({currencyCode})
                        </label>
                        <input
                          type="number"
                          step="0.01"
                          aria-label={`Proposal item ${idx + 1} rate`}
                          value={it.unit_price ?? ''}
                          placeholder="Required"
                          onChange={(e) =>
                            updateItem(idx, {
                              unit_price: e.target.value === '' ? null : e.target.value,
                              rate_source: e.target.value === '' ? 'missing' : 'manual_entry',
                            })
                          }
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-0.5">GST %</label>
                        <input
                          type="number"
                          step="0.01"
                          aria-label={`Proposal item ${idx + 1} GST`}
                          value={it.gst_rate}
                          onChange={(e) => updateItem(idx, { gst_rate: e.target.value })}
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                    </div>

                    {rateSuggestions[idx] && (
                      <RateSuggestionBadgeCard
                        result={rateSuggestions[idx]}
                        currencyCode={currencyCode}
                        canUndo={Boolean(rateUndoMap[idx])}
                        onAccept={(rate) => handleAcceptRate(idx, rate, rateSuggestions[idx])}
                        onUndo={() => handleUndoRate(idx)}
                        onDismiss={() => handleDismissRate(idx, rateSuggestions[idx])}
                      />
                    )}
                    <p className="text-[11px] text-slate-500">Source: {it.source_text}</p>
                    {it.warnings.length > 0 && (
                      <div className="rounded bg-amber-50 border border-amber-200 px-2 py-1 text-[11px] text-amber-900">
                        {it.warnings.map((w) => (
                          <div key={w}>⚠ {w}</div>
                        ))}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </Card>

          {/* Separate Approved Historical Suggestions (Never Auto-Inserted) */}
          {proposal.historical_work_suggestions.length > 0 && (
            <Card className="p-4 space-y-2 bg-slate-50">
              <h3 className="text-sm font-semibold text-slate-900">
                Approved Historical Reference Suggestions (optional — not auto-added)
              </h3>
              <ul className="space-y-1 text-xs text-slate-700">
                {proposal.historical_work_suggestions.map((hs) => (
                  <li key={`${hs.document_id}-${hs.source_locator}`}>
                    <strong>{hs.document_title}</strong> ({hs.source_locator}): {hs.suggested_scope}
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {/* Financial Summary & Explicit Create Draft Gate */}
          <Card className="p-5 space-y-4">
            <h2 className="text-base font-semibold text-slate-900">
              4. Authoritative Financial Preview &amp; Create Draft
            </h2>
            <div className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
              <div>
                <p className="text-xs text-slate-500">
                  {incompleteItemsCount > 0 ? 'Partial Gross Subtotal' : 'Gross Subtotal'}
                </p>
                <p className="font-semibold">
                  {formatMoney(
                    effectiveCalcPreview?.gross_subtotal ?? proposal.financial_preview.subtotal_gross,
                    currencyCode,
                  )}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-500">
                  {incompleteItemsCount > 0 ? 'Partial Taxable Amount' : 'Taxable Amount'}
                </p>
                <p className="font-semibold">
                  {formatMoney(
                    effectiveCalcPreview?.taxable_amount ?? proposal.financial_preview.taxable_amount,
                    currencyCode,
                  )}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-500">
                  {incompleteItemsCount > 0 ? 'Partial Total GST' : 'Total GST'}
                </p>
                <p className="font-semibold">
                  {formatMoney(
                    effectiveCalcPreview?.tax_amount ?? proposal.financial_preview.tax_amount,
                    currencyCode,
                  )}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-500">
                  {incompleteItemsCount > 0
                    ? `Partial Estimate (${incompleteItemsCount} incomplete)`
                    : 'Grand Total'}
                </p>
                <p className="font-bold text-slate-900" data-testid="nl-grand-total">
                  {formatMoney(
                    effectiveCalcPreview?.grand_total ?? proposal.financial_preview.grand_total,
                    currencyCode,
                  )}
                </p>
              </div>
            </div>
            <p className="text-xs text-slate-600">
              {incompleteItemsCount > 0
                ? 'Final total and requested advance will be computed once all incomplete items have quantity and rate.'
                : effectiveCalcPreview
                  ? `Requested Advance: ${formatMoney(effectiveCalcPreview.requested_advance_amount, currencyCode)} (separate from payments received)`
                  : proposal.financial_preview.amount_in_words}
            </p>
            {incompleteItemsCount > 0 && (
              <Alert variant="info">
                {incompleteItemsCount} item(s) still require quantity or rate before saving a persisted draft.
              </Alert>
            )}
            {incompleteItemsCount === 0 && unconfirmedItemsCount > 0 && (
              <Alert variant="info">
                {unconfirmedItemsCount} item(s) still require confirmation (scope ambiguity or ambiguous catalogue match) before saving a persisted draft.
              </Alert>
            )}
            <div className="flex flex-wrap items-center justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => navigate('/quotations')}
              >
                Discard Proposal
              </Button>
              <Button
                type="button"
                disabled={!canCreatePersistedDraft}
                onClick={() => void handleCreateDraft()}
              >
                {saving ? 'Creating Draft...' : 'Review & Create Draft'}
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}

export function NLQuotationBuilderPage() {
  const { session, user } = useAuth()
  const { activeCompanyId, activeCompany, activeRole } = useTenant()
  const accessToken = session?.access_token ?? null
  const userId = user?.id ?? 'anon'

  return (
    <DashboardLayout>
      {accessToken && activeCompanyId && activeRole ? (
        <NLQuotationWorkspace
          key={`${userId}:${activeCompanyId}`}
          accessToken={accessToken}
          userId={userId}
          companyId={activeCompanyId}
          companyName={activeCompany?.name ?? 'Company'}
          activeRole={activeRole}
          currencyCode={activeCompany?.currency_code ?? 'INR'}
        />
      ) : (
        <Card className="p-6 text-sm text-slate-600">
          Select an active company to create a quotation with AI.
        </Card>
      )}
    </DashboardLayout>
  )
}
