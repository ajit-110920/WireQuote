import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useAuth } from '@/context/auth-context'
import { TenantContext, type TenantContextValue } from '@/context/tenant-context'
import {
  ApiError,
  createCompany,
  fetchCurrentCompany,
  updateCurrentCompany,
} from '@/lib/api'
import {
  createSignedLogoUrl,
  removeCompanyLogoObject,
  uploadCompanyLogo,
} from '@/lib/storage'
import { getSupabaseClient, isSupabaseConfigured } from '@/lib/supabase'
import type {
  CompanyCreatePayload,
  CompanyResponse,
  CompanyUpdatePayload,
} from '@/types/auth'

const STORAGE_KEY_PREFIX = 'wirequote.activeCompanyId.'

function readStoredCompanyId(userId: string): string | null {
  try {
    return window.localStorage.getItem(`${STORAGE_KEY_PREFIX}${userId}`)
  } catch {
    return null
  }
}

function writeStoredCompanyId(userId: string, companyId: string | null): void {
  try {
    const key = `${STORAGE_KEY_PREFIX}${userId}`
    if (companyId) {
      window.localStorage.setItem(key, companyId)
    } else {
      window.localStorage.removeItem(key)
    }
  } catch {
    // Ignore storage quota or privacy-mode errors
  }
}

function resolveDefaultClient(): SupabaseClient | null {
  if (!isSupabaseConfigured()) {
    return null
  }
  return getSupabaseClient()
}

interface LogoUrlState {
  companyId: string
  logoPath: string
  signedUrl: string | null
}

export interface TenantProviderProps {
  children: ReactNode
  supabaseClient?: SupabaseClient | null
}

export function TenantProvider({
  children,
  supabaseClient,
}: TenantProviderProps) {
  const { session, user, backendAuth, refreshBackendAuth } = useAuth()
  const client = useMemo(
    () => (supabaseClient !== undefined ? supabaseClient : resolveDefaultClient()),
    [supabaseClient],
  )

  const accessToken = session?.access_token ?? null
  const userId = user?.id ?? null

  const memberships = useMemo(
    () => (backendAuth?.memberships ?? []).filter((m) => m.is_active),
    [backendAuth],
  )

  const [selectedByUser, setSelectedByUser] = useState<{
    userId: string
    companyId: string
  } | null>(null)
  const [fetchedCompany, setFetchedCompany] = useState<CompanyResponse | null>(
    null,
  )
  const [loadedKey, setLoadedKey] = useState<string | null>(null)
  const [errorState, setErrorState] = useState<{
    key: string
    message: string
  } | null>(null)
  const [manualLoading, setManualLoading] = useState<boolean>(false)
  const [logoState, setLogoState] = useState<LogoUrlState | null>(null)

  const activeCompanyId = useMemo(() => {
    if (!userId || memberships.length === 0) {
      return null
    }

    const validIds = new Set(memberships.map((m) => m.company_id))
    if (
      selectedByUser &&
      selectedByUser.userId === userId &&
      validIds.has(selectedByUser.companyId)
    ) {
      return selectedByUser.companyId
    }

    const stored = readStoredCompanyId(userId)
    if (stored && validIds.has(stored)) {
      return stored
    }

    return memberships[0].company_id
  }, [userId, memberships, selectedByUser])

  const activeMembership = useMemo(() => {
    if (!activeCompanyId) {
      return null
    }
    return memberships.find((m) => m.company_id === activeCompanyId) ?? null
  }, [memberships, activeCompanyId])

  const activeRole = activeMembership?.role ?? null
  const canManageCompany = activeRole === 'owner' || activeRole === 'admin'

  // Persist validated active company ID per user
  useEffect(() => {
    if (!userId || !activeCompanyId) {
      return
    }
    writeStoredCompanyId(userId, activeCompanyId)
  }, [userId, activeCompanyId])

  const requestKey =
    accessToken && activeCompanyId ? `${accessToken}:${activeCompanyId}` : null

  // Fetch authoritative company details from backend whenever token or activeCompanyId changes
  useEffect(() => {
    if (!accessToken || !activeCompanyId || !requestKey) {
      return
    }

    const controller = new AbortController()
    let active = true

    fetchCurrentCompany(accessToken, activeCompanyId, controller.signal)
      .then((company) => {
        if (!active) {
          return
        }
        setFetchedCompany(company)
        setErrorState(null)
        setLoadedKey(requestKey)
      })
      .catch((error: unknown) => {
        if (!active) {
          return
        }
        if (error instanceof DOMException && error.name === 'AbortError') {
          return
        }
        setFetchedCompany(null)
        setLoadedKey(requestKey)
        const message =
          error instanceof ApiError
            ? error.message
            : error instanceof Error
              ? error.message
              : 'Unable to load company profile.'
        setErrorState({ key: requestKey, message })
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [accessToken, activeCompanyId, requestKey])

  // Prevent stale company data from ever being returned after switch or logout
  const activeCompany = useMemo(() => {
    if (!userId || !activeCompanyId) {
      return null
    }
    if (fetchedCompany && fetchedCompany.id === activeCompanyId) {
      return fetchedCompany
    }
    return null
  }, [userId, activeCompanyId, fetchedCompany])

  const companyError = useMemo(() => {
    if (!requestKey || !errorState || errorState.key !== requestKey) {
      return null
    }
    return errorState.message
  }, [requestKey, errorState])

  const companyLoading =
    manualLoading ||
    Boolean(requestKey && loadedKey !== requestKey && companyError === null)

  // Fetch short-lived signed URL for private company logo when logo_path changes
  const activeLogoPath = activeCompany?.logo_path ?? null
  useEffect(() => {
    if (!client || !activeCompanyId || !activeLogoPath) {
      return
    }

    let active = true
    createSignedLogoUrl(client, activeCompanyId, activeLogoPath, 300)
      .then((signedUrl) => {
        if (!active) {
          return
        }
        setLogoState({
          companyId: activeCompanyId,
          logoPath: activeLogoPath,
          signedUrl,
        })
      })
      .catch(() => {
        if (!active) {
          return
        }
        setLogoState({
          companyId: activeCompanyId,
          logoPath: activeLogoPath,
          signedUrl: null,
        })
      })

    return () => {
      active = false
    }
  }, [client, activeCompanyId, activeLogoPath])

  const logoUrl = useMemo(() => {
    if (!activeCompanyId || !activeLogoPath || !logoState) {
      return null
    }
    if (
      logoState.companyId === activeCompanyId &&
      logoState.logoPath === activeLogoPath
    ) {
      return logoState.signedUrl
    }
    return null
  }, [activeCompanyId, activeLogoPath, logoState])

  const refreshCompany = useCallback(async () => {
    if (!accessToken || !activeCompanyId || !requestKey) {
      return
    }
    setManualLoading(true)
    setErrorState(null)
    try {
      const company = await fetchCurrentCompany(accessToken, activeCompanyId)
      setFetchedCompany(company)
      setLoadedKey(requestKey)
      if (client && company.logo_path) {
        const signedUrl = await createSignedLogoUrl(
          client,
          activeCompanyId,
          company.logo_path,
          300,
        )
        setLogoState({
          companyId: activeCompanyId,
          logoPath: company.logo_path,
          signedUrl,
        })
      } else {
        setLogoState(null)
      }
    } catch (error: unknown) {
      const message =
        error instanceof Error ? error.message : 'Unable to refresh company.'
      setErrorState({ key: requestKey, message })
    } finally {
      setManualLoading(false)
    }
  }, [accessToken, activeCompanyId, requestKey, client])

  const selectCompany = useCallback(
    (companyId: string) => {
      if (!userId) {
        return
      }
      const allowed = memberships.some((m) => m.company_id === companyId)
      if (!allowed) {
        return
      }
      if (companyId === activeCompanyId) {
        writeStoredCompanyId(userId, companyId)
        if (companyError) {
          void refreshCompany()
        }
        return
      }
      setErrorState(null)
      setFetchedCompany(null)
      setLoadedKey(null)
      setLogoState(null)
      setSelectedByUser({ userId, companyId })
      writeStoredCompanyId(userId, companyId)
    },
    [userId, memberships, activeCompanyId, companyError, refreshCompany],
  )

  const createAndSelectCompany = useCallback(
    async (payload: CompanyCreatePayload): Promise<CompanyResponse> => {
      if (!accessToken || !userId) {
        throw new Error('You must be signed in to create a company.')
      }

      const created = await createCompany(accessToken, payload)
      const nextKey = `${accessToken}:${created.id}`
      setSelectedByUser({ userId, companyId: created.id })
      writeStoredCompanyId(userId, created.id)
      setFetchedCompany(created)
      setLoadedKey(nextKey)
      setErrorState(null)
      setLogoState(null)

      await refreshBackendAuth()
      return created
    },
    [accessToken, userId, refreshBackendAuth],
  )

  const updateCompany = useCallback(
    async (payload: CompanyUpdatePayload): Promise<CompanyResponse> => {
      if (!accessToken || !activeCompanyId) {
        throw new Error('No active company selected.')
      }
      if (!canManageCompany) {
        throw new Error('Only company owners and admins can update settings.')
      }

      const updated = await updateCurrentCompany(
        accessToken,
        activeCompanyId,
        payload,
      )
      setFetchedCompany(updated)
      if (requestKey) {
        setLoadedKey(requestKey)
      }
      await refreshBackendAuth()
      return updated
    },
    [
      accessToken,
      activeCompanyId,
      canManageCompany,
      requestKey,
      refreshBackendAuth,
    ],
  )

  const uploadLogo = useCallback(
    async (file: File): Promise<CompanyResponse> => {
      if (!client) {
        throw new Error('Supabase storage client is not configured.')
      }
      if (!accessToken || !activeCompanyId) {
        throw new Error('No active company selected.')
      }
      if (!canManageCompany) {
        throw new Error('Only company owners and admins can upload a logo.')
      }

      const previousLogoPath = activeCompany?.logo_path ?? null
      const newLogoPath = await uploadCompanyLogo(client, activeCompanyId, file)

      let updated: CompanyResponse
      try {
        updated = await updateCurrentCompany(accessToken, activeCompanyId, {
          logo_path: newLogoPath,
        })
      } catch (error) {
        // Clean up new file so failed DB update never leaves orphaned storage objects
        // and the previous logo remains intact
        await removeCompanyLogoObject(client, activeCompanyId, newLogoPath)
        throw error
      }

      setFetchedCompany(updated)
      if (requestKey) {
        setLoadedKey(requestKey)
      }

      const signedUrl = await createSignedLogoUrl(
        client,
        activeCompanyId,
        newLogoPath,
        300,
      )
      setLogoState({
        companyId: activeCompanyId,
        logoPath: newLogoPath,
        signedUrl,
      })

      if (previousLogoPath && previousLogoPath !== newLogoPath) {
        await removeCompanyLogoObject(client, activeCompanyId, previousLogoPath)
      }

      await refreshBackendAuth()
      return updated
    },
    [
      client,
      accessToken,
      activeCompanyId,
      canManageCompany,
      activeCompany?.logo_path,
      requestKey,
      refreshBackendAuth,
    ],
  )

  const removeLogo = useCallback(async (): Promise<CompanyResponse> => {
    if (!accessToken || !activeCompanyId) {
      throw new Error('No active company selected.')
    }
    if (!canManageCompany) {
      throw new Error('Only company owners and admins can remove a logo.')
    }

    const previousLogoPath = activeCompany?.logo_path ?? null
    const updated = await updateCurrentCompany(accessToken, activeCompanyId, {
      logo_path: '',
    })

    setFetchedCompany(updated)
    if (requestKey) {
      setLoadedKey(requestKey)
    }
    setLogoState(null)

    if (client && previousLogoPath) {
      await removeCompanyLogoObject(client, activeCompanyId, previousLogoPath)
    }

    await refreshBackendAuth()
    return updated
  }, [
    client,
    accessToken,
    activeCompanyId,
    canManageCompany,
    activeCompany?.logo_path,
    requestKey,
    refreshBackendAuth,
  ])

  const value = useMemo<TenantContextValue>(
    () => ({
      memberships,
      activeCompanyId,
      activeMembership,
      activeRole,
      canManageCompany,
      activeCompany,
      companyLoading,
      companyError,
      logoUrl,
      selectCompany,
      refreshCompany,
      createAndSelectCompany,
      updateCompany,
      uploadLogo,
      removeLogo,
    }),
    [
      memberships,
      activeCompanyId,
      activeMembership,
      activeRole,
      canManageCompany,
      activeCompany,
      companyLoading,
      companyError,
      logoUrl,
      selectCompany,
      refreshCompany,
      createAndSelectCompany,
      updateCompany,
      uploadLogo,
      removeLogo,
    ],
  )

  return (
    <TenantContext.Provider value={value}>{children}</TenantContext.Provider>
  )
}
