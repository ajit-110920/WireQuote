import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { CustomerPicker } from '@/components/customers/CustomerPicker'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { registerDirtyGuard } from '@/lib/dirtyNavGuard'
import {
  CatalogueMatchAssistant,
  type MatchedDraftSelection,
} from '@/components/quotations/CatalogueMatchAssistant'
import { RateSuggestionBadgeCard } from '@/components/quotations/RateSuggestionPanel'
import { QuotationDocumentPreviewModal } from '@/components/quotations/QuotationDocumentPreviewModal'
import { QuotationDuplicateModal } from '@/components/quotations/QuotationDuplicateModal'
import { QuotationManagementPanel } from '@/components/quotations/QuotationManagementPanel'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import {
  clearPendingDraftRequestId,
  getOrCreatePendingDraftRequestId,
} from '@/lib/idempotency'
import {
  ApiError,
  calculateQuotationPreview,
  createQuotationDraft,
  downloadQuotationDocx,
  downloadQuotationPdf,
  fetchCustomers,
  fetchMaterials,
  fetchQuotationDetail,
  fetchQuotationTemplates,
  fetchServices,
  recordRateFeedback,
  suggestRates,
  updateQuotationDraft,
} from '@/lib/api'
import type { CustomerResponse } from '@/types/customer'
import type { MaterialResponse } from '@/types/material'
import type { RateSuggestionResult } from '@/types/rateSuggestion'
import type {
  DiscountType,
  GstPricingMode,
  QuotationDetailResponse,
  QuotationDraftSavePayload,
  QuotationItemInput,
  QuotationItemType,
  QuotationPreviewResponse,
  QuotationSectionInput,
  RequestedAdvanceType,
  TaxMode,
  TaxTreatment,
} from '@/types/quotation'
import type { QuotationDocumentTemplateResponse } from '@/types/quotationDocument'
import type { ServiceResponse } from '@/types/service'

interface DraftSection {
  key: string
  id?: string | null
  title: string
  description: string
}

interface DraftItem {
  localKey: string
  id?: string | null
  sectionKey: string | null
  item_type: QuotationItemType
  material_id?: string | null
  service_id?: string | null
  item_code: string
  name: string
  description: string
  hsn_sac_code: string
  unit_name: string
  unit_symbol: string
  quantity: string
  unit_price: string
  discount_type: DiscountType
  discount_value: string
  tax_treatment: TaxTreatment
  gst_rate: string
}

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

function newRandomKey(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function swapArrayItems<T>(arr: T[], idxA: number, idxB: number): T[] {
  if (idxA < 0 || idxB < 0 || idxA >= arr.length || idxB >= arr.length) return arr
  const next = [...arr]
  const tmp = next[idxA]
  next[idxA] = next[idxB]
  next[idxB] = tmp
  return next
}

function serializeDraftSignature(payload: {
  customerId: string
  title: string
  projectName: string
  referenceNumber: string
  quotationDate: string
  validityDate: string
  companyState: string
  placeOfSupplyState: string
  gstPricingMode: GstPricingMode
  taxMode: TaxMode
  quoteDiscountType: DiscountType
  quoteDiscountValue: string
  requestedAdvanceType: RequestedAdvanceType
  requestedAdvanceValue: string
  paymentTerms: string
  termsAndConditions: string
  customerNotes: string
  internalNotes: string
  sections: DraftSection[]
  items: DraftItem[]
}): string {
  return JSON.stringify(payload)
}

function QuotationEditorWorkspace({
  accessToken,
  userId,
  companyId,
  quotationId,
  activeRole,
  currencyCode,
  defaultTaxRate,
  defaultTerms,
}: {
  accessToken: string
  userId: string
  companyId: string
  quotationId?: string
  activeRole: string
  currencyCode: string
  defaultTaxRate: number
  defaultTerms: string | null
}) {
  const navigate = useNavigate()
  const location = useLocation()
  const locationState = location.state as { notice?: string } | null
  const isRoleEditor =
    activeRole === 'owner' || activeRole === 'admin' || activeRole === 'estimator'

  const [loadedQuoteKey, setLoadedQuoteKey] = useState('')
  const preloadedQuoteKeyRef = useRef('')
  const [customersLoadedFor, setCustomersLoadedFor] = useState('')
  const [customers, setCustomers] = useState<CustomerResponse[]>([])

  const [quoteNumber, setQuoteNumber] = useState<string | null>(null)
  const [quoteStatus, setQuoteStatus] = useState<string>('draft')
  const [quoteActive, setQuoteActive] = useState<boolean>(true)
  const [version, setVersion] = useState<number | null>(null)
  const [loadedDetail, setLoadedDetail] = useState<QuotationDetailResponse | null>(null)

  const defaultToday = useMemo(() => todayIsoDate(), [])
  const [customerId, setCustomerId] = useState('')
  const [title, setTitle] = useState('')
  const [projectName, setProjectName] = useState('')
  const [referenceNumber, setReferenceNumber] = useState('')
  const [quotationDate, setQuotationDate] = useState(defaultToday)
  const [validityDate, setValidityDate] = useState(() => addDaysIsoDate(defaultToday, 15))
  const [companyState, setCompanyState] = useState('')
  const [placeOfSupplyState, setPlaceOfSupplyState] = useState('')
  const [gstPricingMode, setGstPricingMode] = useState<GstPricingMode>('exclusive')
  const [taxMode, setTaxMode] = useState<TaxMode>('auto')
  const [quoteDiscountType, setQuoteDiscountType] = useState<DiscountType>('none')
  const [quoteDiscountValue, setQuoteDiscountValue] = useState('0.00')
  const [requestedAdvanceType, setRequestedAdvanceType] =
    useState<RequestedAdvanceType>('none')
  const [requestedAdvanceValue, setRequestedAdvanceValue] = useState('0.00')
  const [paymentTerms, setPaymentTerms] = useState('')
  const [termsAndConditions, setTermsAndConditions] = useState(defaultTerms ?? '')
  const [customerNotes, setCustomerNotes] = useState('')
  const [internalNotes, setInternalNotes] = useState('')

  const [sections, setSections] = useState<DraftSection[]>([])
  const [items, setItems] = useState<DraftItem[]>([])

  const [materialQuery, setMaterialQuery] = useState('')
  const [materialOptions, setMaterialOptions] = useState<MaterialResponse[]>([])
  const [materialsBusy, setMaterialsBusy] = useState(false)

  const [serviceQuery, setServiceQuery] = useState('')
  const [serviceOptions, setServiceOptions] = useState<ServiceResponse[]>([])
  const [servicesBusy, setServicesBusy] = useState(false)

  const [calcPreview, setCalcPreview] = useState<QuotationPreviewResponse | null>(null)
  const [calcError, setCalcError] = useState<string | null>(null)
  const [calculating, setCalculating] = useState(false)
  const calcSeqRef = useRef(0)

  const [saving, setSaving] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [concurrencyConflict, setConcurrencyConflict] = useState(false)
  const [notice, setNotice] = useState<string | null>(() => locationState?.notice ?? null)
  const [showUnsavedPrompt, setShowUnsavedPrompt] = useState(false)
  const [reloadNonce, setReloadNonce] = useState(0)
  const [docTemplates, setDocTemplates] = useState<QuotationDocumentTemplateResponse[]>([])
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('')
  const [docPreviewOpen, setDocPreviewOpen] = useState(false)
  const [docPreviewMode, setDocPreviewMode] = useState<'standard' | 'balance_statement'>('standard')
  const [duplicateOpen, setDuplicateOpen] = useState(false)
  const [docDownloading, setDocDownloading] = useState<'pdf' | 'docx' | null>(null)
  const [rateSuggestions, setRateSuggestions] = useState<Record<string, RateSuggestionResult>>({})
  const [rateUndoMap, setRateUndoMap] = useState<Record<string, string>>({})
  const [suggestingRates, setSuggestingRates] = useState(false)

  const quoteLoadKey = quotationId ? `${companyId}:${quotationId}:${reloadNonce}` : ''
  const initialLoading = Boolean(quotationId) && loadedQuoteKey !== quoteLoadKey
  const customersLoading = customersLoadedFor !== companyId

  const currentSignature = serializeDraftSignature({
    customerId,
    title,
    projectName,
    referenceNumber,
    quotationDate,
    validityDate,
    companyState,
    placeOfSupplyState,
    gstPricingMode,
    taxMode,
    quoteDiscountType,
    quoteDiscountValue,
    requestedAdvanceType,
    requestedAdvanceValue,
    paymentTerms,
    termsAndConditions,
    customerNotes,
    internalNotes,
    sections,
    items,
  })
  const [savedSignature, setSavedSignature] = useState<string>(() =>
    quotationId ? '' : currentSignature,
  )

  const isFinalized = Boolean(loadedDetail?.is_finalized)
  const isReadOnly =
    !isRoleEditor || quoteStatus !== 'draft' || !quoteActive || isFinalized
  const isDirty = Boolean(savedSignature) && currentSignature !== savedSignature
  const hasInvalidQuoteTerms =
    (quoteDiscountType === 'percentage' && Number(quoteDiscountValue) > 100) ||
    Number(quoteDiscountValue) < 0 ||
    (requestedAdvanceType === 'percentage' && Number(requestedAdvanceValue) > 100) ||
    Number(requestedAdvanceValue) < 0 ||
    items.some((it) => {
      const q = it.quantity.trim()
      return q === '' || !Number.isFinite(Number(q)) || Number(q) <= 0
    })

  useEffect(() => {
    registerDirtyGuard(() => isDirty && !saving)
    if (!isDirty) {
      return () => {
        registerDirtyGuard(null)
      }
    }
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handler)
    return () => {
      window.removeEventListener('beforeunload', handler)
      registerDirtyGuard(null)
    }
  }, [isDirty, saving])

  // Redirect viewer trying to visit /quotations/new
  useEffect(() => {
    if (!quotationId && !isRoleEditor) {
      navigate('/quotations', { replace: true })
    }
  }, [quotationId, isRoleEditor, navigate])

  // Load company customers
  useEffect(() => {
    const controller = new AbortController()
    fetchCustomers(
      accessToken,
      companyId,
      { status: 'active', page: 1, pageSize: 100, sortBy: 'name', sortDir: 'asc' },
      controller.signal,
    )
      .then((res) => {
        if (!controller.signal.aborted) {
          setCustomers(res.items)
        }
      })
      .catch(() => {
        // Ignored if aborted
      })
      .finally(() => {
        if (!controller.signal.aborted) setCustomersLoadedFor(companyId)
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  // Load existing quotation if editing/viewing
  const applyDetailToState = useCallback((detail: Awaited<ReturnType<typeof fetchQuotationDetail>>) => {
    setLoadedDetail(detail)
    setQuoteNumber(detail.quotation_number)
    setQuoteStatus(detail.status)
    setQuoteActive(detail.is_active)
    setVersion(detail.version)
    if (detail.template_id) {
      setSelectedTemplateId(detail.template_id)
    }
    setCustomerId(detail.customer_id)
    setTitle(detail.title)
    setProjectName(detail.project_name ?? '')
    setReferenceNumber(detail.reference_number ?? '')
    setQuotationDate(detail.quotation_date)
    setValidityDate(detail.validity_date ?? '')
    setCompanyState(detail.company_state ?? '')
    setPlaceOfSupplyState(detail.place_of_supply_state ?? '')
    setGstPricingMode(detail.gst_pricing_mode)
    setTaxMode(detail.tax_mode)
    setQuoteDiscountType(detail.discount_type)
    setQuoteDiscountValue(detail.discount_value)
    setRequestedAdvanceType(detail.requested_advance_type ?? 'none')
    setRequestedAdvanceValue(detail.requested_advance_value ?? '0.00')
    setPaymentTerms(detail.payment_terms ?? '')
    setTermsAndConditions(detail.terms_and_conditions ?? '')
    setCustomerNotes(detail.customer_notes ?? '')
    setInternalNotes(detail.internal_notes ?? '')

    const nextSections: DraftSection[] = detail.sections.map((s) => ({
      key: s.id,
      id: s.id,
      title: s.title,
      description: s.description ?? '',
    }))
    const nextItems: DraftItem[] = detail.items.map((it) => ({
      localKey: it.id,
      id: it.id,
      sectionKey: it.section_id ?? null,
      item_type: it.item_type,
      material_id: it.material_id,
      service_id: it.service_id,
      item_code: it.item_code ?? '',
      name: it.name,
      description: it.description ?? '',
      hsn_sac_code: it.hsn_sac_code ?? '',
      unit_name: it.unit_name,
      unit_symbol: it.unit_symbol ?? '',
      quantity: it.quantity,
      unit_price: it.unit_price,
      discount_type: it.discount_type,
      discount_value: it.discount_value,
      tax_treatment: it.tax_treatment,
      gst_rate: it.gst_rate,
    }))
    setSections(nextSections)
    setItems(nextItems)
    setSavedSignature(
      serializeDraftSignature({
        customerId: detail.customer_id,
        title: detail.title,
        projectName: detail.project_name ?? '',
        referenceNumber: detail.reference_number ?? '',
        quotationDate: detail.quotation_date,
        validityDate: detail.validity_date ?? '',
        companyState: detail.company_state ?? '',
        placeOfSupplyState: detail.place_of_supply_state ?? '',
        gstPricingMode: detail.gst_pricing_mode,
        taxMode: detail.tax_mode,
        quoteDiscountType: detail.discount_type,
        quoteDiscountValue: detail.discount_value,
        requestedAdvanceType: detail.requested_advance_type ?? 'none',
        requestedAdvanceValue: detail.requested_advance_value ?? '0.00',
        paymentTerms: detail.payment_terms ?? '',
        termsAndConditions: detail.terms_and_conditions ?? '',
        customerNotes: detail.customer_notes ?? '',
        internalNotes: detail.internal_notes ?? '',
        sections: nextSections,
        items: nextItems,
      }),
    )
    setConcurrencyConflict(false)
  }, [])

  useEffect(() => {
    if (!quotationId) return
    if (preloadedQuoteKeyRef.current === quoteLoadKey) {
      preloadedQuoteKeyRef.current = ''
      return
    }
    const controller = new AbortController()
    fetchQuotationDetail(accessToken, companyId, quotationId, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted) {
          setLoadError(null)
          applyDetailToState(detail)
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setLoadError(
            err instanceof ApiError ? err.message : 'Unable to load quotation.',
          )
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadedQuoteKey(quoteLoadKey)
      })
    return () => controller.abort()
  }, [accessToken, companyId, quotationId, quoteLoadKey, applyDetailToState])

  // Debounced searchable material selector
  useEffect(() => {
    if (isReadOnly) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setMaterialsBusy(true)
      fetchMaterials(
        accessToken,
        companyId,
        { page: 1, pageSize: 12, search: materialQuery.trim() || undefined, status: 'active' },
        controller.signal,
      )
        .then((res) => {
          if (!controller.signal.aborted) setMaterialOptions(res.items)
        })
        .catch(() => {})
        .finally(() => {
          if (!controller.signal.aborted) setMaterialsBusy(false)
        })
    }, 180)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [accessToken, companyId, materialQuery, isReadOnly])

  // Debounced searchable service selector
  useEffect(() => {
    if (isReadOnly) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setServicesBusy(true)
      fetchServices(
        accessToken,
        companyId,
        { page: 1, pageSize: 12, search: serviceQuery.trim() || undefined, status: 'active' },
        controller.signal,
      )
        .then((res) => {
          if (!controller.signal.aborted) setServiceOptions(res.items)
        })
        .catch(() => {})
        .finally(() => {
          if (!controller.signal.aborted) setServicesBusy(false)
        })
    }, 180)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [accessToken, companyId, serviceQuery, isReadOnly])

  const buildItemInputs = useCallback((): QuotationItemInput[] => {
    return items.map((item, idx) => ({
      id: item.id ?? null,
      section_key: item.sectionKey,
      item_type: item.item_type,
      material_id: item.material_id ?? null,
      service_id: item.service_id ?? null,
      item_code: item.item_code.trim() || null,
      name: item.name.trim() || `Item ${idx + 1}`,
      description: item.description.trim() || null,
      hsn_sac_code: item.hsn_sac_code.trim() || null,
      unit_name: item.unit_name.trim() || 'Nos',
      unit_symbol: item.unit_symbol.trim() || null,
      quantity: item.quantity.trim() || '0',
      unit_price: item.unit_price.trim() || '0',
      discount_type: item.discount_type,
      discount_value: item.discount_type === 'none' ? '0.00' : item.discount_value.trim() || '0',
      tax_treatment: item.tax_treatment,
      gst_rate: item.tax_treatment === 'taxable' ? item.gst_rate.trim() || '0' : '0.00',
      sort_order: idx,
    }))
  }, [items])

  // Authoritative server calculation reconciliation (race-protected by seq counter + AbortController)
  useEffect(() => {
    if (initialLoading) return
    const seq = ++calcSeqRef.current
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      setCalculating(true)
      setCalcError(null)
      calculateQuotationPreview(
        accessToken,
        companyId,
        {
          company_state: companyState.trim() || null,
          place_of_supply_state: placeOfSupplyState.trim() || null,
          gst_pricing_mode: gstPricingMode,
          tax_mode: taxMode,
          discount_type: quoteDiscountType,
          discount_value:
            quoteDiscountType === 'none' ? '0.00' : quoteDiscountValue.trim() || '0',
          requested_advance_type: requestedAdvanceType,
          requested_advance_value:
            requestedAdvanceType === 'none'
              ? '0.00'
              : requestedAdvanceValue.trim() || '0',
          items: buildItemInputs(),
        },
        controller.signal,
      )
        .then((res) => {
          if (!controller.signal.aborted && calcSeqRef.current === seq) {
            setCalcPreview(res)
            setCalcError(null)
          }
        })
        .catch((err: unknown) => {
          if (!controller.signal.aborted && calcSeqRef.current === seq) {
            setCalcError(
              err instanceof ApiError ? err.message : 'Unable to compute calculation.',
            )
          }
        })
        .finally(() => {
          if (!controller.signal.aborted && calcSeqRef.current === seq) {
            setCalculating(false)
          }
        })
    }, 150)

    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [
    accessToken,
    companyId,
    initialLoading,
    companyState,
    placeOfSupplyState,
    gstPricingMode,
    taxMode,
    quoteDiscountType,
    quoteDiscountValue,
    requestedAdvanceType,
    requestedAdvanceValue,
    buildItemInputs,
  ])

  const selectedCustomer = useMemo(
    () => customers.find((c) => c.id === customerId) ?? null,
    [customers, customerId],
  )

  const handleCustomerChange = (nextCustomerId: string) => {
    setCustomerId(nextCustomerId)
    const found = customers.find((c) => c.id === nextCustomerId)
    if (found?.state && !placeOfSupplyState.trim()) {
      setPlaceOfSupplyState(found.state)
    }
  }

  const handleAddSection = () => {
    setSections((prev) => [
      ...prev,
      {
        key: newRandomKey('sec'),
        title: `Section ${prev.length + 1}`,
        description: '',
      },
    ])
  }

  const handleMoveSection = (index: number, delta: number) => {
    setSections((prev) => swapArrayItems(prev, index, index + delta))
  }

  const handleRemoveSection = (keyToRemove: string) => {
    setSections((prev) => prev.filter((s) => s.key !== keyToRemove))
    setItems((prev) =>
      prev.map((it) =>
        it.sectionKey === keyToRemove ? { ...it, sectionKey: null } : it,
      ),
    )
  }

  const handleAddMaterial = (mat: MaterialResponse) => {
    setItems((prev) => [
      ...prev,
      {
        localKey: newRandomKey('item'),
        sectionKey: sections.length > 0 ? sections[sections.length - 1].key : null,
        item_type: 'material',
        material_id: mat.id,
        service_id: null,
        item_code: mat.material_code ?? '',
        name: mat.name,
        description: mat.specifications || mat.description || '',
        hsn_sac_code: mat.hsn_code ?? '',
        unit_name: mat.unit_name ?? '',
        unit_symbol: mat.unit_symbol ?? '',
        quantity: '1.000',
        unit_price: mat.selling_price,
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: mat.gst_rate,
      },
    ])
  }

  const handleAddService = (srv: ServiceResponse) => {
    setItems((prev) => [
      ...prev,
      {
        localKey: newRandomKey('item'),
        sectionKey: sections.length > 0 ? sections[sections.length - 1].key : null,
        item_type: 'service',
        material_id: null,
        service_id: srv.id,
        item_code: srv.service_code ?? '',
        name: srv.name,
        description: srv.description ?? '',
        hsn_sac_code: srv.sac_code ?? '',
        unit_name: srv.unit_name ?? '',
        unit_symbol: srv.unit_symbol ?? '',
        quantity: '1.000',
        unit_price: srv.selling_price,
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: srv.gst_rate,
      },
    ])
  }

  const handleAddCustomItem = () => {
    setItems((prev) => [
      ...prev,
      {
        localKey: newRandomKey('item'),
        sectionKey: sections.length > 0 ? sections[sections.length - 1].key : null,
        item_type: 'custom',
        material_id: null,
        service_id: null,
        item_code: '',
        name: '',
        description: '',
        hsn_sac_code: '',
        unit_name: 'Nos',
        unit_symbol: '',
        quantity: '1.000',
        unit_price: '0.00',
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: Number(defaultTaxRate).toFixed(2),
      },
    ])
  }

  const handleApplyMatchedSelections = (selections: MatchedDraftSelection[]) => {
    const defaultSecKey = sections.length > 0 ? sections[sections.length - 1].key : null
    const nextRows: DraftItem[] = selections.map((sel) => {
      if (sel.kind === 'candidate' && sel.candidate) {
        const c = sel.candidate
        const qtyNum = sel.quantity ? Number(sel.quantity) : 1
        return {
          localKey: newRandomKey('item'),
          sectionKey: defaultSecKey,
          item_type: c.item_type,
          material_id: c.item_type === 'material' ? c.item_id : null,
          service_id: c.item_type === 'service' ? c.item_id : null,
          item_code: c.code ?? '',
          name: c.name,
          description: c.specifications || c.description || '',
          hsn_sac_code: c.hsn_sac_code ?? '',
          unit_name: c.unit_name ?? (c.item_type === 'service' ? 'Job' : 'Nos'),
          unit_symbol: c.unit_symbol ?? '',
          quantity: Number.isFinite(qtyNum) && qtyNum > 0 ? qtyNum.toFixed(3) : '1.000',
          unit_price: c.selling_price,
          discount_type: 'none',
          discount_value: '0.00',
          tax_treatment: 'taxable',
          gst_rate: c.gst_rate,
        }
      }
      const qtyNum = sel.quantity ? Number(sel.quantity) : 1
      return {
        localKey: newRandomKey('item'),
        sectionKey: defaultSecKey,
        item_type: 'custom',
        material_id: null,
        service_id: null,
        item_code: '',
        name: sel.customText ?? 'Custom Requirement',
        description: sel.customText ?? '',
        hsn_sac_code: '',
        unit_name: sel.parsedUnit ?? 'Nos',
        unit_symbol: sel.parsedUnit ?? '',
        quantity: Number.isFinite(qtyNum) && qtyNum > 0 ? qtyNum.toFixed(3) : '1.000',
        unit_price: '0.00',
        discount_type: 'none',
        discount_value: '0.00',
        tax_treatment: 'taxable',
        gst_rate: Number(defaultTaxRate).toFixed(2),
      }
    })
    if (nextRows.length > 0) {
      setItems((prev) => [...prev, ...nextRows])
    }
  }

  const updateItemField = <K extends keyof DraftItem>(
    localKey: string,
    field: K,
    value: DraftItem[K],
  ) => {
    setItems((prev) =>
      prev.map((it) => {
        if (it.localKey !== localKey) return it
        const updated = { ...it, [field]: value }
        if (field === 'tax_treatment' && value !== 'taxable') {
          updated.gst_rate = '0.00'
        }
        if (field === 'discount_type' && value === 'none') {
          updated.discount_value = '0.00'
        }
        return updated
      }),
    )
  }

  const handleSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isReadOnly) return
    setSaveError(null)
    setNotice(null)
    setConcurrencyConflict(false)

    if (!customerId) {
      setSaveError('Please select a customer before saving this quotation draft.')
      return
    }
    if (!title.trim()) {
      setSaveError('Please enter a quotation title.')
      return
    }
    if (validityDate && validityDate < quotationDate) {
      setSaveError('Validity date cannot be earlier than quotation date.')
      return
    }
    for (const [idx, sec] of sections.entries()) {
      if (!sec.title.trim()) {
        setSaveError(`Section ${idx + 1} title cannot be blank.`)
        return
      }
    }
    for (const [idx, item] of items.entries()) {
      if (!item.name.trim()) {
        setSaveError(`Line item #${idx + 1} requires a description/name.`)
        return
      }
      if (!(Number(item.quantity) > 0)) {
        setSaveError(`Line item #${idx + 1} (${item.name}) quantity must be greater than zero.`)
        return
      }
      if (Number(item.unit_price) < 0) {
        setSaveError(`Line item #${idx + 1} (${item.name}) rate cannot be negative.`)
        return
      }
    }

    const sectionPayloads: QuotationSectionInput[] = sections.map((s, idx) => ({
      client_key: s.key,
      id: s.id ?? null,
      title: s.title.trim(),
      description: s.description.trim() || null,
      sort_order: idx,
    }))

    const savePayload: QuotationDraftSavePayload = {
      customer_id: customerId,
      expected_version: quotationId ? version : null,
      title: title.trim(),
      project_name: projectName.trim() || null,
      reference_number: referenceNumber.trim() || null,
      quotation_date: quotationDate,
      validity_date: validityDate || null,
      company_state: companyState.trim() || null,
      place_of_supply_state: placeOfSupplyState.trim() || null,
      gst_pricing_mode: gstPricingMode,
      tax_mode: taxMode,
      discount_type: quoteDiscountType,
      discount_value:
        quoteDiscountType === 'none' ? '0.00' : quoteDiscountValue.trim() || '0',
      requested_advance_type: requestedAdvanceType,
      requested_advance_value:
        requestedAdvanceType === 'none'
          ? '0.00'
          : requestedAdvanceValue.trim() || '0',
      payment_terms: paymentTerms.trim() || null,
      terms_and_conditions: termsAndConditions.trim() || null,
      customer_notes: customerNotes.trim() || null,
      internal_notes: internalNotes.trim() || null,
      sections: sectionPayloads,
      items: buildItemInputs(),
    }

    setSaving(true)
    try {
      const saved = quotationId
        ? await updateQuotationDraft(accessToken, companyId, quotationId, savePayload)
        : await createQuotationDraft(accessToken, companyId, {
            ...savePayload,
            client_request_id: getOrCreatePendingDraftRequestId('manual', companyId, userId),
          })

      if (!quotationId) {
        clearPendingDraftRequestId('manual', companyId, userId)
      }
      applyDetailToState(saved)
      const savedMessage = `Saved draft quotation ${saved.quotation_number} (v${saved.version}).`
      setNotice(savedMessage)
      if (!quotationId) {
        const nextKey = `${companyId}:${saved.id}:${reloadNonce}`
        preloadedQuoteKeyRef.current = nextKey
        setLoadedQuoteKey(nextKey)
        navigate(`/quotations/${saved.id}`, {
          replace: true,
          state: { notice: savedMessage },
        })
      }
    } catch (err: unknown) {
      if (err instanceof ApiError && err.status === 409) {
        setConcurrencyConflict(true)
      }
      setSaveError(
        err instanceof ApiError ? err.message : 'Unable to save quotation draft.',
      )
    } finally {
      setSaving(false)
    }
  }

  const handleBackClick = () => {
    if (isDirty) {
      setShowUnsavedPrompt(true)
      return
    }
    navigate('/quotations')
  }

  useEffect(() => {
    const controller = new AbortController()
    fetchQuotationTemplates(accessToken, companyId, false, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return
        setDocTemplates(res.items)
        setSelectedTemplateId((prev) => {
          if (prev) return prev
          const def = res.items.find((t) => t.is_default) ?? res.items[0]
          return def?.id ?? ''
        })
      })
      .catch(() => {
        // Templates remain optional until user triggers document actions
      })
    return () => controller.abort()
  }, [accessToken, companyId])

  const handleSuggestRatesForDraft = async (targetKey?: string) => {
    const targetItems = targetKey ? items.filter((it) => it.localKey === targetKey) : items
    if (targetItems.length === 0) return
    setSuggestingRates(true)
    setSaveError(null)
    try {
      const res = await suggestRates(accessToken, companyId, {
        exclude_quotation_id: quotationId ?? null,
        items: targetItems.map((it, idx) => ({
          query_index: idx,
          item_type: it.item_type,
          catalogue_item_id: it.material_id || it.service_id || null,
          description: it.name || 'Electrical Item',
          unit: it.unit_symbol || it.unit_name,
          quantity: it.quantity || null,
          currency_code: currencyCode,
          current_rate: it.unit_price || null,
          scope_confirmed: true,
        })),
      })
      setRateSuggestions((prev) => {
        const next = { ...prev }
        for (const r of res.results) {
          const matchedItem = targetItems[r.query_index]
          if (matchedItem) next[matchedItem.localKey] = r
        }
        return next
      })
    } catch (err: unknown) {
      setSaveError(err instanceof ApiError ? err.message : 'Unable to fetch rate suggestions.')
    } finally {
      setSuggestingRates(false)
    }
  }

  const handleDownloadSavedDocument = async (format: 'pdf' | 'docx') => {
    if (!quotationId || isDirty) return
    setSaveError(null)
    setDocDownloading(format)
    try {
      const displayNum = quoteNumber ?? quotationId
      if (format === 'pdf') {
        await downloadQuotationPdf(
          accessToken,
          companyId,
          quotationId,
          displayNum,
          isFinalized ? null : selectedTemplateId || null,
        )
      } else {
        await downloadQuotationDocx(
          accessToken,
          companyId,
          quotationId,
          displayNum,
          isFinalized ? null : selectedTemplateId || null,
        )
      }
    } catch (err: unknown) {
      setSaveError(
        err instanceof ApiError
          ? err.message
          : `Failed to download ${format.toUpperCase()} document.`,
      )
    } finally {
      setDocDownloading(null)
    }
  }

  if (initialLoading) {
    return (
      <Card className="p-6">
        <p role="status" className="text-sm text-slate-600">
          Loading quotation draft...
        </p>
      </Card>
    )
  }

  if (loadError) {
    return (
      <Alert variant="error" title="Could not load quotation">
        <div className="space-y-3">
          <p>{loadError}</p>
          <Button type="button" variant="outline" onClick={() => navigate('/quotations')}>
            Back to Quotations
          </Button>
        </div>
      </Alert>
    )
  }

  const displayedSupply = calcPreview?.resolved_tax_supply ?? 'unassigned'

  return (
    <div className="space-y-6">
    <form onSubmit={handleSave} className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-amber-700">
            {quoteNumber ? `Quotation ${quoteNumber}` : 'New Draft Quotation'}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            {quoteNumber ? `${quoteNumber} (v${version ?? 1})` : 'Quotation Builder'}
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            {isFinalized
              ? 'Finalized issued quotation — document content and financial totals are locked permanently.'
              : isDirty
                ? 'Unsaved edits pending — totals reconcile with the authoritative server calculation engine.'
                : 'All saved changes are safely persisted with historical rate and customer snapshots.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" onClick={handleBackClick}>
            Back to Quotations
          </Button>
          {quotationId && (
            <Button
              type="button"
              variant="outline"
              onClick={() => navigate(`/assistant?quotationId=${encodeURIComponent(quotationId)}`)}
            >
              Ask AI Assistant
            </Button>
          )}
          {quotationId && (
            <>
              {docTemplates.length > 0 && !isFinalized && (
                <select
                  aria-label="Select document template"
                  value={selectedTemplateId}
                  onChange={(e) => setSelectedTemplateId(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900"
                >
                  {docTemplates.map((tpl) => (
                    <option key={tpl.id} value={tpl.id}>
                      {tpl.name} ({tpl.paper_size})
                    </option>
                  ))}
                </select>
              )}
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setDocPreviewMode('standard')
                  setDocPreviewOpen(true)
                }}
              >
                {isFinalized ? 'Preview Snapshot' : 'Preview Document'}
              </Button>
              <Button
                type="button"
                variant="outline"
                loading={docDownloading === 'pdf'}
                disabled={isDirty || docDownloading !== null}
                title={
                  isDirty
                    ? 'Save draft changes before downloading PDF'
                    : undefined
                }
                onClick={() => void handleDownloadSavedDocument('pdf')}
              >
                Download PDF
              </Button>
              <Button
                type="button"
                variant="outline"
                loading={docDownloading === 'docx'}
                disabled={isDirty || docDownloading !== null}
                title={
                  isDirty
                    ? 'Save draft changes before downloading Word'
                    : undefined
                }
                onClick={() => void handleDownloadSavedDocument('docx')}
              >
                Download Word
              </Button>
            </>
          )}
          {!isReadOnly && (
            <Button type="submit" loading={saving}>
              {quotationId ? 'Save Draft' : 'Create & Save Draft'}
            </Button>
          )}
        </div>
      </div>

      {isReadOnly && (
        <Alert variant="info" title="Read-only quotation view">
          {!isRoleEditor
            ? 'Your role only allows reading quotations; editing and internal contractor notes are restricted.'
            : 'Archived or non-draft quotations cannot be edited here.'}
        </Alert>
      )}

      {notice && <Alert variant="success">{notice}</Alert>}
      {concurrencyConflict && (
        <Alert variant="warning" title="Version conflict detected">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>
              Another session saved a newer version of this quotation. Reload the latest version before re-applying your edits.
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setReloadNonce((n) => n + 1)}
            >
              Reload Latest Version
            </Button>
          </div>
        </Alert>
      )}
      {saveError && !concurrencyConflict && <Alert variant="error">{saveError}</Alert>}
      {calcError && <Alert variant="warning">{calcError}</Alert>}

      {/* Customer & Header Details */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="p-5 space-y-4 lg:col-span-2">
          <h2 className="text-base font-semibold text-slate-900">
            Customer & Project Details
          </h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <CustomerPicker
                id="quote-customer-select"
                ariaLabel="Select customer"
                label="Customer"
                accessToken={accessToken}
                companyId={companyId}
                customers={customers}
                value={customerId}
                disabled={isReadOnly || customersLoading}
                required
                canCreate={isRoleEditor && !isReadOnly}
                placeholder={
                  customersLoading
                    ? 'Loading customers...'
                    : customers.length === 0
                      ? 'No active customers found — click + New customer'
                      : 'Choose a customer...'
                }
                onChange={(nextId) => handleCustomerChange(nextId)}
                onCustomerCreated={(created) => {
                  setCustomers((prev) =>
                    prev.some((c) => c.id === created.id) ? prev : [created, ...prev],
                  )
                }}
              />
            </div>

            <div className="sm:col-span-2">
              <Input
                label="Quotation title"
                value={title}
                disabled={isReadOnly}
                required
                maxLength={200}
                placeholder="e.g. Main LT Panel & Distribution Board Supply"
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>

            <Input
              label="Project / Site name"
              value={projectName}
              disabled={isReadOnly}
              maxLength={200}
              placeholder="e.g. Tower B Electrical Fit-Out"
              onChange={(e) => setProjectName(e.target.value)}
            />
            <Input
              label="Reference #"
              value={referenceNumber}
              disabled={isReadOnly}
              maxLength={100}
              placeholder="Tender / RFQ ref"
              onChange={(e) => setReferenceNumber(e.target.value)}
            />
            <Input
              label="Quotation date"
              type="date"
              value={quotationDate}
              disabled={isReadOnly}
              required
              onChange={(e) => setQuotationDate(e.target.value)}
            />
            <Input
              label="Valid until"
              type="date"
              value={validityDate}
              disabled={isReadOnly}
              onChange={(e) => setValidityDate(e.target.value)}
            />
          </div>

          {selectedCustomer && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700 grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <span className="font-semibold text-slate-900">Billing Snapshot:</span>{' '}
                {selectedCustomer.billing_address || 'Not provided'}
                {selectedCustomer.city ? `, ${selectedCustomer.city}` : ''}
                {selectedCustomer.state ? `, ${selectedCustomer.state}` : ''}
              </div>
              <div>
                <span className="font-semibold text-slate-900">Site / GSTIN:</span>{' '}
                {selectedCustomer.site_address || 'Same / not set'}
                {selectedCustomer.tax_id ? ` • Tax ID: ${selectedCustomer.tax_id}` : ''}
              </div>
            </div>
          )}
        </Card>

        {/* GST & Discount Configuration */}
        <Card className="p-5 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">
            GST & Place of Supply
          </h2>

          <div className="space-y-3">
            <Input
              label="Supplier / Company state"
              value={companyState}
              disabled={isReadOnly}
              placeholder="e.g. Maharashtra"
              onChange={(e) => setCompanyState(e.target.value)}
            />
            <Input
              label="Place of supply state"
              value={placeOfSupplyState}
              disabled={isReadOnly}
              placeholder="e.g. Maharashtra or Karnataka"
              onChange={(e) => setPlaceOfSupplyState(e.target.value)}
            />

            <div className="space-y-1.5">
              <label
                htmlFor="gst-pricing-mode"
                className="block text-sm font-medium text-slate-700"
              >
                Rate pricing mode
              </label>
              <select
                id="gst-pricing-mode"
                value={gstPricingMode}
                disabled={isReadOnly}
                onChange={(e) => setGstPricingMode(e.target.value as GstPricingMode)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
              >
                <option value="exclusive">GST Exclusive (Rate + GST)</option>
                <option value="inclusive">GST Inclusive (GST extracted from rate)</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="tax-supply-mode"
                className="block text-sm font-medium text-slate-700"
              >
                GST tax treatment
              </label>
              <select
                id="tax-supply-mode"
                value={taxMode}
                disabled={isReadOnly}
                onChange={(e) => setTaxMode(e.target.value as TaxMode)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900"
              >
                <option value="auto">Auto (Compare Supplier & Supply States)</option>
                <option value="cgst_sgst">Intra-State (CGST + SGST)</option>
                <option value="igst">Inter-State (IGST)</option>
              </select>
              <p className="text-xs text-slate-500">
                Active treatment:{' '}
                <strong className="uppercase">{displayedSupply.replace('_', ' + ')}</strong>
                {displayedSupply === 'unassigned' &&
                  ' (enter states or pick CGST+SGST / IGST explicitly)'}
              </p>
            </div>
          </div>
        </Card>
      </div>

      {/* Catalogue Pickers + Sections & Line Items */}
      {!isReadOnly && (
        <Card className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-slate-900">
              Quick-Add Items & Sections
            </h2>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="outline" size="sm" onClick={handleAddSection}>
                Add Section
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isReadOnly || suggestingRates || items.length === 0}
                onClick={() => void handleSuggestRatesForDraft()}
              >
                {suggestingRates ? 'Suggesting Rates...' : 'Suggest Rates'}
              </Button>
              <Button type="button" size="sm" onClick={handleAddCustomItem}>
                Add Custom Item
              </Button>
            </div>
          </div>

          <CatalogueMatchAssistant
            accessToken={accessToken}
            companyId={companyId}
            currencyCode={currencyCode}
            defaultTaxRate={Number(defaultTaxRate).toFixed(2)}
            canEditEmbeddings={isRoleEditor}
            onApplySelections={handleApplyMatchedSelections}
          />

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {/* Searchable Material Picker */}
            <div className="rounded-lg border border-slate-200 p-3 space-y-2">
              <label
                htmlFor="material-picker-search"
                className="block text-xs font-semibold uppercase tracking-wide text-slate-600"
              >
                Materials Catalogue {materialsBusy && '(Searching...)'}
              </label>
              <input
                id="material-picker-search"
                type="search"
                value={materialQuery}
                onChange={(e) => setMaterialQuery(e.target.value)}
                placeholder="Search materials by name, SKU, or brand..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
              />
              <div className="max-h-36 overflow-y-auto divide-y divide-slate-100">
                {materialOptions.length === 0 ? (
                  <p className="py-2 text-xs text-slate-500">No active materials found.</p>
                ) : (
                  materialOptions.map((m) => (
                    <div
                      key={m.id}
                      className="flex items-center justify-between gap-2 py-1.5 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-slate-900 truncate block">
                          {m.name}
                        </span>
                        <span className="text-slate-500">
                          {m.material_code ? `${m.material_code} • ` : ''}
                          {formatMoney(m.selling_price, currencyCode)} / {m.unit_symbol || m.unit_name || 'Nos'} ({m.gst_rate}% GST)
                        </span>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleAddMaterial(m)}
                      >
                        + Material
                      </Button>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Searchable Service Picker */}
            <div className="rounded-lg border border-slate-200 p-3 space-y-2">
              <label
                htmlFor="service-picker-search"
                className="block text-xs font-semibold uppercase tracking-wide text-slate-600"
              >
                Labour & Services Catalogue {servicesBusy && '(Searching...)'}
              </label>
              <input
                id="service-picker-search"
                type="search"
                value={serviceQuery}
                onChange={(e) => setServiceQuery(e.target.value)}
                placeholder="Search services by name, code, or SAC..."
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
              />
              <div className="max-h-36 overflow-y-auto divide-y divide-slate-100">
                {serviceOptions.length === 0 ? (
                  <p className="py-2 text-xs text-slate-500">No active services found.</p>
                ) : (
                  serviceOptions.map((s) => (
                    <div
                      key={s.id}
                      className="flex items-center justify-between gap-2 py-1.5 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-slate-900 truncate block">
                          {s.name}
                        </span>
                        <span className="text-slate-500">
                          {s.service_code ? `${s.service_code} • ` : ''}
                          {formatMoney(s.selling_price, currencyCode)} / {s.unit_symbol || s.unit_name || 'Job'} ({s.gst_rate}% GST)
                        </span>
                      </div>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleAddService(s)}
                      >
                        + Service
                      </Button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </Card>
      )}

      {/* Optional Sections Ordering */}
      {sections.length > 0 && (
        <Card className="p-5 space-y-3">
          <h2 className="text-base font-semibold text-slate-900">Quotation Sections</h2>
          <div className="space-y-2">
            {sections.map((sec, idx) => (
              <div
                key={sec.key}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5"
              >
                <span className="text-xs font-mono text-slate-500 w-6">#{idx + 1}</span>
                <input
                  type="text"
                  aria-label={`Section ${idx + 1} title`}
                  disabled={isReadOnly}
                  value={sec.title}
                  onChange={(e) =>
                    setSections((prev) =>
                      prev.map((row) =>
                        row.key === sec.key ? { ...row, title: e.target.value } : row,
                      ),
                    )
                  }
                  className="flex-1 min-w-[180px] rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder="Section title"
                />
                <input
                  type="text"
                  aria-label={`Section ${idx + 1} description`}
                  disabled={isReadOnly}
                  value={sec.description}
                  onChange={(e) =>
                    setSections((prev) =>
                      prev.map((row) =>
                        row.key === sec.key ? { ...row, description: e.target.value } : row,
                      ),
                    )
                  }
                  className="flex-1 min-w-[180px] rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder="Optional scope description"
                />
                {!isReadOnly && (
                  <div className="flex items-center gap-1">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={idx === 0}
                      onClick={() => handleMoveSection(idx, -1)}
                    >
                      Up
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={idx === sections.length - 1}
                      onClick={() => handleMoveSection(idx, 1)}
                    >
                      Down
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => handleRemoveSection(sec.key)}
                    >
                      Remove
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Line Items Table */}
      <Card className="p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-slate-900">
            Line Items ({items.length})
          </h2>
          {calculating && (
            <span className="text-xs text-slate-500">Recalculating totals...</span>
          )}
        </div>

        {items.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-500">
            No line items yet. Add materials, services, or custom items above.
          </p>
        ) : (
          <div className="space-y-3">
            {items.map((item, idx) => {
              const calcLine = calcPreview?.items[idx]
              return (
                <div
                  key={item.localKey}
                  data-testid={`quote-item-row-${idx}`}
                  className="rounded-lg border border-slate-200 bg-white p-3 space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="font-mono font-semibold text-slate-600">
                        Line {idx + 1}
                      </span>
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-medium uppercase text-slate-700">
                        {item.item_type}
                      </span>
                      {item.item_code && (
                        <span className="font-mono text-slate-500">{item.item_code}</span>
                      )}
                    </div>

                    {!isReadOnly && (
                      <div className="flex items-center gap-1">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={idx === 0}
                          onClick={() => setItems((prev) => swapArrayItems(prev, idx, idx - 1))}
                        >
                          Up
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={idx === items.length - 1}
                          onClick={() => setItems((prev) => swapArrayItems(prev, idx, idx + 1))}
                        >
                          Down
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() =>
                            setItems((prev) =>
                              prev.filter((r) => r.localKey !== item.localKey),
                            )
                          }
                        >
                          Remove
                        </Button>
                      </div>
                    )}
                  </div>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
                    <div className="lg:col-span-2">
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Item name *
                      </label>
                      <input
                        type="text"
                        aria-label={`Line ${idx + 1} name`}
                        disabled={isReadOnly}
                        value={item.name}
                        required
                        onChange={(e) =>
                          updateItemField(item.localKey, 'name', e.target.value)
                        }
                        className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                        placeholder="Item or scope title"
                      />
                    </div>

                    {sections.length > 0 && (
                      <div>
                        <label className="block text-xs font-medium text-slate-600 mb-1">
                          Section
                        </label>
                        <select
                          aria-label={`Line ${idx + 1} section`}
                          disabled={isReadOnly}
                          value={item.sectionKey ?? ''}
                          onChange={(e) =>
                            updateItemField(
                              item.localKey,
                              'sectionKey',
                              e.target.value || null,
                            )
                          }
                          className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
                        >
                          <option value="">General</option>
                          {sections.map((s) => (
                            <option key={s.key} value={s.key}>
                              {s.title}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Quantity *
                      </label>
                      <input
                        type="number"
                        aria-label={`Line ${idx + 1} quantity`}
                        disabled={isReadOnly}
                        min="0.001"
                        step="0.001"
                        value={item.quantity}
                        onWheel={(e) => e.currentTarget.blur()}
                        onChange={(e) =>
                          updateItemField(item.localKey, 'quantity', e.target.value)
                        }
                        className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Unit
                      </label>
                      <input
                        type="text"
                        aria-label={`Line ${idx + 1} unit`}
                        disabled={isReadOnly}
                        value={item.unit_name}
                        onChange={(e) =>
                          updateItemField(item.localKey, 'unit_name', e.target.value)
                        }
                        className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Unit price *
                      </label>
                      <input
                        type="number"
                        aria-label={`Line ${idx + 1} unit price`}
                        disabled={isReadOnly}
                        min="0"
                        step="0.01"
                        value={item.unit_price}
                        onWheel={(e) => e.currentTarget.blur()}
                        onChange={(e) =>
                          updateItemField(item.localKey, 'unit_price', e.target.value)
                        }
                        className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                      />
                      {item.item_type === 'service' &&
                        !isReadOnly &&
                        (item.unit_price.trim() === '' ||
                          Number(item.unit_price) === 0) && (
                          <p className="mt-0.5 text-[10px] font-medium text-amber-700">
                            {item.unit_price.trim() === ''
                              ? 'Enter rate (0.00 if free)'
                              : 'Zero rate — confirm if free'}
                          </p>
                        )}
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Item discount
                      </label>
                      <div className="flex gap-1">
                        <select
                          aria-label={`Line ${idx + 1} discount type`}
                          disabled={isReadOnly}
                          value={item.discount_type}
                          onChange={(e) =>
                            updateItemField(
                              item.localKey,
                              'discount_type',
                              e.target.value as DiscountType,
                            )
                          }
                          className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs"
                        >
                          <option value="none">None</option>
                          <option value="percentage">%</option>
                          <option value="fixed">Fixed</option>
                        </select>
                        {item.discount_type !== 'none' && (
                          <input
                            type="number"
                            aria-label={`Line ${idx + 1} discount value`}
                            disabled={isReadOnly}
                            min="0"
                            step="0.01"
                            value={item.discount_value}
                            onWheel={(e) => e.currentTarget.blur()}
                            onChange={(e) =>
                              updateItemField(
                                item.localKey,
                                'discount_value',
                                e.target.value,
                              )
                            }
                            className="w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
                          />
                        )}
                      </div>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        Tax treatment
                      </label>
                      <select
                        aria-label={`Line ${idx + 1} tax treatment`}
                        disabled={isReadOnly}
                        value={item.tax_treatment}
                        onChange={(e) =>
                          updateItemField(
                            item.localKey,
                            'tax_treatment',
                            e.target.value as TaxTreatment,
                          )
                        }
                        className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
                      >
                        <option value="taxable">Taxable</option>
                        <option value="zero_rated">Zero-rated (0%)</option>
                        <option value="exempt">Exempt (0%)</option>
                      </select>
                    </div>

                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">
                        GST %
                      </label>
                      <input
                        type="number"
                        aria-label={`Line ${idx + 1} GST rate`}
                        disabled={isReadOnly || item.tax_treatment !== 'taxable'}
                        min="0"
                        max="100"
                        step="0.01"
                        value={item.gst_rate}
                        onWheel={(e) => e.currentTarget.blur()}
                        onChange={(e) =>
                          updateItemField(item.localKey, 'gst_rate', e.target.value)
                        }
                        className="w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                      />
                    </div>
                  </div>

                  {!isReadOnly && rateSuggestions[item.localKey] && (
                    <RateSuggestionBadgeCard
                      result={rateSuggestions[item.localKey]}
                      currencyCode={currencyCode}
                      canUndo={rateUndoMap[item.localKey] !== undefined}
                      onAccept={(rate) => {
                        setRateUndoMap((prev) => ({
                          ...prev,
                          [item.localKey]: item.unit_price,
                        }))
                        updateItemField(item.localKey, 'unit_price', rate)
                        const res = rateSuggestions[item.localKey]
                        void recordRateFeedback(accessToken, companyId, {
                          quotation_id: quotationId ?? null,
                          item_type: res.item_type,
                          catalogue_item_id: res.catalogue_item_id,
                          decision: 'accepted',
                          suggested_rate: res.suggested_rate,
                          chosen_rate: rate,
                          currency_code: currencyCode,
                          confidence_category: res.confidence_category,
                          evidence_count: res.comparable_evidence_count,
                        }).catch(() => undefined)
                      }}
                      onUndo={() => {
                        const prevRate = rateUndoMap[item.localKey]
                        if (prevRate === undefined) return
                        updateItemField(item.localKey, 'unit_price', prevRate)
                        setRateUndoMap((prev) => {
                          const next = { ...prev }
                          delete next[item.localKey]
                          return next
                        })
                      }}
                      onDismiss={() => {
                        const res = rateSuggestions[item.localKey]
                        setRateSuggestions((prev) => {
                          const next = { ...prev }
                          delete next[item.localKey]
                          return next
                        })
                        void recordRateFeedback(accessToken, companyId, {
                          quotation_id: quotationId ?? null,
                          item_type: res.item_type,
                          catalogue_item_id: res.catalogue_item_id,
                          decision: 'dismissed',
                          suggested_rate: res.suggested_rate,
                          currency_code: currencyCode,
                          confidence_category: res.confidence_category,
                          evidence_count: res.comparable_evidence_count,
                        }).catch(() => undefined)
                      }}
                    />
                  )}

                  {calcLine && (
                    <div className="flex flex-wrap items-center justify-end gap-4 pt-2 border-t border-slate-100 text-xs text-slate-600">
                      <span>
                        Taxable:{' '}
                        <strong className="text-slate-900">
                          {formatMoney(calcLine.line_taxable_amount, currencyCode)}
                        </strong>
                      </span>
                      <span>
                        Tax:{' '}
                        <strong className="text-slate-900">
                          {formatMoney(calcLine.line_tax_amount, currencyCode)}
                        </strong>
                      </span>
                      <span>
                        Line Total:{' '}
                        <strong className="text-slate-900">
                          {formatMoney(calcLine.line_total, currencyCode)}
                        </strong>
                      </span>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </Card>

      {/* Summary & Terms */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="p-5 space-y-4 lg:col-span-2">
          <h2 className="text-base font-semibold text-slate-900">
            Terms & Notes
          </h2>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="quote-payment-terms"
                className="block text-sm font-medium text-slate-700"
              >
                Payment terms
              </label>
              <textarea
                id="quote-payment-terms"
                rows={3}
                disabled={isReadOnly}
                value={paymentTerms}
                onChange={(e) => setPaymentTerms(e.target.value)}
                placeholder="e.g. 50% advance with PO, 40% on delivery, 10% after commissioning"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="quote-customer-notes"
                className="block text-sm font-medium text-slate-700"
              >
                Customer-facing notes
              </label>
              <textarea
                id="quote-customer-notes"
                rows={3}
                disabled={isReadOnly}
                value={customerNotes}
                onChange={(e) => setCustomerNotes(e.target.value)}
                placeholder="Visible on customer quotation"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <label
                htmlFor="quote-terms-conditions"
                className="block text-sm font-medium text-slate-700"
              >
                Terms & conditions
              </label>
              <textarea
                id="quote-terms-conditions"
                rows={3}
                disabled={isReadOnly}
                value={termsAndConditions}
                onChange={(e) => setTermsAndConditions(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900"
              />
            </div>

            {isRoleEditor && (
              <div className="space-y-1.5 sm:col-span-2">
                <label
                  htmlFor="quote-internal-notes"
                  className="block text-sm font-medium text-slate-700"
                >
                  Internal contractor notes (hidden from customers & viewer role)
                </label>
                <textarea
                  id="quote-internal-notes"
                  rows={2}
                  disabled={isReadOnly}
                  value={internalNotes}
                  onChange={(e) => setInternalNotes(e.target.value)}
                  placeholder="Margin assumptions, supplier reminders..."
                  className="w-full rounded-lg border border-amber-200 bg-amber-50/40 px-3 py-2 text-sm text-slate-900"
                />
              </div>
            )}
          </div>
        </Card>

        {/* Financial Summary Card */}
        <Card className="p-5 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">
            Financial Summary
          </h2>

          <div className="space-y-2 border-b border-slate-200 pb-3">
            <label className="block text-xs font-medium text-slate-600">
              Quotation-level discount
            </label>
            <div className="flex gap-2">
              <select
                aria-label="Quotation discount type"
                disabled={isReadOnly}
                value={quoteDiscountType}
                onChange={(e) => {
                  const nextType = e.target.value as DiscountType
                  setQuoteDiscountType(nextType)
                  if (nextType === 'none') setQuoteDiscountValue('0.00')
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="none">None</option>
                <option value="percentage">Percentage (%)</option>
                <option value="fixed">Fixed Amount</option>
              </select>

              {quoteDiscountType !== 'none' && (
                <input
                  type="number"
                  aria-label="Quotation discount value"
                  disabled={isReadOnly}
                  min="0"
                  step="0.01"
                  value={quoteDiscountValue}
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setQuoteDiscountValue(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              )}
            </div>
          </div>

          <div className="space-y-2 border-b border-slate-200 pb-3">
            <label className="block text-xs font-medium text-slate-600">
              Requested Advance
            </label>
            <div className="flex gap-2">
              <select
                aria-label="Requested advance type"
                disabled={isReadOnly}
                value={requestedAdvanceType}
                onChange={(e) => {
                  const nextType = e.target.value as RequestedAdvanceType
                  setRequestedAdvanceType(nextType)
                  if (nextType === 'none') setRequestedAdvanceValue('0.00')
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
              >
                <option value="none">None</option>
                <option value="percentage">Percentage (%)</option>
                <option value="fixed">Fixed Amount</option>
              </select>

              {requestedAdvanceType !== 'none' && (
                <input
                  type="number"
                  aria-label="Requested advance value"
                  disabled={isReadOnly}
                  min="0"
                  max={requestedAdvanceType === 'percentage' ? '100' : undefined}
                  step="0.01"
                  value={requestedAdvanceValue}
                  onWheel={(e) => e.currentTarget.blur()}
                  onChange={(e) => setRequestedAdvanceValue(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm"
                />
              )}
            </div>
          </div>

          <dl className="space-y-2 text-sm">
            <div className="flex justify-between text-slate-600">
              <dt>Gross Subtotal</dt>
              <dd>{formatMoney(calcPreview?.gross_subtotal ?? '0.00', currencyCode)}</dd>
            </div>
            <div className="flex justify-between text-slate-600">
              <dt>Item Discounts</dt>
              <dd>- {formatMoney(calcPreview?.item_discount_total ?? '0.00', currencyCode)}</dd>
            </div>
            <div className="flex justify-between text-slate-600">
              <dt>Quotation Discount</dt>
              <dd>- {formatMoney(calcPreview?.quote_discount_amount ?? '0.00', currencyCode)}</dd>
            </div>
            <div className="flex justify-between font-medium text-slate-900 pt-1 border-t border-slate-100">
              <dt>Taxable Amount</dt>
              <dd>{formatMoney(calcPreview?.taxable_amount ?? '0.00', currencyCode)}</dd>
            </div>
            {displayedSupply === 'cgst_sgst' && (
              <>
                <div className="flex justify-between text-slate-600">
                  <dt>CGST</dt>
                  <dd>{formatMoney(calcPreview?.cgst_amount ?? '0.00', currencyCode)}</dd>
                </div>
                <div className="flex justify-between text-slate-600">
                  <dt>SGST</dt>
                  <dd>{formatMoney(calcPreview?.sgst_amount ?? '0.00', currencyCode)}</dd>
                </div>
              </>
            )}
            {displayedSupply === 'igst' && (
              <div className="flex justify-between text-slate-600">
                <dt>IGST</dt>
                <dd>{formatMoney(calcPreview?.igst_amount ?? '0.00', currencyCode)}</dd>
              </div>
            )}
            <div className="flex justify-between text-slate-600">
              <dt>Total GST</dt>
              <dd>{formatMoney(calcPreview?.tax_amount ?? '0.00', currencyCode)}</dd>
            </div>
            <div className="rounded-xl bg-[#EAF1FF] border border-[#D4E2FF] p-3.5 space-y-1.5 mt-2">
              <div className="flex justify-between items-baseline">
                <dt className="text-xs font-medium text-[#225BDC]">Grand Total</dt>
                <dd
                  data-testid="quote-grand-total"
                  className="text-xl font-bold text-[#225BDC] tabular-nums"
                >
                  {hasInvalidQuoteTerms || Boolean(calcError)
                    ? '— (fix invalid input)'
                    : formatMoney(calcPreview?.grand_total ?? '0.00', currencyCode)}
                </dd>
              </div>
              {Number(calcPreview?.requested_advance_amount ?? 0) > 0 && (
                <div className="flex justify-between text-xs font-medium text-[#192943] pt-1.5 border-t border-[#CBD8F5]">
                  <dt>Requested Advance</dt>
                  <dd data-testid="quote-requested-advance" className="tabular-nums font-semibold">
                    {formatMoney(
                      calcPreview?.requested_advance_amount ?? '0.00',
                      currencyCode,
                    )}
                  </dd>
                </div>
              )}
            </div>
          </dl>

          {!isReadOnly && (
            <Button type="submit" loading={saving} className="w-full">
              {quotationId ? 'Save Draft' : 'Create & Save Draft'}
            </Button>
          )}
        </Card>
      </div>
    </form>

      {quotationId && loadedDetail && (
        <QuotationManagementPanel
          accessToken={accessToken}
          companyId={companyId}
          activeRole={activeRole}
          detail={loadedDetail}
          isDirty={isDirty}
          selectedTemplateId={selectedTemplateId}
          onDetailUpdated={(updated, nextNotice) => {
            applyDetailToState(updated)
            if (nextNotice) setNotice(nextNotice)
          }}
          onOpenBalancePreview={() => {
            setDocPreviewMode('balance_statement')
            setDocPreviewOpen(true)
          }}
          onOpenFinalizedPreview={() => {
            setDocPreviewMode('standard')
            setDocPreviewOpen(true)
          }}
          onDuplicate={() => setDuplicateOpen(true)}
          onOpenRevision={(revId) => navigate(`/quotations/${revId}`)}
        />
      )}

      {docPreviewOpen && quotationId && (
        <QuotationDocumentPreviewModal
          accessToken={accessToken}
          companyId={companyId}
          quotationId={quotationId}
          quotationNumber={quoteNumber ?? quotationId}
          initialTemplateId={selectedTemplateId || null}
          expectedVersion={version}
          canAssignTemplate={!isReadOnly && docPreviewMode === 'standard'}
          isFinalized={isFinalized}
          mode={docPreviewMode}
          hasUnsavedChanges={isDirty}
          onClose={() => setDocPreviewOpen(false)}
          onTemplateAssigned={(tplId, nextVersion) => {
            setSelectedTemplateId(tplId)
            if (typeof nextVersion === 'number') {
              setVersion(nextVersion)
              if (quoteNumber) {
                setNotice(`Updated template selection for ${quoteNumber} (v${nextVersion}).`)
              } else {
                setNotice(`Updated template selection (v${nextVersion}).`)
              }
            }
          }}
        />
      )}

      {duplicateOpen && loadedDetail && (
        <QuotationDuplicateModal
          accessToken={accessToken}
          companyId={companyId}
          sourceQuote={loadedDetail}
          onClose={() => setDuplicateOpen(false)}
          onDuplicated={(created) => {
            setDuplicateOpen(false)
            navigate(`/quotations/${created.id}`, {
              state: {
                notice: `Duplicated ${loadedDetail.quotation_number} into new draft ${created.quotation_number}.`,
              },
            })
          }}
        />
      )}

      {/* Unsaved-Change Protection Prompt */}
      {showUnsavedPrompt && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="unsaved-quote-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4"
        >
          <Card className="w-full max-w-md p-6 space-y-4 bg-white">
            <h2 id="unsaved-quote-title" className="text-lg font-semibold text-slate-900">
              Discard unsaved quotation changes?
            </h2>
            <p className="text-sm text-slate-600">
              You have unsaved changes to this quotation draft. Leaving now will discard them.
            </p>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setShowUnsavedPrompt(false)}
              >
                Keep Editing
              </Button>
              <Button
                type="button"
                onClick={() => navigate('/quotations')}
              >
                Discard & Leave
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}

export function QuotationEditorPage() {
  const { quotationId } = useParams<{ quotationId?: string }>()
  const navigate = useNavigate()
  const { session, user } = useAuth()
  const { activeCompanyId, activeCompany, activeMembership, activeRole } = useTenant()
  const accessToken = session?.access_token ?? null
  const userId = user?.id ?? 'anon'
  const prevCompanyRef = useRef<string | null>(activeCompanyId)

  useEffect(() => {
    if (
      prevCompanyRef.current &&
      activeCompanyId &&
      prevCompanyRef.current !== activeCompanyId
    ) {
      navigate('/quotations', { replace: true })
    }
    prevCompanyRef.current = activeCompanyId
  }, [activeCompanyId, navigate])

  const currencyCode = activeCompany?.currency_code ?? 'INR'
  const defaultTaxRate = activeCompany?.default_tax_rate ?? 0
  const defaultTerms =
    activeCompany?.terms_and_conditions ??
    activeMembership?.company?.terms_and_conditions ??
    null

  return (
    <DashboardLayout>
      {accessToken && activeCompanyId && activeRole ? (
        <QuotationEditorWorkspace
          key={`${userId}:${activeCompanyId}:${quotationId ?? 'new'}`}
          accessToken={accessToken}
          userId={userId}
          companyId={activeCompanyId}
          quotationId={quotationId}
          activeRole={activeRole}
          currencyCode={currencyCode}
          defaultTaxRate={defaultTaxRate}
          defaultTerms={defaultTerms}
        />
      ) : (
        <Card className="p-6 text-sm text-slate-600">
          Select an active company to build a quotation.
        </Card>
      )}
    </DashboardLayout>
  )
}
