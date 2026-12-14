import type {
  BootstrapDefaultsResponse,
  ImportRowStatus,
  MaterialUnitPayload,
  MaterialUnitResponse,
  SortDirection,
} from '@/types/material'

export type ServiceStatusFilter = 'active' | 'archived' | 'all'
export type ServiceSortField =
  | 'name'
  | 'selling_price'
  | 'created_at'
  | 'updated_at'

export type {
  BootstrapDefaultsResponse,
  ImportRowStatus,
  MaterialUnitPayload,
  MaterialUnitResponse,
  SortDirection,
}

export interface ServiceCategoryResponse {
  id: string
  company_id: string
  name: string
  description: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface ServiceCategoryPayload {
  name: string
  description?: string | null
}

export interface ServiceResponse {
  id: string
  company_id: string
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  unit_symbol: string | null
  name: string
  service_code: string | null
  description: string | null
  cost_price?: string | null
  selling_price: string
  gst_rate: string
  sac_code: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface ServiceListParams {
  page?: number
  pageSize?: number
  search?: string
  categoryId?: string
  status?: ServiceStatusFilter
  sortBy?: ServiceSortField
  sortDir?: SortDirection
}

export interface ServiceListResponse {
  items: ServiceResponse[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface ServicePayload {
  category_id?: string | null
  unit_id?: string | null
  name: string
  service_code?: string | null
  description?: string | null
  cost_price?: string | null
  selling_price: string
  gst_rate: string
  sac_code?: string | null
}

export interface ServiceImportPreviewRow {
  row_number: number
  status: ImportRowStatus
  errors: string[]
  duplicate_reason: string | null
  existing_service_id: string | null
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  name: string
  service_code: string | null
  description: string | null
  cost_price: string | null
  selling_price: string | null
  gst_rate: string | null
  sac_code: string | null
}

export interface ServiceImportPreviewResponse {
  file_name: string
  total_rows: number
  valid_count: number
  error_count: number
  duplicate_count: number
  rows: ServiceImportPreviewRow[]
  warnings: string[]
}

export interface ServiceImportConfirmRow {
  row_number: number
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  name: string
  service_code: string | null
  description: string | null
  cost_price: string | null
  selling_price: string
  gst_rate: string
  sac_code: string | null
}

export interface ServiceImportConfirmPayload {
  rows: ServiceImportConfirmRow[]
  skip_duplicates: boolean
}

export interface ServiceImportConfirmResponse {
  inserted_count: number
  skipped_duplicate_count: number
}
