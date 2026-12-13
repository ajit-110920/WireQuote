export type CustomerType = 'individual' | 'business'
export type CustomerStatusFilter = 'active' | 'archived' | 'all'
export type CustomerSortField = 'name' | 'created_at' | 'updated_at' | 'customer_type'
export type SortDirection = 'asc' | 'desc'

export interface CustomerResponse {
  id: string
  company_id: string
  customer_type: CustomerType
  name: string
  business_name: string | null
  contact_person: string | null
  email: string | null
  phone: string | null
  alternate_phone: string | null
  billing_address: string | null
  site_address: string | null
  city: string | null
  state: string | null
  postal_code: string | null
  country: string
  tax_id: string | null
  notes: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface CustomerListResponse {
  items: CustomerResponse[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface CustomerListParams {
  page?: number
  pageSize?: number
  search?: string
  status?: CustomerStatusFilter
  customerType?: CustomerType | ''
  sortBy?: CustomerSortField
  sortDir?: SortDirection
}

export interface CustomerCreatePayload {
  customer_type: CustomerType
  name: string
  business_name?: string | null
  contact_person?: string | null
  email?: string | null
  phone?: string | null
  alternate_phone?: string | null
  billing_address?: string | null
  site_address?: string | null
  city?: string | null
  state?: string | null
  postal_code?: string | null
  country: string
  tax_id?: string | null
  notes?: string | null
}

export type CustomerUpdatePayload = Partial<CustomerCreatePayload>
