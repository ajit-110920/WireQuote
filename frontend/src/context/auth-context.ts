import { createContext, useContext } from 'react'
import type { AuthChangeEvent, Session, User } from '@supabase/supabase-js'
import type { AuthMeResponse } from '@/types/auth'

export interface SignInResult {
  error: string | null
  needsEmailVerification: boolean
}

export interface SignUpInput {
  email: string
  password: string
  fullName?: string
}

export interface SignUpResult {
  error: string | null
  needsEmailVerification: boolean
}

export interface ActionResult {
  error: string | null
}

export interface AuthContextValue {
  isConfigured: boolean
  session: Session | null
  user: User | null
  authEvent: AuthChangeEvent | null
  loading: boolean
  backendAuth: AuthMeResponse | null
  backendLoading: boolean
  backendError: string | null
  signInWithPassword: (email: string, password: string) => Promise<SignInResult>
  signUp: (input: SignUpInput) => Promise<SignUpResult>
  resendVerificationEmail: (email: string) => Promise<ActionResult>
  requestPasswordReset: (email: string) => Promise<ActionResult>
  updatePassword: (newPassword: string) => Promise<ActionResult>
  signOut: () => Promise<void>
  refreshBackendAuth: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider.')
  }
  return context
}
