export interface ProfileResponse {
  id: string
  email: string
  full_name: string | null
  created_at: string | null
  updated_at: string | null
}

export interface CompanySummary {
  id: string
  name: string
  slug: string | null
  email: string | null
  currency_code: string
  quote_prefix: string
  current_role: string | null
}

export interface CompanyMembership {
  id: string
  company_id: string
  role: string
  is_active: boolean
  company: CompanySummary | null
}

export interface AuthMeResponse {
  user_id: string
  email: string | null
  role: string
  profile: ProfileResponse | null
  memberships: CompanyMembership[]
}
