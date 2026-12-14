import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider } from '@/context/AuthContext'
import { useAuth } from '@/context/auth-context'

function makeSession(userId: string, email: string, token: string): Session {
  return {
    access_token: token,
    refresh_token: `refresh-${token}`,
    expires_in: 3600,
    token_type: 'bearer',
    user: {
      id: userId,
      app_metadata: {},
      user_metadata: { full_name: email },
      aud: 'authenticated',
      email,
      email_confirmed_at: '2026-12-14T00:00:00Z',
      created_at: '2026-12-14T00:00:00Z',
    },
  } as Session
}

function Probe() {
  const { session, user, backendAuth, loading, signInWithPassword, signOut } =
    useAuth()
  return (
    <div>
      <span data-testid="loading">{String(loading)}</span>
      <span data-testid="user-email">{user?.email ?? 'none'}</span>
      <span data-testid="token">{session?.access_token ?? 'none'}</span>
      <span data-testid="backend-user">{backendAuth?.user_id ?? 'none'}</span>
      <button
        type="button"
        onClick={() => void signInWithPassword('fresh@example.com', 'Password123!')}
      >
        SignInNow
      </button>
      <button type="button" onClick={() => void signOut()}>
        SignOutNow
      </button>
    </div>
  )
}

function createDeferred<T>() {
  let resolve!: (val: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

describe('AuthContext delayed initialization race protection', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('prevents delayed getSession(null) from overwriting a newer authenticated session', async () => {
    const deferredGetSession = createDeferred<{
      data: { session: Session | null }
      error: null
    }>()
    const freshSession = makeSession(
      '11111111-1111-1111-1111-111111111111',
      'fresh@example.com',
      'jwt-fresh',
    )

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            user_id: '11111111-1111-1111-1111-111111111111',
            email: 'fresh@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    )

    let authListener: ((event: AuthChangeEvent, s: Session | null) => void) | null = null
    const mockClient = {
      auth: {
        getSession: vi.fn().mockReturnValue(deferredGetSession.promise),
        onAuthStateChange: vi.fn(
          (cb: (event: AuthChangeEvent, s: Session | null) => void) => {
            authListener = cb
            return { data: { subscription: { unsubscribe: vi.fn() } } }
          },
        ),
        signInWithPassword: vi.fn().mockImplementation(async () => {
          authListener?.('SIGNED_IN', freshSession)
          return { data: { session: freshSession }, error: null }
        }),
        signOut: vi.fn().mockResolvedValue({ error: null }),
      },
    } as unknown as SupabaseClient

    render(
      <AuthProvider supabaseClient={mockClient}>
        <Probe />
      </AuthProvider>,
    )

    // Trigger sign-in BEFORE mount-time getSession() resolves
    await act(async () => {
      screen.getByRole('button', { name: 'SignInNow' }).click()
    })
    await waitFor(() => {
      expect(screen.getByTestId('user-email')).toHaveTextContent('fresh@example.com')
      expect(screen.getByTestId('token')).toHaveTextContent('jwt-fresh')
    })

    // Late getSession() returns null — MUST NOT clear freshSession
    await act(async () => {
      deferredGetSession.resolve({ data: { session: null }, error: null })
    })

    expect(screen.getByTestId('user-email')).toHaveTextContent('fresh@example.com')
    expect(screen.getByTestId('token')).toHaveTextContent('jwt-fresh')
    expect(screen.getByTestId('loading')).toHaveTextContent('false')
  })

  it('prevents delayed getSession(oldSession) from restoring a session after logout', async () => {
    const staleSession = makeSession(
      '11111111-1111-1111-1111-111111111111',
      'stale@example.com',
      'jwt-stale',
    )
    const deferredGetSession = createDeferred<{
      data: { session: Session | null }
      error: null
    }>()

    vi.stubGlobal('fetch', vi.fn())
    let authListener: ((event: AuthChangeEvent, s: Session | null) => void) | null = null
    const mockClient = {
      auth: {
        getSession: vi.fn().mockReturnValue(deferredGetSession.promise),
        onAuthStateChange: vi.fn(
          (cb: (event: AuthChangeEvent, s: Session | null) => void) => {
            authListener = cb
            return { data: { subscription: { unsubscribe: vi.fn() } } }
          },
        ),
        signOut: vi.fn().mockImplementation(async () => {
          authListener?.('SIGNED_OUT', null)
          return { error: null }
        }),
      },
    } as unknown as SupabaseClient

    render(
      <AuthProvider supabaseClient={mockClient}>
        <Probe />
      </AuthProvider>,
    )

    await act(async () => {
      screen.getByRole('button', { name: 'SignOutNow' }).click()
    })

    // Now delayed initial getSession resolves with cached staleSession -> MUST remain signed out!
    await act(async () => {
      deferredGetSession.resolve({ data: { session: staleSession }, error: null })
    })

    expect(screen.getByTestId('user-email')).toHaveTextContent('none')
    expect(screen.getByTestId('token')).toHaveTextContent('none')
  })

  it('prevents delayed initialization or account switch from leaving stale user or backendAuth data', async () => {
    const userASession = makeSession(
      '11111111-1111-1111-1111-111111111111',
      'user-a@example.com',
      'jwt-a',
    )
    const userBSession = makeSession(
      '22222222-2222-2222-2222-222222222222',
      'user-b@example.com',
      'jwt-b',
    )
    const deferredGetSession = createDeferred<{
      data: { session: Session | null }
      error: null
    }>()

    vi.stubGlobal(
      'fetch',
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        const auth = (init?.headers as Record<string, string>)?.Authorization ?? ''
        const isUserB = auth.includes('jwt-b')
        return new Response(
          JSON.stringify({
            user_id: isUserB
              ? '22222222-2222-2222-2222-222222222222'
              : '11111111-1111-1111-1111-111111111111',
            email: isUserB ? 'user-b@example.com' : 'user-a@example.com',
            role: 'authenticated',
            profile: null,
            memberships: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }),
    )

    let authListener: ((event: AuthChangeEvent, s: Session | null) => void) | null = null
    const mockClient = {
      auth: {
        getSession: vi.fn().mockReturnValue(deferredGetSession.promise),
        onAuthStateChange: vi.fn(
          (cb: (event: AuthChangeEvent, s: Session | null) => void) => {
            authListener = cb
            return { data: { subscription: { unsubscribe: vi.fn() } } }
          },
        ),
        signOut: vi.fn().mockResolvedValue({ error: null }),
      },
    } as unknown as SupabaseClient

    render(
      <AuthProvider supabaseClient={mockClient}>
        <Probe />
      </AuthProvider>,
    )

    // Switch account to User B before initial getSession settles
    await act(async () => {
      authListener?.('SIGNED_IN', userBSession)
    })

    await waitFor(() => {
      expect(screen.getByTestId('user-email')).toHaveTextContent('user-b@example.com')
      expect(screen.getByTestId('backend-user')).toHaveTextContent(
        '22222222-2222-2222-2222-222222222222',
      )
    })

    // Delayed getSession resolving with old User A MUST NOT restore User A
    await act(async () => {
      deferredGetSession.resolve({ data: { session: userASession }, error: null })
    })

    expect(screen.getByTestId('user-email')).toHaveTextContent('user-b@example.com')
    expect(screen.getByTestId('token')).toHaveTextContent('jwt-b')
    expect(screen.getByTestId('backend-user')).toHaveTextContent(
      '22222222-2222-2222-2222-222222222222',
    )
  })
})
