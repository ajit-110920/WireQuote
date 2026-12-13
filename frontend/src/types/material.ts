export type MaterialStatusFilter = 'active' | 'archived' | 'all'
export type MaterialSortField =
  | 'name'
  | 'selling_price'
  | 'brand'
  | 'created_at'
  | 'updated_at'
export type SortDirection = 'asc' | 'desc'
export type ImportRowStatus =
  | 'valid'
  | 'error'
  | 'duplicate_in_file'
  | 'duplicate_existing'

export interface MaterialCategoryResponse {
  id: string
  company_id: string
  name: string
  description: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MaterialCategoryPayload {
  name: string
  description?: string | null
}

export interface MaterialUnitResponse {
  id: string
  company_id: string
  name: string
  symbol: string
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MaterialUnitPayload {
  name: string
  symbol: string
}

export interface BootstrapDefaultsResponse {
  categories_added: number
  units_added: number
}

export interface MaterialResponse {
  id: string
  company_id: string
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  unit_symbol: string | null
  name: string
  material_code: string | null
  brand: string | null
  model_number: string | null
  specifications: string | null
  description: string | null
  purchase_price?: string | null
  selling_price: string
  gst_rate: string
  hsn_code: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface MaterialListParams {
  page?: number
  pageSize?: number
  search?: string
  categoryId?: string
  brand?: string
  status?: MaterialStatusFilter
  sortBy?: MaterialSortField
  sortDir?: SortDirection
}

export interface MaterialListResponse {
  items: MaterialResponse[]
  total: number
  page: number
  page_size: number
  total_pages: number
  available_brands: string[]
}

export interface MaterialPayload {
  category_id?: string | null
  unit_id?: string | null
  name: string
  material_code?: string | null
  brand?: string | null
  model_number?: string | null
  specifications?: string | null
  description?: string | null
  purchase_price?: string | null
  selling_price: string
  gst_rate: string
  hsn_code?: string | null
}

export interface MaterialImportPreviewRow {
  row_number: number
  status: ImportRowStatus
  errors: string[]
  duplicate_reason: string | null
  existing_material_id: string | null
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  name: string
  material_code: string | null
  brand: string | null
  model_number: string | null
  specifications: string | null
  description: string | null
  purchase_price: string | null
  selling_price: string | null
  gst_rate: string | null
  hsn_code: string | null
}

export interface MaterialImportPreviewResponse {
  file_name: string
  total_rows: number
  valid_count: number
  error_count: number
  duplicate_count: number
  rows: MaterialImportPreviewRow[]
  warnings: string[]
}

export interface MaterialImportConfirmRow {
  row_number: number
  category_id: string | null
  category_name: string | null
  unit_id: string | null
  unit_name: string | null
  name: string
  material_code: string | null
  brand: string | null
  model_number: string | null
  specifications: string | null
  description: string | null
  purchase_price: string | null
  selling_price: string
  gst_rate: string
  hsn_code: string | null
}

export interface MaterialImportConfirmPayload {
  rows: MaterialImportConfirmRow[]
  skip_duplicates: boolean
}

export interface MaterialImportConfirmResponse {
  inserted_count: number
  skipped_duplicate_count: number
}
