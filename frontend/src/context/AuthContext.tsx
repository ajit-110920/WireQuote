import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type {
  AuthChangeEvent,
  Session,
  SupabaseClient,
} from '@supabase/supabase-js'
import {
  AuthContext,
  type ActionResult,
  type AuthContextValue,
  type SignInResult,
  type SignUpInput,
  type SignUpResult,
} from '@/context/auth-context'
import { ApiError, fetchAuthMe } from '@/lib/api'
import { clearAllPendingDraftRequestIds } from '@/lib/idempotency'
import { buildAuthRedirectUrl } from '@/lib/redirects'
import { getSupabaseClient, isSupabaseConfigured } from '@/lib/supabase'
import type { AuthMeResponse } from '@/types/auth'

function mapAuthErrorMessage(rawMessage: string): string {
  const normalized = rawMessage.toLowerCase()
  if (normalized.includes('invalid login credentials')) {
    return 'Incorrect email or password. Please check your credentials and try again.'
  }
  if (normalized.includes('email not confirmed')) {
    return 'Your email address has not been verified yet. Check your inbox or resend the verification email.'
  }
  if (normalized.includes('user already registered')) {
    return 'An account with this email already exists. Try signing in or resetting your password.'
  }
  if (normalized.includes('rate limit') || normalized.includes('too many requests')) {
    return 'Too many requests. Please wait a moment before trying again.'
  }
  if (normalized.includes('failed to fetch') || normalized.includes('network')) {
    return 'Network error while contacting authentication service. Please try again.'
  }
  return rawMessage
}

function resolveDefaultClient(): SupabaseClient | null {
  if (!isSupabaseConfigured()) {
    return null
  }
  return getSupabaseClient()
}

export interface AuthProviderProps {
  children: ReactNode
  supabaseClient?: SupabaseClient | null
}

export function AuthProvider({ children, supabaseClient }: AuthProviderProps) {
  const client = useMemo(
    () => (supabaseClient !== undefined ? supabaseClient : resolveDefaultClient()),
    [supabaseClient],
  )
  const isConfigured = client !== null

  const [session, setSession] = useState<Session | null>(null)
  const [authEvent, setAuthEvent] = useState<AuthChangeEvent | null>(null)
  const [loading, setLoading] = useState<boolean>(isConfigured)
  const [backendAuth, setBackendAuth] = useState<AuthMeResponse | null>(null)
  const [backendError, setBackendError] = useState<string | null>(null)
  const [syncedToken, setSyncedToken] = useState<string | null>(null)
  const [manualSyncing, setManualSyncing] = useState<boolean>(false)
  const authEpochRef = useRef<number>(0)

  useEffect(() => {
    if (!client) {
      return
    }

    let active = true
    const initialEpoch = authEpochRef.current

    const {
      data: { subscription },
    } = client.auth.onAuthStateChange((event, nextSession) => {
      if (!active) {
        return
      }
      authEpochRef.current += 1
      setAuthEvent(event)
      setSession(nextSession)
      if (!nextSession) {
        setBackendAuth(null)
        setBackendError(null)
        setSyncedToken(null)
      }
      setLoading(false)
    })

    client.auth
      .getSession()
      .then(({ data, error }) => {
        if (!active || authEpochRef.current !== initialEpoch) {
          if (active) {
            setLoading(false)
          }
          return
        }
        if (!error) {
          setSession(data.session)
        }
        setLoading(false)
      })
      .catch(() => {
        if (!active || authEpochRef.current !== initialEpoch) {
          if (active) {
            setLoading(false)
          }
          return
        }
        setSession(null)
        setLoading(false)
      })

    return () => {
      active = false
      subscription.unsubscribe()
    }
  }, [client])

  const accessToken = session?.access_token ?? null

  useEffect(() => {
    if (!accessToken) {
      return
    }

    const controller = new AbortController()
    let active = true

    fetchAuthMe(accessToken, controller.signal)
      .then((data) => {
        if (!active) {
          return
        }
        setBackendAuth(data)
        setBackendError(null)
        setSyncedToken(accessToken)
      })
      .catch((error: unknown) => {
        if (!active) {
          return
        }
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        setBackendAuth(null)
        setSyncedToken(accessToken)
        if (error instanceof ApiError && error.status === 401) {
          setBackendError('Your session expired or is no longer valid. Please sign in again.')
          if (client) {
            void client.auth.signOut({ scope: 'local' })
          }
        } else {
          setBackendError(
            error instanceof Error
              ? error.message
              : 'Unable to verify your session with the WireQuote backend.',
          )
        }
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [accessToken, client])

  const backendLoading =
    manualSyncing || (Boolean(accessToken) && syncedToken !== accessToken)

  const refreshBackendAuth = useCallback(async () => {
    if (!accessToken) {
      return
    }
    setManualSyncing(true)
    setBackendError(null)
    try {
      const data = await fetchAuthMe(accessToken)
      setBackendAuth(data)
      setSyncedToken(accessToken)
    } catch (error: unknown) {
      setBackendAuth(null)
      setSyncedToken(accessToken)
      if (error instanceof ApiError && error.status === 401) {
        setBackendError('Your session expired or is no longer valid. Please sign in again.')
        if (client) {
          await client.auth.signOut({ scope: 'local' })
        }
      } else {
        setBackendError(
          error instanceof Error
            ? error.message
            : 'Unable to verify your session with the WireQuote backend.',
        )
      }
    } finally {
      setManualSyncing(false)
    }
  }, [accessToken, client])

  const signInWithPassword = useCallback(
    async (email: string, password: string): Promise<SignInResult> => {
      if (!client) {
        return {
          error: 'Authentication is not configured. Check Supabase environment settings.',
          needsEmailVerification: false,
        }
      }

      try {
        const { data, error } = await client.auth.signInWithPassword({
          email: email.trim(),
          password,
        })
        if (error) {
          const isUnconfirmed = error.message
            .toLowerCase()
            .includes('email not confirmed')
          return {
            error: mapAuthErrorMessage(error.message),
            needsEmailVerification: isUnconfirmed,
          }
        }
        authEpochRef.current += 1
        setSession(data.session)
        return { error: null, needsEmailVerification: false }
      } catch (error: unknown) {
        return {
          error:
            error instanceof Error
              ? mapAuthErrorMessage(error.message)
              : 'Unable to sign in right now.',
          needsEmailVerification: false,
        }
      }
    },
    [client],
  )

  const signUp = useCallback(
    async ({ email, password, fullName }: SignUpInput): Promise<SignUpResult> => {
      if (!client) {
        return {
          error: 'Authentication is not configured. Check Supabase environment settings.',
          needsEmailVerification: false,
        }
      }

      try {
        const trimmedName = fullName?.trim()
        const { data, error } = await client.auth.signUp({
          email: email.trim(),
          password,
          options: {
            emailRedirectTo: buildAuthRedirectUrl('/auth/callback'),
            data: trimmedName ? { full_name: trimmedName } : undefined,
          },
        })

        if (error) {
          return {
            error: mapAuthErrorMessage(error.message),
            needsEmailVerification: false,
          }
        }

        if (data.session) {
          authEpochRef.current += 1
          setSession(data.session)
        }

        return {
          error: null,
          needsEmailVerification: !data.session,
        }
      } catch (error: unknown) {
        return {
          error:
            error instanceof Error
              ? mapAuthErrorMessage(error.message)
              : 'Unable to create your account right now.',
          needsEmailVerification: false,
        }
      }
    },
    [client],
  )

  const resendVerificationEmail = useCallback(
    async (email: string): Promise<ActionResult> => {
      if (!client) {
        return {
          error: 'Authentication is not configured. Check Supabase environment settings.',
        }
      }

      try {
        const { error } = await client.auth.resend({
          type: 'signup',
          email: email.trim(),
          options: {
            emailRedirectTo: buildAuthRedirectUrl('/auth/callback'),
          },
        })
        if (error) {
          return { error: mapAuthErrorMessage(error.message) }
        }
        return { error: null }
      } catch (error: unknown) {
        return {
          error:
            error instanceof Error
              ? mapAuthErrorMessage(error.message)
              : 'Unable to resend verification email.',
        }
      }
    },
    [client],
  )

  const requestPasswordReset = useCallback(
    async (email: string): Promise<ActionResult> => {
      if (!client) {
        return {
          error: 'Authentication is not configured. Check Supabase environment settings.',
        }
      }

      try {
        const { error } = await client.auth.resetPasswordForEmail(email.trim(), {
          redirectTo: buildAuthRedirectUrl('/reset-password'),
        })
        if (error) {
          return { error: mapAuthErrorMessage(error.message) }
        }
        return { error: null }
      } catch (error: unknown) {
        return {
          error:
            error instanceof Error
              ? mapAuthErrorMessage(error.message)
              : 'Unable to request password reset.',
        }
      }
    },
    [client],
  )

  const updatePassword = useCallback(
    async (newPassword: string): Promise<ActionResult> => {
      if (!client) {
        return {
          error: 'Authentication is not configured. Check Supabase environment settings.',
        }
      }

      try {
        const { error } = await client.auth.updateUser({
          password: newPassword,
        })
        if (error) {
          return { error: mapAuthErrorMessage(error.message) }
        }
        return { error: null }
      } catch (error: unknown) {
        return {
          error:
            error instanceof Error
              ? mapAuthErrorMessage(error.message)
              : 'Unable to update password.',
        }
      }
    },
    [client],
  )

  const signOut = useCallback(async () => {
    authEpochRef.current += 1
    clearAllPendingDraftRequestIds()
    if (client) {
      await client.auth.signOut()
    }
    setSession(null)
    setBackendAuth(null)
    setBackendError(null)
    setSyncedToken(null)
    setAuthEvent(null)
  }, [client])

  const effectiveBackendAuth =
    accessToken && syncedToken === accessToken ? backendAuth : null

  const value = useMemo<AuthContextValue>(
    () => ({
      isConfigured,
      session,
      user: session?.user ?? null,
      authEvent,
      loading,
      backendAuth: effectiveBackendAuth,
      backendLoading,
      backendError,
      signInWithPassword,
      signUp,
      resendVerificationEmail,
      requestPasswordReset,
      updatePassword,
      signOut,
      refreshBackendAuth,
    }),
    [
      isConfigured,
      session,
      authEvent,
      loading,
      effectiveBackendAuth,
      backendLoading,
      backendError,
      signInWithPassword,
      signUp,
      resendVerificationEmail,
      requestPasswordReset,
      updatePassword,
      signOut,
      refreshBackendAuth,
    ],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
