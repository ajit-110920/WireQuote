import type {
  AuthMeResponse,
  CompanyCreatePayload,
  CompanyResponse,
  CompanyUpdatePayload,
} from '@/types/auth'
import type {
  AISmokeTestResponse,
  AIStatusResponse,
  AIUsageResponse,
  CompanyAISettingsResponse,
  CompanyAISettingsUpdatePayload,
} from '@/types/ai'
import type {
  CatalogueMatchBatchResponse,
  CatalogueMatchQueryItem,
  CatalogueMatchStatusResponse,
  CatalogueReindexResponse,
} from '@/types/catalogueMatch'
import type {
  RateFeedbackPayload,
  RateSettingsResponse,
  RateSuggestionBatchPayload,
  RateSuggestionBatchResponse,
} from '@/types/rateSuggestion'
import type {
  AssistantConversationDetailResponse,
  AssistantConversationListResponse,
  AssistantConversationResponse,
  AssistantProposalResolveResponse,
  AssistantSuggestedPromptsResponse,
  AssistantTurnResponse,
  PreferredLanguage,
} from '@/types/assistant'
import type {
  NLQuotationGeneratePayload,
  NLQuotationProposalResponse,
} from '@/types/nlQuotation'
import type {
  HistoricalBulkUploadResponse,
  HistoricalDocumentDetailResponse,
  HistoricalDocumentListResponse,
  HistoricalDocumentSummary,
  HistoricalSaveReviewPayload,
  HistoricalSearchResponse,
} from '@/types/historical'
import type {
  CustomerCreatePayload,
  CustomerListParams,
  CustomerListResponse,
  CustomerResponse,
  CustomerUpdatePayload,
} from '@/types/customer'
import type { HealthStatus } from '@/types/health'
import type {
  QuotationActivityListResponse,
  QuotationDashboardMetricsResponse,
  QuotationDetailResponse,
  QuotationDraftSavePayload,
  QuotationDuplicatePayload,
  QuotationFinalizePayload,
  QuotationListParams,
  QuotationListResponse,
  QuotationNumberConfigResponse,
  QuotationNumberConfigUpdatePayload,
  QuotationPaymentMutationResponse,
  QuotationPaymentsListResponse,
  QuotationPreviewPayload,
  QuotationPreviewResponse,
  QuotationRevisionCreatePayload,
  QuotationRevisionsListResponse,
  QuotationSummaryResponse,
  QuotationTransitionPayload,
  RecordPaymentPayload,
  ReversePaymentPayload,
} from '@/types/quotation'
import type {
  QuotationDocumentPreviewResponse,
  QuotationDocumentTemplateCreatePayload,
  QuotationDocumentTemplateResponse,
  QuotationDocumentTemplateUpdatePayload,
  QuotationSnapshotSummaryResponse,
  QuotationTemplateListResponse,
} from '@/types/quotationDocument'
import type {
  BootstrapDefaultsResponse,
  MaterialCategoryPayload,
  MaterialCategoryResponse,
  MaterialImportConfirmPayload,
  MaterialImportConfirmResponse,
  MaterialImportPreviewResponse,
  MaterialListParams,
  MaterialListResponse,
  MaterialPayload,
  MaterialResponse,
  MaterialStatusFilter,
  MaterialUnitPayload,
  MaterialUnitResponse,
} from '@/types/material'
import type {
  ServiceCategoryPayload,
  ServiceCategoryResponse,
  ServiceImportConfirmPayload,
  ServiceImportConfirmResponse,
  ServiceImportPreviewResponse,
  ServiceListParams,
  ServiceListResponse,
  ServicePayload,
  ServiceResponse,
  ServiceStatusFilter,
} from '@/types/service'

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, '')
}

async function extractErrorMessage(
  response: Response,
  fallback: string,
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string' && body.detail.trim()) {
      return body.detail
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as { msg?: unknown }
      if (typeof first?.msg === 'string' && first.msg.trim()) {
        return first.msg
      }
    }
  } catch {
    // Ignore non-JSON error responses
  }
  return fallback
}

async function requestJson<T>(
  path: string,
  options: {
    method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
    accessToken: string
    companyId?: string
    body?: unknown
    fallbackError: string
    signal?: AbortSignal
  },
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    Authorization: `Bearer ${options.accessToken}`,
  }
  if (options.companyId) {
    headers['X-Company-ID'] = options.companyId
  }
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(`${getApiBaseUrl()}${path}`, {
    method: options.method,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
  })

  if (!response.ok) {
    const message = await extractErrorMessage(response, options.fallbackError)
    throw new ApiError(response.status, `${message}${message.includes('status') ? '' : ''}`)
  }

  return (await response.json()) as T
}

export async function fetchHealthStatus(
  signal?: AbortSignal,
): Promise<HealthStatus> {
  const url = `${getApiBaseUrl()}/api/v1/health`
  const response = await fetch(url, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error(`Health check failed with status ${response.status}`)
  }

  return (await response.json()) as HealthStatus
}

export async function fetchAuthMe(
  accessToken: string,
  signal?: AbortSignal,
): Promise<AuthMeResponse> {
  return requestJson<AuthMeResponse>('/api/v1/auth/me', {
    method: 'GET',
    accessToken,
    fallbackError: 'Session verification failed',
    signal,
  })
}

export async function createCompany(
  accessToken: string,
  payload: CompanyCreatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies', {
    method: 'POST',
    accessToken,
    body: payload,
    fallbackError: 'Company creation failed',
    signal,
  })
}

export async function fetchCurrentCompany(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies/current', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load company profile',
    signal,
  })
}

export async function updateCurrentCompany(
  accessToken: string,
  companyId: string,
  payload: CompanyUpdatePayload,
  signal?: AbortSignal,
): Promise<CompanyResponse> {
  return requestJson<CompanyResponse>('/api/v1/companies/current', {
    method: 'PATCH',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to update company profile',
    signal,
  })
}

export async function fetchCustomers(
  accessToken: string,
  companyId: string,
  params: CustomerListParams = {},
  signal?: AbortSignal,
): Promise<CustomerListResponse> {
  const query = new URLSearchParams()
  if (params.page) {
    query.set('page', String(params.page))
  }
  if (params.pageSize) {
    query.set('page_size', String(params.pageSize))
  }
  if (params.search && params.search.trim()) {
    query.set('search', params.search.trim())
  }
  if (params.status) {
    query.set('status', params.status)
  }
  if (params.customerType) {
    query.set('customer_type', params.customerType)
  }
  if (params.sortBy) {
    query.set('sort_by', params.sortBy)
  }
  if (params.sortDir) {
    query.set('sort_dir', params.sortDir)
  }

  const qs = query.toString()
  return requestJson<CustomerListResponse>(
    `/api/v1/customers${qs ? `?${qs}` : ''}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load customers',
      signal,
    },
  )
}

export async function fetchCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load customer',
      signal,
    },
  )
}

export async function createCustomer(
  accessToken: string,
  companyId: string,
  payload: CustomerCreatePayload,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>('/api/v1/customers', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create customer',
    signal,
  })
}

export async function updateCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  payload: CustomerUpdatePayload,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update customer',
      signal,
    },
  )
}

export async function archiveCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive customer',
      signal,
    },
  )
}

export async function restoreCustomer(
  accessToken: string,
  companyId: string,
  customerId: string,
  signal?: AbortSignal,
): Promise<CustomerResponse> {
  return requestJson<CustomerResponse>(
    `/api/v1/customers/${encodeURIComponent(customerId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore customer',
      signal,
    },
  )
}

async function downloadAuthenticatedBlob(
  path: string,
  accessToken: string,
  companyId: string,
  defaultFilename: string,
  fallbackError: string,
): Promise<void> {
  const response = await fetch(`${getApiBaseUrl()}${path}`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'X-Company-ID': companyId,
    },
  })

  if (!response.ok) {
    const message = await extractErrorMessage(response, fallbackError)
    throw new ApiError(response.status, message)
  }

  const blob = await response.blob()
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const match = disposition.match(/filename="?([^"]+)"?/i)
  const filename = match?.[1] || defaultFilename

  const objectUrl = URL.createObjectURL(blob)
  try {
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

export async function fetchMaterialCategories(
  accessToken: string,
  companyId: string,
  status: MaterialStatusFilter = 'active',
  signal?: AbortSignal,
): Promise<MaterialCategoryResponse[]> {
  return requestJson<MaterialCategoryResponse[]>(
    `/api/v1/materials/categories?status=${encodeURIComponent(status)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load material categories',
      signal,
    },
  )
}

export async function createMaterialCategory(
  accessToken: string,
  companyId: string,
  payload: MaterialCategoryPayload,
): Promise<MaterialCategoryResponse> {
  return requestJson<MaterialCategoryResponse>('/api/v1/materials/categories', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create material category',
  })
}

export async function updateMaterialCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
  payload: Partial<MaterialCategoryPayload>,
): Promise<MaterialCategoryResponse> {
  return requestJson<MaterialCategoryResponse>(
    `/api/v1/materials/categories/${encodeURIComponent(categoryId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update material category',
    },
  )
}

export async function archiveMaterialCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
): Promise<MaterialCategoryResponse> {
  return requestJson<MaterialCategoryResponse>(
    `/api/v1/materials/categories/${encodeURIComponent(categoryId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive material category',
    },
  )
}

export async function restoreMaterialCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
): Promise<MaterialCategoryResponse> {
  return requestJson<MaterialCategoryResponse>(
    `/api/v1/materials/categories/${encodeURIComponent(categoryId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore material category',
    },
  )
}

export async function fetchMaterialUnits(
  accessToken: string,
  companyId: string,
  status: MaterialStatusFilter = 'active',
  signal?: AbortSignal,
): Promise<MaterialUnitResponse[]> {
  return requestJson<MaterialUnitResponse[]>(
    `/api/v1/materials/units?status=${encodeURIComponent(status)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load material units',
      signal,
    },
  )
}

export async function createMaterialUnit(
  accessToken: string,
  companyId: string,
  payload: MaterialUnitPayload,
): Promise<MaterialUnitResponse> {
  return requestJson<MaterialUnitResponse>('/api/v1/materials/units', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create material unit',
  })
}

export async function updateMaterialUnit(
  accessToken: string,
  companyId: string,
  unitId: string,
  payload: Partial<MaterialUnitPayload>,
): Promise<MaterialUnitResponse> {
  return requestJson<MaterialUnitResponse>(
    `/api/v1/materials/units/${encodeURIComponent(unitId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update material unit',
    },
  )
}

export async function archiveMaterialUnit(
  accessToken: string,
  companyId: string,
  unitId: string,
): Promise<MaterialUnitResponse> {
  return requestJson<MaterialUnitResponse>(
    `/api/v1/materials/units/${encodeURIComponent(unitId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive material unit',
    },
  )
}

export async function restoreMaterialUnit(
  accessToken: string,
  companyId: string,
  unitId: string,
): Promise<MaterialUnitResponse> {
  return requestJson<MaterialUnitResponse>(
    `/api/v1/materials/units/${encodeURIComponent(unitId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore material unit',
    },
  )
}

export async function bootstrapMaterialDefaults(
  accessToken: string,
  companyId: string,
): Promise<BootstrapDefaultsResponse> {
  return requestJson<BootstrapDefaultsResponse>(
    '/api/v1/materials/bootstrap-defaults',
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to initialize starter categories and units',
    },
  )
}

export async function fetchMaterials(
  accessToken: string,
  companyId: string,
  params: MaterialListParams = {},
  signal?: AbortSignal,
): Promise<MaterialListResponse> {
  const query = new URLSearchParams()
  if (params.page) query.set('page', String(params.page))
  if (params.pageSize) query.set('page_size', String(params.pageSize))
  if (params.search && params.search.trim()) {
    query.set('search', params.search.trim())
  }
  if (params.categoryId) query.set('category_id', params.categoryId)
  if (params.brand) query.set('brand', params.brand)
  if (params.status) query.set('status', params.status)
  if (params.sortBy) query.set('sort_by', params.sortBy)
  if (params.sortDir) query.set('sort_dir', params.sortDir)

  const qs = query.toString()
  return requestJson<MaterialListResponse>(
    `/api/v1/materials${qs ? `?${qs}` : ''}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load materials',
      signal,
    },
  )
}

export async function createMaterial(
  accessToken: string,
  companyId: string,
  payload: MaterialPayload,
): Promise<MaterialResponse> {
  return requestJson<MaterialResponse>('/api/v1/materials', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create material',
  })
}

export async function updateMaterial(
  accessToken: string,
  companyId: string,
  materialId: string,
  payload: Partial<MaterialPayload>,
): Promise<MaterialResponse> {
  return requestJson<MaterialResponse>(
    `/api/v1/materials/${encodeURIComponent(materialId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update material',
    },
  )
}

export async function archiveMaterial(
  accessToken: string,
  companyId: string,
  materialId: string,
): Promise<MaterialResponse> {
  return requestJson<MaterialResponse>(
    `/api/v1/materials/${encodeURIComponent(materialId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive material',
    },
  )
}

export async function restoreMaterial(
  accessToken: string,
  companyId: string,
  materialId: string,
): Promise<MaterialResponse> {
  return requestJson<MaterialResponse>(
    `/api/v1/materials/${encodeURIComponent(materialId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore material',
    },
  )
}

export async function downloadMaterialTemplate(
  accessToken: string,
  companyId: string,
): Promise<void> {
  return downloadAuthenticatedBlob(
    '/api/v1/materials/import/template',
    accessToken,
    companyId,
    'wirequote-materials-template.xlsx',
    'Failed to download import template',
  )
}

export async function previewMaterialsImport(
  accessToken: string,
  companyId: string,
  file: File,
): Promise<MaterialImportPreviewResponse> {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(
    `${getApiBaseUrl()}/api/v1/materials/import/preview`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${accessToken}`,
        'X-Company-ID': companyId,
      },
      body: formData,
    },
  )

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      'Failed to preview Excel import',
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as MaterialImportPreviewResponse
}

export async function confirmMaterialsImport(
  accessToken: string,
  companyId: string,
  payload: MaterialImportConfirmPayload,
): Promise<MaterialImportConfirmResponse> {
  return requestJson<MaterialImportConfirmResponse>(
    '/api/v1/materials/import/confirm',
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to confirm Excel import',
    },
  )
}

export async function exportMaterialsExcel(
  accessToken: string,
  companyId: string,
  status: MaterialStatusFilter = 'active',
): Promise<void> {
  return downloadAuthenticatedBlob(
    `/api/v1/materials/export?status=${encodeURIComponent(status)}`,
    accessToken,
    companyId,
    'wirequote-materials-export.xlsx',
    'Failed to export materials catalogue',
  )
}

export async function bootstrapServiceDefaults(
  accessToken: string,
  companyId: string,
): Promise<BootstrapDefaultsResponse> {
  return requestJson<BootstrapDefaultsResponse>(
    '/api/v1/services/bootstrap-defaults',
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to initialize starter service categories and units',
    },
  )
}

export async function fetchServiceCategories(
  accessToken: string,
  companyId: string,
  status: ServiceStatusFilter = 'active',
  signal?: AbortSignal,
): Promise<ServiceCategoryResponse[]> {
  return requestJson<ServiceCategoryResponse[]>(
    `/api/v1/services/categories?status=${encodeURIComponent(status)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      signal,
      fallbackError: 'Failed to load service categories',
    },
  )
}

export async function createServiceCategory(
  accessToken: string,
  companyId: string,
  payload: ServiceCategoryPayload,
): Promise<ServiceCategoryResponse> {
  return requestJson<ServiceCategoryResponse>('/api/v1/services/categories', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create service category',
  })
}

export async function updateServiceCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
  payload: Partial<ServiceCategoryPayload>,
): Promise<ServiceCategoryResponse> {
  return requestJson<ServiceCategoryResponse>(
    `/api/v1/services/categories/${encodeURIComponent(categoryId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update service category',
    },
  )
}

export async function archiveServiceCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
): Promise<ServiceCategoryResponse> {
  return requestJson<ServiceCategoryResponse>(
    `/api/v1/services/categories/${encodeURIComponent(categoryId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive service category',
    },
  )
}

export async function restoreServiceCategory(
  accessToken: string,
  companyId: string,
  categoryId: string,
): Promise<ServiceCategoryResponse> {
  return requestJson<ServiceCategoryResponse>(
    `/api/v1/services/categories/${encodeURIComponent(categoryId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore service category',
    },
  )
}

export async function fetchServiceUnits(
  accessToken: string,
  companyId: string,
  status: ServiceStatusFilter = 'active',
  signal?: AbortSignal,
): Promise<MaterialUnitResponse[]> {
  return requestJson<MaterialUnitResponse[]>(
    `/api/v1/services/units?status=${encodeURIComponent(status)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      signal,
      fallbackError: 'Failed to load measurement units',
    },
  )
}

export async function fetchServices(
  accessToken: string,
  companyId: string,
  params: ServiceListParams = {},
  signal?: AbortSignal,
): Promise<ServiceListResponse> {
  const searchParams = new URLSearchParams()
  if (params.page) {
    searchParams.set('page', String(params.page))
  }
  if (params.pageSize) {
    searchParams.set('page_size', String(params.pageSize))
  }
  if (params.search && params.search.trim()) {
    searchParams.set('search', params.search.trim())
  }
  if (params.categoryId) {
    searchParams.set('category_id', params.categoryId)
  }
  if (params.status) {
    searchParams.set('status', params.status)
  }
  if (params.sortBy) {
    searchParams.set('sort_by', params.sortBy)
  }
  if (params.sortDir) {
    searchParams.set('sort_dir', params.sortDir)
  }

  const query = searchParams.toString()
  const path = query ? `/api/v1/services?${query}` : '/api/v1/services'

  return requestJson<ServiceListResponse>(path, {
    method: 'GET',
    accessToken,
    companyId,
    signal,
    fallbackError: 'Failed to load services catalogue',
  })
}

export async function createService(
  accessToken: string,
  companyId: string,
  payload: ServicePayload,
): Promise<ServiceResponse> {
  return requestJson<ServiceResponse>('/api/v1/services', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create service',
  })
}

export async function updateService(
  accessToken: string,
  companyId: string,
  serviceId: string,
  payload: Partial<ServicePayload>,
): Promise<ServiceResponse> {
  return requestJson<ServiceResponse>(
    `/api/v1/services/${encodeURIComponent(serviceId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update service',
    },
  )
}

export async function archiveService(
  accessToken: string,
  companyId: string,
  serviceId: string,
): Promise<ServiceResponse> {
  return requestJson<ServiceResponse>(
    `/api/v1/services/${encodeURIComponent(serviceId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive service',
    },
  )
}

export async function restoreService(
  accessToken: string,
  companyId: string,
  serviceId: string,
): Promise<ServiceResponse> {
  return requestJson<ServiceResponse>(
    `/api/v1/services/${encodeURIComponent(serviceId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore service',
    },
  )
}

export async function downloadServiceTemplate(
  accessToken: string,
  companyId: string,
): Promise<void> {
  return downloadAuthenticatedBlob(
    '/api/v1/services/import/template',
    accessToken,
    companyId,
    'wirequote-services-template.xlsx',
    'Failed to download service import template',
  )
}

export async function previewServicesImport(
  accessToken: string,
  companyId: string,
  file: File,
): Promise<ServiceImportPreviewResponse> {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(
    `${getApiBaseUrl()}/api/v1/services/import/preview`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${accessToken}`,
        'X-Company-ID': companyId,
      },
      body: formData,
    },
  )

  if (!response.ok) {
    const message = await extractErrorMessage(
      response,
      'Failed to preview service Excel import',
    )
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as ServiceImportPreviewResponse
}

export async function confirmServicesImport(
  accessToken: string,
  companyId: string,
  payload: ServiceImportConfirmPayload,
): Promise<ServiceImportConfirmResponse> {
  return requestJson<ServiceImportConfirmResponse>(
    '/api/v1/services/import/confirm',
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to confirm service Excel import',
    },
  )
}

export async function exportServicesExcel(
  accessToken: string,
  companyId: string,
  status: ServiceStatusFilter = 'active',
): Promise<void> {
  return downloadAuthenticatedBlob(
    `/api/v1/services/export?status=${encodeURIComponent(status)}`,
    accessToken,
    companyId,
    'wirequote-services-export.xlsx',
    'Failed to export services catalogue',
  )
}

export async function fetchQuotationNumbering(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<QuotationNumberConfigResponse> {
  return requestJson<QuotationNumberConfigResponse>('/api/v1/quotations/numbering', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load quotation numbering settings',
    signal,
  })
}

export async function updateQuotationNumbering(
  accessToken: string,
  companyId: string,
  payload: QuotationNumberConfigUpdatePayload,
): Promise<QuotationNumberConfigResponse> {
  return requestJson<QuotationNumberConfigResponse>('/api/v1/quotations/numbering', {
    method: 'PATCH',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to update quotation numbering settings',
  })
}

export async function calculateQuotationPreview(
  accessToken: string,
  companyId: string,
  payload: QuotationPreviewPayload,
  signal?: AbortSignal,
): Promise<QuotationPreviewResponse> {
  return requestJson<QuotationPreviewResponse>('/api/v1/quotations/calculate', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to calculate quotation totals',
    signal,
  })
}

export async function fetchQuotations(
  accessToken: string,
  companyId: string,
  params: QuotationListParams = {},
  signal?: AbortSignal,
): Promise<QuotationListResponse> {
  const query = new URLSearchParams()
  if (params.page) query.set('page', String(params.page))
  if (params.page_size) query.set('page_size', String(params.page_size))
  if (params.search?.trim()) query.set('search', params.search.trim())
  if (params.status) query.set('status', params.status)
  if (params.quote_status) query.set('quote_status', params.quote_status)
  if (params.customer_id) query.set('customer_id', params.customer_id)
  if (params.date_from) query.set('date_from', params.date_from)
  if (params.date_to) query.set('date_to', params.date_to)
  if (params.revision_scope) query.set('revision_scope', params.revision_scope)
  if (params.sort_by) query.set('sort_by', params.sort_by)
  if (params.sort_dir) query.set('sort_dir', params.sort_dir)

  const qs = query.toString()
  return requestJson<QuotationListResponse>(
    `/api/v1/quotations${qs ? `?${qs}` : ''}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotations',
      signal,
    },
  )
}

export async function fetchQuotationDetail(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation details',
      signal,
    },
  )
}

export async function createQuotationDraft(
  accessToken: string,
  companyId: string,
  payload: QuotationDraftSavePayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>('/api/v1/quotations', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create draft quotation',
  })
}

export async function updateQuotationDraft(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: QuotationDraftSavePayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}`,
    {
      method: 'PUT',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to save draft quotation',
    },
  )
}

export async function archiveQuotation(
  accessToken: string,
  companyId: string,
  quotationId: string,
): Promise<QuotationSummaryResponse> {
  return requestJson<QuotationSummaryResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive quotation',
    },
  )
}

export async function restoreQuotation(
  accessToken: string,
  companyId: string,
  quotationId: string,
): Promise<QuotationSummaryResponse> {
  return requestJson<QuotationSummaryResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore quotation',
    },
  )
}

export async function fetchQuotationTemplates(
  accessToken: string,
  companyId: string,
  includeArchived = false,
  signal?: AbortSignal,
): Promise<QuotationTemplateListResponse> {
  return requestJson<QuotationTemplateListResponse>(
    `/api/v1/quotation-templates?include_archived=${includeArchived ? 'true' : 'false'}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation document templates',
      signal,
    },
  )
}

export async function createQuotationTemplate(
  accessToken: string,
  companyId: string,
  payload: QuotationDocumentTemplateCreatePayload,
): Promise<QuotationDocumentTemplateResponse> {
  return requestJson<QuotationDocumentTemplateResponse>('/api/v1/quotation-templates', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to create document template',
  })
}

export async function updateQuotationTemplate(
  accessToken: string,
  companyId: string,
  templateId: string,
  payload: QuotationDocumentTemplateUpdatePayload,
): Promise<QuotationDocumentTemplateResponse> {
  return requestJson<QuotationDocumentTemplateResponse>(
    `/api/v1/quotation-templates/${encodeURIComponent(templateId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update document template',
    },
  )
}

export async function setDefaultQuotationTemplate(
  accessToken: string,
  companyId: string,
  templateId: string,
): Promise<QuotationDocumentTemplateResponse> {
  return requestJson<QuotationDocumentTemplateResponse>(
    `/api/v1/quotation-templates/${encodeURIComponent(templateId)}/set-default`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to set default document template',
    },
  )
}

export async function assignQuotationTemplate(
  accessToken: string,
  companyId: string,
  quotationId: string,
  templateId: string,
  expectedVersion: number,
): Promise<QuotationSummaryResponse> {
  return requestJson<QuotationSummaryResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/template`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: {
        template_id: templateId,
        expected_version: expectedVersion,
      },
      fallbackError: 'Failed to assign template to quotation',
    },
  )
}

export async function fetchQuotationDocumentPreview(
  accessToken: string,
  companyId: string,
  quotationId: string,
  templateId?: string | null,
  signal?: AbortSignal,
): Promise<QuotationDocumentPreviewResponse> {
  const qs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : ''
  return requestJson<QuotationDocumentPreviewResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/preview${qs}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation document preview',
      signal,
    },
  )
}

export async function downloadQuotationPdf(
  accessToken: string,
  companyId: string,
  quotationId: string,
  quotationNumber: string,
  templateId?: string | null,
): Promise<void> {
  const qs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : ''
  const safeBase = quotationNumber.replace(/[^A-Za-z0-9._-]+/g, '-') || 'quotation'
  return downloadAuthenticatedBlob(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/pdf${qs}`,
    accessToken,
    companyId,
    `${safeBase}.pdf`,
    'Failed to download quotation PDF',
  )
}

export async function downloadQuotationDocx(
  accessToken: string,
  companyId: string,
  quotationId: string,
  quotationNumber: string,
  templateId?: string | null,
): Promise<void> {
  const qs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : ''
  const safeBase = quotationNumber.replace(/[^A-Za-z0-9._-]+/g, '-') || 'quotation'
  return downloadAuthenticatedBlob(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/docx${qs}`,
    accessToken,
    companyId,
    `${safeBase}.docx`,
    'Failed to download quotation Word document',
  )
}

export async function fetchQuotationDashboardMetrics(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<QuotationDashboardMetricsResponse> {
  return requestJson<QuotationDashboardMetricsResponse>('/api/v1/quotations/dashboard-metrics', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load dashboard metrics',
    signal,
  })
}

export async function finalizeQuotation(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: QuotationFinalizePayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/finalize`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to finalize quotation',
    },
  )
}

export async function transitionQuotationStatus(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: QuotationTransitionPayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/transition`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update quotation status',
    },
  )
}

export async function fetchQuotationRevisions(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationRevisionsListResponse> {
  return requestJson<QuotationRevisionsListResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/revisions`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation revisions',
      signal,
    },
  )
}

export async function createQuotationRevision(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: QuotationRevisionCreatePayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/revisions`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to create quotation revision',
    },
  )
}

export async function duplicateQuotation(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: QuotationDuplicatePayload,
): Promise<QuotationDetailResponse> {
  return requestJson<QuotationDetailResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/duplicate`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to duplicate quotation',
    },
  )
}

export async function fetchQuotationPayments(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationPaymentsListResponse> {
  return requestJson<QuotationPaymentsListResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/payments`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation payments',
      signal,
    },
  )
}

export async function recordQuotationPayment(
  accessToken: string,
  companyId: string,
  quotationId: string,
  payload: RecordPaymentPayload,
): Promise<QuotationPaymentMutationResponse> {
  return requestJson<QuotationPaymentMutationResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/payments`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to record payment',
    },
  )
}

export async function reverseQuotationPayment(
  accessToken: string,
  companyId: string,
  quotationId: string,
  paymentId: string,
  payload: ReversePaymentPayload,
): Promise<QuotationPaymentMutationResponse> {
  return requestJson<QuotationPaymentMutationResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/payments/${encodeURIComponent(paymentId)}/reverse`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to reverse payment',
    },
  )
}

export async function fetchQuotationActivity(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationActivityListResponse> {
  return requestJson<QuotationActivityListResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/activity`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load quotation activity history',
      signal,
    },
  )
}

export async function fetchQuotationSnapshot(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationSnapshotSummaryResponse> {
  return requestJson<QuotationSnapshotSummaryResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/snapshot`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load finalized snapshot metadata',
      signal,
    },
  )
}

export async function fetchQuotationBalanceStatementPreview(
  accessToken: string,
  companyId: string,
  quotationId: string,
  signal?: AbortSignal,
): Promise<QuotationDocumentPreviewResponse> {
  return requestJson<QuotationDocumentPreviewResponse>(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/balance-summary/preview`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load balance statement preview',
      signal,
    },
  )
}

export async function downloadQuotationBalanceStatementPdf(
  accessToken: string,
  companyId: string,
  quotationId: string,
  quotationNumber: string,
): Promise<void> {
  const safeBase = quotationNumber.replace(/[^A-Za-z0-9._-]+/g, '-') || 'quotation'
  return downloadAuthenticatedBlob(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/balance-summary/pdf`,
    accessToken,
    companyId,
    `${safeBase}-balance-statement.pdf`,
    'Failed to download balance statement PDF',
  )
}

export async function downloadQuotationBalanceStatementDocx(
  accessToken: string,
  companyId: string,
  quotationId: string,
  quotationNumber: string,
): Promise<void> {
  const safeBase = quotationNumber.replace(/[^A-Za-z0-9._-]+/g, '-') || 'quotation'
  return downloadAuthenticatedBlob(
    `/api/v1/quotations/${encodeURIComponent(quotationId)}/documents/balance-summary/docx`,
    accessToken,
    companyId,
    `${safeBase}-balance-statement.docx`,
    'Failed to download balance statement Word document',
  )
}

export async function fetchAiStatus(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<AIStatusResponse> {
  return requestJson<AIStatusResponse>('/api/v1/ai/status', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load AI infrastructure status',
    signal,
  })
}

export async function fetchAiUsage(
  accessToken: string,
  companyId: string,
  limit = 10,
  signal?: AbortSignal,
): Promise<AIUsageResponse> {
  return requestJson<AIUsageResponse>(`/api/v1/ai/usage?limit=${limit}`, {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load AI usage metrics',
    signal,
  })
}

export async function updateAiSettings(
  accessToken: string,
  companyId: string,
  payload: CompanyAISettingsUpdatePayload,
  signal?: AbortSignal,
): Promise<CompanyAISettingsResponse> {
  return requestJson<CompanyAISettingsResponse>('/api/v1/ai/settings', {
    method: 'PATCH',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to update AI settings',
    signal,
  })
}

export async function runAiSmokeTest(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<AISmokeTestResponse> {
  return requestJson<AISmokeTestResponse>('/api/v1/ai/smoke-test', {
    method: 'POST',
    accessToken,
    companyId,
    fallbackError: 'AI connectivity check failed',
    signal,
  })
}

export async function fetchHistoricalDocuments(
  accessToken: string,
  companyId: string,
  params: {
    search?: string
    processing_status?: string
    review_status?: string
    status?: 'active' | 'archived' | 'all'
    page?: number
    page_size?: number
  } = {},
  signal?: AbortSignal,
): Promise<HistoricalDocumentListResponse> {
  const qs = new URLSearchParams()
  if (params.search?.trim()) qs.set('search', params.search.trim())
  if (params.processing_status) qs.set('processing_status', params.processing_status)
  if (params.review_status) qs.set('review_status', params.review_status)
  if (params.status) qs.set('status', params.status)
  qs.set('page', String(params.page ?? 1))
  qs.set('page_size', String(params.page_size ?? 20))
  return requestJson<HistoricalDocumentListResponse>(
    `/api/v1/historical-documents?${qs.toString()}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load historical documents',
      signal,
    },
  )
}

export function uploadHistoricalDocumentsBulk(
  accessToken: string,
  companyId: string,
  files: File[],
  externalAiAuthorized: boolean,
  onProgress?: (percent: number) => void,
): Promise<HistoricalBulkUploadResponse> {
  return new Promise((resolve, reject) => {
    const formData = new FormData()
    for (const file of files) {
      formData.append('files', file)
    }
    formData.append('external_ai_authorized', externalAiAuthorized ? 'true' : 'false')

    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${getApiBaseUrl()}/api/v1/historical-documents/bulk`)
    xhr.setRequestHeader('Authorization', `Bearer ${accessToken}`)
    xhr.setRequestHeader('X-Company-ID', companyId)
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0 && onProgress) {
        onProgress(Math.min(100, Math.round((ev.loaded / ev.total) * 100)))
      }
    }
    xhr.onload = () => {
      try {
        const data = xhr.responseText ? JSON.parse(xhr.responseText) : {}
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(data as HistoricalBulkUploadResponse)
        } else {
          reject(new Error(typeof data.detail === 'string' ? data.detail : 'Bulk upload failed.'))
        }
      } catch {
        reject(new Error('Invalid server response during bulk upload.'))
      }
    }
    xhr.onerror = () => reject(new Error('Network error during historical upload.'))
    xhr.send(formData)
  })
}

export async function fetchHistoricalDocumentDetail(
  accessToken: string,
  companyId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<HistoricalDocumentDetailResponse> {
  return requestJson<HistoricalDocumentDetailResponse>(
    `/api/v1/historical-documents/${documentId}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load historical document details',
      signal,
    },
  )
}

export async function downloadHistoricalDocumentBlob(
  accessToken: string,
  companyId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  const res = await fetch(
    `${getApiBaseUrl()}/api/v1/historical-documents/${documentId}/file`,
    {
      method: 'GET',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'X-Company-ID': companyId,
      },
      signal,
    },
  )
  if (!res.ok) {
    let detail = 'Unable to load original historical document.'
    try {
      const errBody = await res.json()
      if (typeof errBody.detail === 'string') detail = errBody.detail
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail)
  }
  return res.blob()
}

export async function retryHistoricalDocument(
  accessToken: string,
  companyId: string,
  documentId: string,
  stage: 'full_pipeline' | 'extraction_only' | 'indexing_only' = 'full_pipeline',
  externalAiAuthorized?: boolean,
): Promise<unknown> {
  return requestJson(`/api/v1/historical-documents/${documentId}/retry`, {
    method: 'POST',
    accessToken,
    companyId,
    body: {
      stage,
      ...(typeof externalAiAuthorized === 'boolean'
        ? { external_ai_authorized: externalAiAuthorized }
        : {}),
    },
    fallbackError: 'Failed to retry historical document processing',
  })
}

export async function cancelHistoricalDocument(
  accessToken: string,
  companyId: string,
  documentId: string,
): Promise<unknown> {
  return requestJson(`/api/v1/historical-documents/${documentId}/cancel`, {
    method: 'POST',
    accessToken,
    companyId,
    fallbackError: 'Failed to cancel historical processing job',
  })
}

export async function saveHistoricalExtractionReview(
  accessToken: string,
  companyId: string,
  documentId: string,
  payload: HistoricalSaveReviewPayload,
): Promise<HistoricalDocumentSummary> {
  return requestJson<HistoricalDocumentSummary>(
    `/api/v1/historical-documents/${documentId}/review`,
    {
      method: 'PUT',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to save extraction corrections',
    },
  )
}

export async function decideHistoricalExtractionReview(
  accessToken: string,
  companyId: string,
  documentId: string,
  payload: {
    decision: 'approved' | 'rejected'
    expected_version: number
    review_notes?: string | null
  },
): Promise<HistoricalDocumentSummary> {
  return requestJson<HistoricalDocumentSummary>(
    `/api/v1/historical-documents/${documentId}/decision`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update document review decision',
    },
  )
}

export async function archiveHistoricalDocument(
  accessToken: string,
  companyId: string,
  documentId: string,
): Promise<HistoricalDocumentSummary> {
  return requestJson<HistoricalDocumentSummary>(
    `/api/v1/historical-documents/${documentId}/archive`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to archive historical document',
    },
  )
}

export async function restoreHistoricalDocument(
  accessToken: string,
  companyId: string,
  documentId: string,
): Promise<HistoricalDocumentSummary> {
  return requestJson<HistoricalDocumentSummary>(
    `/api/v1/historical-documents/${documentId}/restore`,
    {
      method: 'POST',
      accessToken,
      companyId,
      fallbackError: 'Failed to restore historical document',
    },
  )
}

export async function deleteHistoricalDocumentPermanently(
  accessToken: string,
  companyId: string,
  documentId: string,
): Promise<{ deleted_id: string; storage_cleaned: boolean }> {
  return requestJson<{ deleted_id: string; storage_cleaned: boolean }>(
    `/api/v1/historical-documents/${documentId}?confirm=true`,
    {
      method: 'DELETE',
      accessToken,
      companyId,
      fallbackError: 'Failed to permanently delete historical document',
    },
  )
}

export async function searchHistoricalKnowledgeBase(
  accessToken: string,
  companyId: string,
  payload: {
    query: string
    use_semantic?: boolean
    date_from?: string | null
    date_to?: string | null
    chunk_types?: string[] | null
    review_statuses?: string[] | null
    limit?: number
  },
  signal?: AbortSignal,
): Promise<HistoricalSearchResponse> {
  return requestJson<HistoricalSearchResponse>(
    '/api/v1/historical-documents/search',
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Historical knowledge base search failed',
      signal,
    },
  )
}

export async function fetchCatalogueMatchStatus(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<CatalogueMatchStatusResponse> {
  return requestJson<CatalogueMatchStatusResponse>('/api/v1/catalogue/match/status', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load catalogue matching readiness',
    signal,
  })
}

export async function matchCatalogueRequirements(
  accessToken: string,
  companyId: string,
  payload: {
    items: CatalogueMatchQueryItem[]
    use_semantic?: boolean
    include_historical_context?: boolean
    max_candidates?: number
  },
  signal?: AbortSignal,
): Promise<CatalogueMatchBatchResponse> {
  return requestJson<CatalogueMatchBatchResponse>('/api/v1/catalogue/match', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Catalogue matching failed',
    signal,
  })
}

export async function reindexCatalogueEmbeddings(
  accessToken: string,
  companyId: string,
  payload: { batch_limit?: number; force_all?: boolean } = {},
  signal?: AbortSignal,
): Promise<CatalogueReindexResponse> {
  return requestJson<CatalogueReindexResponse>('/api/v1/catalogue/match/reindex', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Catalogue embedding reindex failed',
    signal,
  })
}

export async function generateQuotationFromNL(
  accessToken: string,
  companyId: string,
  payload: NLQuotationGeneratePayload,
  signal?: AbortSignal,
): Promise<NLQuotationProposalResponse> {
  return requestJson<NLQuotationProposalResponse>('/api/v1/quotations/nl-generate', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Natural language quotation generation failed',
    signal,
  })
}

export async function suggestRates(
  accessToken: string,
  companyId: string,
  payload: RateSuggestionBatchPayload,
  signal?: AbortSignal,
): Promise<RateSuggestionBatchResponse> {
  return requestJson<RateSuggestionBatchResponse>('/api/v1/rates/suggest', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to generate rate suggestions',
    signal,
  })
}

export async function recordRateFeedback(
  accessToken: string,
  companyId: string,
  payload: RateFeedbackPayload,
): Promise<{ id: string; status: string }> {
  return requestJson<{ id: string; status: string }>('/api/v1/rates/feedback', {
    method: 'POST',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to record rate feedback',
  })
}

export async function fetchRateSettings(
  accessToken: string,
  companyId: string,
  signal?: AbortSignal,
): Promise<RateSettingsResponse> {
  return requestJson<RateSettingsResponse>('/api/v1/rates/settings', {
    method: 'GET',
    accessToken,
    companyId,
    fallbackError: 'Failed to load company rate settings',
    signal,
  })
}

export async function updateRateSettings(
  accessToken: string,
  companyId: string,
  payload: { target_gross_margin_pct: string | null; stale_evidence_days: number },
): Promise<RateSettingsResponse> {
  return requestJson<RateSettingsResponse>('/api/v1/rates/settings', {
    method: 'PATCH',
    accessToken,
    companyId,
    body: payload,
    fallbackError: 'Failed to update company rate settings',
  })
}

export async function fetchAssistantSuggestedPrompts(
  accessToken: string,
  companyId: string,
  hasQuotation: boolean,
  signal?: AbortSignal,
): Promise<AssistantSuggestedPromptsResponse> {
  return requestJson<AssistantSuggestedPromptsResponse>(
    `/api/v1/assistant/suggested-prompts?has_quotation=${hasQuotation ? 'true' : 'false'}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load suggested prompts',
      signal,
    },
  )
}

export async function fetchAssistantConversations(
  accessToken: string,
  companyId: string,
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<AssistantConversationListResponse> {
  return requestJson<AssistantConversationListResponse>(
    `/api/v1/assistant/conversations?page=${page}&page_size=${pageSize}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load conversations',
      signal,
    },
  )
}

export async function createAssistantConversation(
  accessToken: string,
  companyId: string,
  payload: {
    title?: string
    preferred_language?: PreferredLanguage
    active_quotation_id?: string | null
  },
): Promise<AssistantConversationResponse> {
  return requestJson<AssistantConversationResponse>(
    '/api/v1/assistant/conversations',
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to create conversation',
    },
  )
}

export async function fetchAssistantConversationDetail(
  accessToken: string,
  companyId: string,
  conversationId: string,
  signal?: AbortSignal,
): Promise<AssistantConversationDetailResponse> {
  return requestJson<AssistantConversationDetailResponse>(
    `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
    {
      method: 'GET',
      accessToken,
      companyId,
      fallbackError: 'Failed to load conversation',
      signal,
    },
  )
}

export async function updateAssistantConversation(
  accessToken: string,
  companyId: string,
  conversationId: string,
  payload: {
    title?: string
    preferred_language?: PreferredLanguage
    active_quotation_id?: string | null
    clear_active_quotation?: boolean
    is_archived?: boolean
  },
): Promise<AssistantConversationResponse> {
  return requestJson<AssistantConversationResponse>(
    `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
    {
      method: 'PATCH',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to update conversation',
    },
  )
}

export async function deleteAssistantConversation(
  accessToken: string,
  companyId: string,
  conversationId: string,
): Promise<void> {
  const response = await fetch(
    `${getApiBaseUrl()}/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}`,
    {
      method: 'DELETE',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'X-Company-ID': companyId,
      },
    },
  )
  if (response.status === 204 || response.ok) {
    return
  }
  const detail = await response.text().catch(() => '')
  throw new ApiError(response.status, detail || 'Failed to delete conversation')
}

export async function sendAssistantMessage(
  accessToken: string,
  companyId: string,
  conversationId: string,
  payload: {
    message: string
    preferred_language?: PreferredLanguage | null
    active_quotation_id?: string | null
    client_message_id?: string
    use_ai_fallback?: boolean
  },
  signal?: AbortSignal,
): Promise<AssistantTurnResponse> {
  return requestJson<AssistantTurnResponse>(
    `/api/v1/assistant/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to send assistant message',
      signal,
    },
  )
}

export async function resolveAssistantProposal(
  accessToken: string,
  companyId: string,
  proposalId: string,
  payload: {
    action: 'accept' | 'reject' | 'undo' | 'redo'
    client_action_id: string
    expected_quotation_version?: number | null
  },
): Promise<AssistantProposalResolveResponse> {
  return requestJson<AssistantProposalResolveResponse>(
    `/api/v1/assistant/proposals/${encodeURIComponent(proposalId)}/resolve`,
    {
      method: 'POST',
      accessToken,
      companyId,
      body: payload,
      fallbackError: 'Failed to resolve proposal',
    },
  )
}
