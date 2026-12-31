import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import { CustomerPicker } from '@/components/customers/CustomerPicker'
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
import { registerDirtyGuard } from '@/lib/dirtyNavGuard'
import { createResponseGuard } from '@/lib/lineEditorGuard'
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
  const [showMoreTerms, setShowMoreTerms] = useState(false)
  const [calcStale, setCalcStale] = useState(false)
  const lastGeneratedPromptRef = useRef<string>('')
  const responseGuardRef = useRef(createResponseGuard())
  const scopeKey = `${userId}:${companyId}`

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

  const applyProposalState = useCallback(
    (res: NLQuotationProposalResponse, preserveUserEdits = false) => {
      setProposal(res)
      setSections(res.sections)
      setItems(res.items)
      if (!preserveUserEdits) {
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
          if (
            !res.commercial_terms.place_of_supply_state &&
            res.customer_resolution.selected_customer.state
          ) {
            setPlaceOfSupply(res.customer_resolution.selected_customer.state)
          }
        }
      }
    },
    [],
  )

  const runGenerate = async (opts?: {
    preserve?: NLPreservedItemInput[]
    answers?: NLClarificationAnswer[]
    preserveUserEdits?: boolean
  }) => {
    const trimmed = promptText.trim()
    if (trimmed.length < 3) {
      setError('Please describe your electrical quotation requirements first.')
      return
    }
    // WQ-07: Regenerating the exact same prompt preserves manual rates, qty, customer & terms
    const isSamePromptRegen =
      Boolean(proposal) &&
      trimmed === lastGeneratedPromptRef.current &&
      !opts?.preserve
    const effectivePreserve = isSamePromptRegen ? buildPreservedItems() : (opts?.preserve ?? [])
    const effectivePreserveUserEdits = isSamePromptRegen ? true : Boolean(opts?.preserveUserEdits)

    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const commitGuard = responseGuardRef.current.begin('generate', scopeKey)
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
          preserve_items: effectivePreserve,
          clarification_answers: opts?.answers ?? [],
        },
        controller.signal,
      )
      if (controller.signal.aborted || res.company_id !== companyId) return
      const applied = commitGuard(`${userId}:${companyId}`, () => {
        lastGeneratedPromptRef.current = trimmed
        applyProposalState(res, effectivePreserveUserEdits)
        setNotice(
          `Generated temporary working proposal via ${res.extraction_mode === 'ai_structured' ? 'AI structured extraction' : 'deterministic parser'} (${res.items.length} item(s), ${res.latency_ms} ms).${isSamePromptRegen ? ' Manual edits, rates, customer, and terms were preserved.' : ' No quotation draft or number has been created yet.'}`,
        )
      })
      if (!applied) return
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

    // Never regenerate the AI proposal just to enter a manual selling rate or quantity!
    if (q.category === 'missing_rate' && q.target_item_index !== null) {
      const parsedRate = Number(cleaned)
      if (!Number.isFinite(parsedRate) || parsedRate < 0) {
        setError('Please enter a valid non-negative selling rate.')
        return
      }
      setError(null)
      setItems((prev) =>
        prev.map((it) =>
          it.item_index === q.target_item_index
            ? {
                ...it,
                unit_price: parsedRate.toFixed(2),
                rate_source: 'manual_entry',
                missing_fields: it.missing_fields.filter((f) => f !== 'rate'),
              }
            : it,
        ),
      )
      setClarificationDrafts((prev) => {
        const next = { ...prev }
        delete next[q.question_id]
        return next
      })
      setNotice('Updated selling rate directly on the line item without regenerating the proposal.')
      return
    }

    if (q.category === 'missing_quantity' && q.target_item_index !== null) {
      const parsedQty = Number(cleaned)
      if (!Number.isFinite(parsedQty) || parsedQty <= 0) {
        setError('Please enter a valid quantity greater than 0.')
        return
      }
      setError(null)
      setItems((prev) =>
        prev.map((it) =>
          it.item_index === q.target_item_index
            ? {
                ...it,
                quantity: parsedQty.toString(),
                missing_fields: it.missing_fields.filter((f) => f !== 'quantity'),
              }
            : it,
        ),
      )
      setClarificationDrafts((prev) => {
        const next = { ...prev }
        delete next[q.question_id]
        return next
      })
      setNotice('Updated quantity directly on the line item without regenerating the proposal.')
      return
    }

    // WQ-06: Customer clarification chip immediately syncs the authoritative dropdown
    if (q.category === 'ambiguous_customer' && selectedOptionId) {
      const matchedCust = customers.find((c) => c.id === selectedOptionId) ?? null
      setSelectedCustomerId(selectedOptionId)
      if (matchedCust?.state && !placeOfSupply) {
        setPlaceOfSupply(matchedCust.state)
      }
      setNotice(`Selected customer: ${matchedCust?.name ?? cleaned}.`)
      return
    }

    void runGenerate({
      preserve: buildPreservedItems(),
      preserveUserEdits: true,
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

  const hasTermValidationError =
    (quoteDiscountType === 'percentage' && Number(quoteDiscountValue) > 100) ||
    Number(quoteDiscountValue) < 0 ||
    (requestedAdvanceType === 'percentage' && Number(requestedAdvanceValue) > 100) ||
    Number(requestedAdvanceValue) < 0

  const isProposalDirty = Boolean(proposal && items.length > 0) || promptText.trim().length > 0

  useEffect(() => {
    const guard = responseGuardRef.current
    registerDirtyGuard(() => isProposalDirty && !saving)
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isProposalDirty && !saving) {
        e.preventDefault()
      }
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload)
      registerDirtyGuard(null)
      guard.invalidate()
      abortRef.current?.abort()
    }
  }, [isProposalDirty, saving])

  const incompleteItemsCountRaw = items.length - validDraftItems.length
  const effectiveCalcPreview =
    proposal &&
    validDraftItems.length > 0 &&
    !hasTermValidationError &&
    !calcStale &&
    incompleteItemsCountRaw === 0
      ? calcPreview
      : null

  useEffect(() => {
    if (!proposal || validDraftItems.length === 0 || hasTermValidationError) {
      return
    }
    const controller = new AbortController()
    const commitCalc = responseGuardRef.current.begin('calc', scopeKey)
    const timer = window.setTimeout(() => {
      setCalcStale(true)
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
          if (controller.signal.aborted) return
          commitCalc(`${userId}:${companyId}`, () => {
            setCalcPreview(res)
            setCalcStale(false)
          })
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
    userId,
    scopeKey,
    hasTermValidationError,
    validDraftItems,
  ])

  const incompleteItemsCount = incompleteItemsCountRaw
  const unconfirmedItemsCount = items.filter((it) => it.requires_confirmation).length
  const canCreatePersistedDraft =
    canEdit &&
    Boolean(selectedCustomerId) &&
    items.length > 0 &&
    incompleteItemsCount === 0 &&
    unconfirmedItemsCount === 0 &&
    !hasTermValidationError &&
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
          <p className="text-xs font-medium uppercase tracking-wide text-[#225BDC]">
            Natural Language Quotation Builder
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-[#192943]">
            Create Quotation with AI — {companyName}
          </h1>
          <p className="text-sm text-[#566982] mt-1">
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
            className="text-sm font-semibold text-[#192943]"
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
          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-[#192943]"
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

          {/* Design A Clean Context Strip + Collapsible Terms */}
          <Card className="p-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-4 items-end">
              <div className="md:col-span-1">
                <CustomerPicker
                  id="nl-customer-select"
                  ariaLabel="Customer"
                  label="Customer"
                  accessToken={accessToken}
                  companyId={companyId}
                  customers={customers}
                  value={selectedCustomerId}
                  canCreate={canEdit}
                  required
                  statusBadge={proposal.customer_resolution.status}
                  placeholder="-- Select active customer --"
                  onChange={(custId, found) => {
                    setSelectedCustomerId(custId)
                    if (found?.state && !placeOfSupply) {
                      setPlaceOfSupply(found.state)
                    }
                  }}
                  onCustomerCreated={(created) => {
                    setCustomers((prev) =>
                      prev.some((c) => c.id === created.id) ? prev : [created, ...prev],
                    )
                  }}
                />
              </div>
              <Input
                label="Project / Site"
                value={projectName}
                onChange={(e) => setProjectName(e.target.value)}
              />
              <Input
                label="Validity (days)"
                type="number"
                value={validityDays}
                onChange={(e) => setValidityDays(e.target.value)}
              />
              <div>
                <label className="block text-xs font-medium text-[#566982] mb-1">
                  GST Pricing Mode
                </label>
                <select
                  value={gstPricingMode}
                  onChange={(e) => setGstPricingMode(e.target.value as GstPricingMode)}
                  className="w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#192943]"
                >
                  <option value="exclusive">Exclusive (GST extra)</option>
                  <option value="inclusive">Inclusive of GST</option>
                </select>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#DFE6EF] pt-2.5 text-xs">
              <span className="text-[#566982]">
                {quotationTitle || 'Electrical Works Quotation'}
                {placeOfSupply ? ` · ${placeOfSupply}` : ''}
                {Number(quoteDiscountValue) > 0
                  ? ` · ${quoteDiscountValue}${quoteDiscountType === 'percentage' ? '%' : ` ${currencyCode}`} discount`
                  : ''}
                {Number(requestedAdvanceValue) > 0
                  ? ` · ${requestedAdvanceValue}${requestedAdvanceType === 'percentage' ? '%' : ` ${currencyCode}`} advance`
                  : ''}
              </span>
              <button
                type="button"
                onClick={() => setShowMoreTerms((prev) => !prev)}
                className="font-medium text-[#225BDC] hover:underline cursor-pointer"
              >
                {showMoreTerms ? 'Hide terms & options' : 'Edit terms & options'}
              </button>
            </div>

            {showMoreTerms && (
              <div className="grid grid-cols-1 gap-3 border-t border-[#DFE6EF] pt-3 md:grid-cols-3">
                <Input
                  label="Quotation title"
                  value={quotationTitle}
                  onChange={(e) => setQuotationTitle(e.target.value)}
                />
                <Input
                  label="Place of supply state"
                  value={placeOfSupply}
                  onChange={(e) => setPlaceOfSupply(e.target.value)}
                />
                <div>
                  <label className="block text-xs font-medium text-[#566982] mb-1">
                    Tax Split Mode
                  </label>
                  <select
                    value={taxMode}
                    onChange={(e) => setTaxMode(e.target.value as TaxMode)}
                    className="w-full rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#192943]"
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
                  label="Customer notes"
                  value={customerNotes}
                  onChange={(e) => setCustomerNotes(e.target.value)}
                />
                <div className="flex items-end">
                  <span className="text-[11px] text-[#889AB3]">
                    {proposal.extraction_mode} · {proposal.detected_languages.join(', ')} · AI calls: {proposal.ai_requests_made}
                  </span>
                </div>
              </div>
            )}
          </Card>

          {/* Intelligent Clarifications — non-redundant (missing rates & quantities are entered inline below) */}
          {(() => {
            const missingRateItems = items
              .map((it, idx) => ({ it, idx }))
              .filter(({ it }) => {
                const raw = (it.unit_price ?? '').trim()
                return raw === '' || !Number.isFinite(Number(raw)) || Number(raw) < 0
              })
            const missingQtyItems = items
              .map((it, idx) => ({ it, idx }))
              .filter(({ it }) => {
                const raw = (it.quantity ?? '').trim()
                return raw === '' || !Number.isFinite(Number(raw)) || Number(raw) <= 0
              })
            const nonInlineClarifications = proposal.clarifications.filter(
              (q) =>
                q.category !== 'missing_rate' &&
                q.category !== 'missing_quantity' &&
                !(q.category === 'ambiguous_customer' && Boolean(selectedCustomerId)),
            )
            if (
              nonInlineClarifications.length === 0 &&
              missingRateItems.length === 0 &&
              missingQtyItems.length === 0
            ) {
              return null
            }
            const focusField = (ariaLabel: string) => {
              const el = document.querySelector<HTMLInputElement>(`input[aria-label="${ariaLabel}"]`)
              if (el) {
                el.scrollIntoView({ behavior: 'smooth', block: 'center' })
                el.focus()
                el.select()
              }
            }
            return (
              <Card
                data-testid="nl-clarifications-card"
                className="p-5 space-y-3 border-amber-200 bg-[#FFF8E7]/70"
              >
                <h2 className="text-base font-semibold text-[#8C5508]">
                  2. Clarifications Needed ({nonInlineClarifications.length + missingRateItems.length + missingQtyItems.length})
                </h2>

                {(missingRateItems.length > 0 || missingQtyItems.length > 0) && (
                  <div
                    data-testid="nl-missing-inline-banner"
                    className="rounded-lg border border-amber-300 bg-white p-3 text-xs text-[#192943] flex flex-wrap items-center justify-between gap-2"
                  >
                    <p>
                      Enter missing values directly in the highlighted line-item fields below:{' '}
                      {missingRateItems.length > 0 && (
                        <strong>{missingRateItems.length} rate(s) missing</strong>
                      )}
                      {missingRateItems.length > 0 && missingQtyItems.length > 0 && ' · '}
                      {missingQtyItems.length > 0 && (
                        <strong>{missingQtyItems.length} quantity(ies) missing</strong>
                      )}
                      .
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {missingRateItems.length > 0 && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() =>
                            focusField(`Proposal item ${missingRateItems[0].idx + 1} rate`)
                          }
                        >
                          Jump to first missing rate
                        </Button>
                      )}
                      {missingQtyItems.length > 0 && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() =>
                            focusField(`Proposal item ${missingQtyItems[0].idx + 1} quantity`)
                          }
                        >
                          Jump to first missing qty
                        </Button>
                      )}
                    </div>
                  </div>
                )}

                {nonInlineClarifications.length > 0 && (
                  <div className="space-y-3">
                    {nonInlineClarifications.map((q) => (
                      <div
                        key={q.question_id}
                        className="rounded-lg border border-amber-200 bg-white p-3 space-y-2 text-xs"
                      >
                        <p className="font-medium text-[#192943]">{q.prompt}</p>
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
                              className="flex-1 rounded border border-[#CBD5E1] px-2.5 py-1 text-xs"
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
                )}
              </Card>
            )
          })()}

          {/* Design A 2-column Editor + Sticky Quote Summary */}
          <div className="grid grid-cols-1 gap-5 items-start lg:grid-cols-[minmax(0,1fr)_312px]">
          <div className="space-y-5 min-w-0">
          {/* Editable Proposal Items */}
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-[#192943]">
                  3. Review &amp; Edit Line Items ({items.length})
                </h2>
                <p className="text-xs text-[#566982]">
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
                    className="rounded-lg border border-[#DFE6EF] bg-white p-3 space-y-2.5"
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
                        <span className="text-[#566982]">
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
                        <label className="block text-[11px] text-[#566982] mb-0.5">Name</label>
                        <input
                          type="text"
                          aria-label={`Proposal item ${idx + 1} name`}
                          value={it.name}
                          onChange={(e) => updateItem(idx, { name: e.target.value })}
                          className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-[#566982] mb-0.5">
                          Qty{' '}
                          {!it.quantity || it.quantity.trim() === '' ? (
                            <span className="text-[#8C5508] font-semibold">· Enter a quantity</span>
                          ) : !Number.isFinite(Number(it.quantity)) || Number(it.quantity) <= 0 ? (
                            <span className="text-red-700 font-semibold">· Greater than 0</span>
                          ) : null}
                        </label>
                        <input
                          type="number"
                          step="0.001"
                          aria-label={`Proposal item ${idx + 1} quantity`}
                          aria-invalid={
                            !it.quantity || !Number.isFinite(Number(it.quantity)) || Number(it.quantity) <= 0
                              ? true
                              : undefined
                          }
                          value={it.quantity ?? ''}
                          placeholder="Required"
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              const nextEl = document.querySelector<HTMLInputElement>(
                                `input[aria-label="Proposal item ${idx + 2} quantity"]`,
                              )
                              nextEl?.focus()
                            }
                          }}
                          onChange={(e) => {
                            const val = e.target.value
                            const isValid = val !== '' && Number.isFinite(Number(val)) && Number(val) > 0
                            updateItem(idx, {
                              quantity: val === '' ? null : val,
                              missing_fields: isValid
                                ? it.missing_fields.filter((f) => f !== 'quantity')
                                : it.missing_fields.includes('quantity')
                                  ? it.missing_fields
                                  : [...it.missing_fields, 'quantity'],
                            })
                          }}
                          className={`w-full rounded-lg border px-2 py-1.5 text-xs ${
                            !it.quantity || !Number.isFinite(Number(it.quantity)) || Number(it.quantity) <= 0
                              ? 'border-[#8C5508] bg-[#FFF8E7]'
                              : 'border-[#CBD5E1] bg-white'
                          }`}
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-[#566982] mb-0.5">Unit</label>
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
                          className="w-full rounded-lg border border-[#CBD5E1] bg-white px-2 py-1.5 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-[#566982] mb-0.5">
                          Rate ({currencyCode}){' '}
                          {(!it.unit_price || !Number.isFinite(Number(it.unit_price)) || Number(it.unit_price) < 0) && (
                            <span className="text-[#8C5508] font-semibold">· Missing</span>
                          )}
                        </label>
                        <input
                          type="number"
                          step="0.01"
                          aria-label={`Proposal item ${idx + 1} rate`}
                          aria-invalid={
                            !it.unit_price || !Number.isFinite(Number(it.unit_price)) || Number(it.unit_price) < 0
                              ? true
                              : undefined
                          }
                          value={it.unit_price ?? ''}
                          placeholder="Required"
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              const nextEl = document.querySelector<HTMLInputElement>(
                                `input[aria-label="Proposal item ${idx + 2} rate"]`,
                              )
                              nextEl?.focus()
                              nextEl?.select()
                            }
                          }}
                          onChange={(e) => {
                            const val = e.target.value
                            const isValid = val !== '' && Number.isFinite(Number(val)) && Number(val) >= 0
                            updateItem(idx, {
                              unit_price: val === '' ? null : val,
                              rate_source: val === '' ? 'missing' : 'manual_entry',
                              missing_fields: isValid
                                ? it.missing_fields.filter((f) => f !== 'rate')
                                : it.missing_fields.includes('rate')
                                  ? it.missing_fields
                                  : [...it.missing_fields, 'rate'],
                            })
                          }}
                          className={`w-full rounded-lg border px-2 py-1.5 text-xs tabular-nums ${
                            !it.unit_price || !Number.isFinite(Number(it.unit_price)) || Number(it.unit_price) < 0
                              ? 'border-[#8C5508] bg-[#FFF8E7]'
                              : 'border-[#CBD5E1] bg-white'
                          }`}
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] text-[#566982] mb-0.5">GST %</label>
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
                    <p className="text-[11px] text-[#566982]">Source: {it.source_text}</p>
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
            <Card className="p-4 space-y-2 bg-[#F5F7FB]">
              <h3 className="text-sm font-semibold text-[#192943]">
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

          </div>

          {/* Sticky Quote Summary (Design A) */}
          <div className="space-y-4 lg:sticky lg:top-6">
            <Card className="p-5 space-y-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-base font-semibold text-[#192943]">
                  Quote summary
                </h2>
                <button
                  type="button"
                  onClick={() => setShowMoreTerms(true)}
                  className="text-xs font-medium text-[#225BDC] hover:underline cursor-pointer"
                >
                  Edit terms
                </button>
              </div>

              <div className="space-y-2 text-sm tabular-nums">
                <div className="flex items-center justify-between text-[#566982]">
                  <span>{incompleteItemsCount > 0 ? 'Partial subtotal' : 'Subtotal'}</span>
                  <span className="font-medium text-[#192943]">
                    {formatMoney(
                      effectiveCalcPreview?.gross_subtotal ?? proposal.financial_preview.subtotal_gross,
                      currencyCode,
                    )}
                  </span>
                </div>
                {Number(effectiveCalcPreview?.quote_discount_amount ?? proposal.financial_preview.quote_discount_amount ?? 0) > 0 && (
                  <div className="flex items-center justify-between text-[#566982]">
                    <span>Discount</span>
                    <span className="font-medium text-[#00765F]">
                      -{formatMoney(
                        effectiveCalcPreview?.quote_discount_amount ?? proposal.financial_preview.quote_discount_amount,
                        currencyCode,
                      )}
                    </span>
                  </div>
                )}
                <div className="flex items-center justify-between border-t border-dashed border-[#DFE6EF] pt-2 text-[#566982]">
                  <span>{incompleteItemsCount > 0 ? 'Partial taxable' : 'Taxable amount'}</span>
                  <span className="font-medium text-[#192943]">
                    {formatMoney(
                      effectiveCalcPreview?.taxable_amount ?? proposal.financial_preview.taxable_amount,
                      currencyCode,
                    )}
                  </span>
                </div>
                <div className="flex items-center justify-between text-[#566982]">
                  <span>{incompleteItemsCount > 0 ? 'Partial GST' : 'GST'}</span>
                  <span className="font-medium text-[#192943]">
                    {formatMoney(
                      effectiveCalcPreview?.tax_amount ?? proposal.financial_preview.tax_amount,
                      currencyCode,
                    )}
                  </span>
                </div>
              </div>

              <div className="rounded-xl bg-[#EAF1FF] p-4 space-y-2 border border-[#D4E2FF]">
                <p className="text-xs font-medium text-[#225BDC]">
                  {incompleteItemsCount > 0
                    ? `Partial estimate (${incompleteItemsCount} incomplete)`
                    : 'Grand total'}
                </p>
                <p
                  className="text-2xl font-bold tracking-tight text-[#225BDC] tabular-nums"
                  data-testid="nl-grand-total"
                >
                  {formatMoney(
                    effectiveCalcPreview?.grand_total ?? proposal.financial_preview.grand_total,
                    currencyCode,
                  )}
                </p>
                {incompleteItemsCount === 0 && effectiveCalcPreview && Number(effectiveCalcPreview.requested_advance_amount) > 0 && (
                  <div className="flex items-center justify-between border-t border-[#CBD8F5] pt-2 text-xs text-[#192943]">
                    <span>Requested advance</span>
                    <span className="font-semibold tabular-nums">
                      {formatMoney(effectiveCalcPreview.requested_advance_amount, currencyCode)}
                    </span>
                  </div>
                )}
              </div>

              {incompleteItemsCount === 0 && effectiveCalcPreview && Number(effectiveCalcPreview.requested_advance_amount) > 0 && (
                <div className="flex items-center justify-between text-xs text-[#566982]">
                  <span>After advance is paid</span>
                  <span className="font-semibold text-[#00765F] tabular-nums">
                    {formatMoney(
                      (
                        Number(effectiveCalcPreview.grand_total) -
                        Number(effectiveCalcPreview.requested_advance_amount)
                      ).toFixed(2),
                      currencyCode,
                    )}
                  </span>
                </div>
              )}

              {incompleteItemsCount > 0 && (
                <Alert variant="info">
                  {incompleteItemsCount} item(s) still require quantity or rate before saving a persisted draft.
                </Alert>
              )}
              {incompleteItemsCount === 0 && unconfirmedItemsCount > 0 && (
                <Alert variant="info">
                  {unconfirmedItemsCount} item(s) still require confirmation before saving a persisted draft.
                </Alert>
              )}

              <div className="space-y-2 pt-1">
                <Button
                  type="button"
                  className="w-full"
                  disabled={!canCreatePersistedDraft}
                  onClick={() => void handleCreateDraft()}
                >
                  {saving ? 'Creating Draft...' : 'Review & Create Draft'}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  className="w-full"
                  onClick={() => navigate('/quotations')}
                >
                  Discard Proposal
                </Button>
              </div>
            </Card>

            {paymentTerms && (
              <Card className="p-4 space-y-1">
                <p className="text-xs font-semibold text-[#192943]">Payment terms</p>
                <p className="text-xs text-[#566982]">{paymentTerms}</p>
              </Card>
            )}
          </div>
          </div>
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
        <Card className="p-6 text-sm text-[#566982]">
          Select an active company to create a quotation with AI.
        </Card>
      )}
    </DashboardLayout>
  )
}
