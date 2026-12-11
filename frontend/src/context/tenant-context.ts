import { createContext, useContext } from 'react'
import type {
  CompanyCreatePayload,
  CompanyMembership,
  CompanyResponse,
  CompanyUpdatePayload,
} from '@/types/auth'

export interface TenantContextValue {
  memberships: CompanyMembership[]
  activeCompanyId: string | null
  activeMembership: CompanyMembership | null
  activeRole: string | null
  canManageCompany: boolean
  activeCompany: CompanyResponse | null
  companyLoading: boolean
  companyError: string | null
  logoUrl: string | null
  selectCompany: (companyId: string) => void
  refreshCompany: () => Promise<void>
  createAndSelectCompany: (
    payload: CompanyCreatePayload,
  ) => Promise<CompanyResponse>
  updateCompany: (payload: CompanyUpdatePayload) => Promise<CompanyResponse>
  uploadLogo: (file: File) => Promise<CompanyResponse>
  removeLogo: () => Promise<CompanyResponse>
}

export const TenantContext = createContext<TenantContextValue | null>(null)

export function useTenant(): TenantContextValue {
  const context = useContext(TenantContext)
  if (!context) {
    throw new Error('useTenant must be used within a TenantProvider.')
  }
  return context
}
