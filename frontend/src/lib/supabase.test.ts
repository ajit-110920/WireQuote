import { describe, expect, it } from 'vitest'
import {
  buildSupabaseClient,
  getSupabaseConfig,
  isSupabaseConfigured,
} from '@/lib/supabase'

describe('supabase client configuration', () => {
  it('returns null config when environment variables are missing', () => {
    expect(getSupabaseConfig({})).toBeNull()
    expect(
      getSupabaseConfig({ VITE_SUPABASE_URL: 'https://demo.supabase.co' }),
    ).toBeNull()
    expect(
      getSupabaseConfig({ VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_test' }),
    ).toBeNull()
    expect(isSupabaseConfigured({})).toBe(false)
  })

  it('normalizes trailing slashes and whitespace from env variables', () => {
    const config = getSupabaseConfig({
      VITE_SUPABASE_URL: ' https://demo.supabase.co/ ',
      VITE_SUPABASE_PUBLISHABLE_KEY: ' sb_publishable_test ',
    })

    expect(config).toEqual({
      url: 'https://demo.supabase.co',
      publishableKey: 'sb_publishable_test',
    })
    expect(
      isSupabaseConfigured({
        VITE_SUPABASE_URL: 'https://demo.supabase.co',
        VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_test',
      }),
    ).toBe(true)
  })

  it('throws clear errors when building client with invalid inputs', () => {
    expect(() => buildSupabaseClient('', 'key')).toThrow(
      'VITE_SUPABASE_URL is required',
    )
    expect(() => buildSupabaseClient('not-a-url', 'key')).toThrow(
      'VITE_SUPABASE_URL must be a valid HTTP(S) URL.',
    )
    expect(() =>
      buildSupabaseClient('https://demo.supabase.co', '   '),
    ).toThrow('VITE_SUPABASE_PUBLISHABLE_KEY is required')
  })

  it('creates a Supabase client when valid URL and publishable key are supplied', () => {
    const client = buildSupabaseClient(
      'https://demo.supabase.co',
      'sb_publishable_test',
    )

    expect(client).toBeDefined()
    expect(client.auth).toBeDefined()
  })
})

