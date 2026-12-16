import { createClient, type SupabaseClient } from '@supabase/supabase-js'
import { expect, type Page } from '@playwright/test'

export interface LiveE2EConfig {
  ready: boolean
  supabaseUrl: string
  publishableKey: string
  email: string
  password: string
}

export function getLiveE2EConfig(): LiveE2EConfig {
  const supabaseUrl = (process.env.VITE_SUPABASE_URL ?? '').trim()
  const publishableKey = (process.env.VITE_SUPABASE_PUBLISHABLE_KEY ?? '').trim()
  const email = (process.env.E2E_USER_EMAIL ?? '').trim()
  const password = (process.env.E2E_USER_PASSWORD ?? '').trim()

  return {
    ready: Boolean(supabaseUrl && publishableKey && email && password),
    supabaseUrl,
    publishableKey,
    email,
    password,
  }
}

export function getSecondLiveE2EConfig(): LiveE2EConfig {
  const supabaseUrl = (process.env.VITE_SUPABASE_URL ?? '').trim()
  const publishableKey = (process.env.VITE_SUPABASE_PUBLISHABLE_KEY ?? '').trim()
  const email = (process.env.E2E_SECOND_USER_EMAIL ?? '').trim()
  const password = (process.env.E2E_SECOND_USER_PASSWORD ?? '').trim()

  return {
    ready: Boolean(supabaseUrl && publishableKey && email && password),
    supabaseUrl,
    publishableKey,
    email,
    password,
  }
}

export function getUnassignedLiveE2EConfig(): LiveE2EConfig {
  const supabaseUrl = (process.env.VITE_SUPABASE_URL ?? '').trim()
  const publishableKey = (process.env.VITE_SUPABASE_PUBLISHABLE_KEY ?? '').trim()
  const email = (process.env.E2E_UNASSIGNED_USER_EMAIL ?? '').trim()
  const password = (process.env.E2E_UNASSIGNED_USER_PASSWORD ?? '').trim()

  return {
    ready: Boolean(supabaseUrl && publishableKey && email && password),
    supabaseUrl,
    publishableKey,
    email,
    password,
  }
}

export async function signInViaUI(
  page: Page,
  email: string,
  password: string,
): Promise<void> {
  await page.goto('/login')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/(dashboard|onboarding)/, { timeout: 20_000 })
}

const cachedLiveSessions = new Map<
  string,
  { access_token: string; refresh_token: string; expiresAtMs: number }
>()

export async function createAuthenticatedTestClient(
  config: LiveE2EConfig,
): Promise<SupabaseClient> {
  const client = createClient(config.supabaseUrl, config.publishableKey, {
    auth: {
      persistSession: false,
      autoRefreshToken: false,
    },
  })

  const cacheKey = `${config.supabaseUrl}::${config.email.trim().toLowerCase()}`
  const existing = cachedLiveSessions.get(cacheKey)
  if (existing && existing.expiresAtMs > Date.now() + 120_000) {
    const { error } = await client.auth.setSession({
      access_token: existing.access_token,
      refresh_token: existing.refresh_token,
    })
    if (!error) {
      return client
    }
    cachedLiveSessions.delete(cacheKey)
  }

  let lastError: string | null = null
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const { data, error } = await client.auth.signInWithPassword({
        email: config.email,
        password: config.password,
      })
      if (!error && data.session) {
        cachedLiveSessions.set(cacheKey, {
          access_token: data.session.access_token,
          refresh_token: data.session.refresh_token,
          expiresAtMs: (data.session.expires_at ?? Math.floor(Date.now() / 1000) + 3600) * 1000,
        })
        return client
      }
      if (!error) {
        return client
      }
      lastError = error.message
      if (!error.message.toLowerCase().includes('fetch')) {
        break
      }
    } catch (err: unknown) {
      lastError = err instanceof Error ? err.message : String(err)
    }
    if (attempt < 3) {
      await new Promise((resolve) => setTimeout(resolve, 1500))
    }
  }

  throw new Error(`Failed to authenticate E2E test client: ${lastError ?? 'unknown error'}`)
}
