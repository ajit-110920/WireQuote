import { createClient, type SupabaseClient } from '@supabase/supabase-js'

export interface SupabaseEnvInput {
  VITE_SUPABASE_URL?: string
  VITE_SUPABASE_PUBLISHABLE_KEY?: string
}

export interface SupabaseConfig {
  url: string
  publishableKey: string
}

let cachedClient: SupabaseClient | null = null

export function getSupabaseConfig(
  env: SupabaseEnvInput = import.meta.env,
): SupabaseConfig | null {
  const url = env.VITE_SUPABASE_URL?.trim().replace(/\/+$/, '') ?? ''
  const publishableKey = env.VITE_SUPABASE_PUBLISHABLE_KEY?.trim() ?? ''

  if (!url || !publishableKey) {
    return null
  }

  return { url, publishableKey }
}

export function isSupabaseConfigured(
  env: SupabaseEnvInput = import.meta.env,
): boolean {
  return getSupabaseConfig(env) !== null
}

export function buildSupabaseClient(
  url: string,
  publishableKey: string,
): SupabaseClient {
  const normalizedUrl = url.trim().replace(/\/+$/, '')
  const normalizedKey = publishableKey.trim()

  if (!normalizedUrl) {
    throw new Error('VITE_SUPABASE_URL is required to initialize Supabase.')
  }
  if (!/^https?:\/\/.+/.test(normalizedUrl)) {
    throw new Error('VITE_SUPABASE_URL must be a valid HTTP(S) URL.')
  }
  if (!normalizedKey) {
    throw new Error(
      'VITE_SUPABASE_PUBLISHABLE_KEY is required to initialize Supabase.',
    )
  }

  return createClient(normalizedUrl, normalizedKey, {
    auth: {
      autoRefreshToken: true,
      persistSession: true,
      detectSessionInUrl: true,
      flowType: 'pkce',
    },
  })
}

export function getSupabaseClient(): SupabaseClient {
  if (cachedClient) {
    return cachedClient
  }

  const config = getSupabaseConfig()
  if (!config) {
    throw new Error(
      'Supabase is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY in frontend/.env.',
    )
  }

  cachedClient = buildSupabaseClient(config.url, config.publishableKey)
  return cachedClient
}

