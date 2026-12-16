export interface ProfileResponse {
  id: string
  email: string
  full_name: string | null
  created_at: string | null
  updated_at: string | null
}

export interface CompanyResponse {
  id: string
  name: string
  slug: string | null
  email: string | null
  phone: string | null
  address: string | null
  website: string | null
  tax_id: string | null
  currency_code: string
  default_tax_rate: number
  quote_prefix: string
  timezone: string
  terms_and_conditions: string | null
  logo_path: string | null
  created_by: string
  created_at: string
  updated_at: string
  current_role: string | null
}

export type CompanySummary = CompanyResponse

export interface CompanyMembership {
  id: string
  company_id: string
  role: string
  is_active: boolean
  company: CompanyResponse | null
}

export interface AuthMeResponse {
  user_id: string
  email: string | null
  role: string
  profile: ProfileResponse | null
  memberships: CompanyMembership[]
}

export interface CompanyCreatePayload {
  name: string
  email?: string | null
  phone?: string | null
  address?: string | null
  website?: string | null
  tax_id?: string | null
  currency_code: string
  default_tax_rate: number
  quote_prefix: string
  terms_and_conditions?: string | null
}

export interface CompanyUpdatePayload {
  name?: string
  email?: string | null
  phone?: string | null
  address?: string | null
  website?: string | null
  tax_id?: string | null
  currency_code?: string
  default_tax_rate?: number
  quote_prefix?: string
  timezone?: string
  terms_and_conditions?: string | null
  logo_path?: string | null
}
