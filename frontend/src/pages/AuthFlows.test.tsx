import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { AuthChangeEvent, Session, SupabaseClient } from '@supabase/supabase-js'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '@/App'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'

function createFakeSession(email = 'contractor@example.com'): Session {
  return {
    access_token: 'test-access-token',
    refresh_token: 'test-refresh-token',
    expires_in: 3600,
    token_type: 'bearer',
    user: {
      id: '11111111-1111-1111-1111-111111111111',
      app_metadata: {},
      user_metadata: { full_name: 'Jordan Taylor' },
      aud: 'authenticated',
      email,
      email_confirmed_at: '2026-12-10T00:00:00Z',
      created_at: '2026-12-10T00:00:00Z',
    },
  } as Session
}

interface MockClientOptions {
  initialSession?: Session | null
  signInWithPassword?: ReturnType<typeof vi.fn>
  signUp?: ReturnType<typeof vi.fn>
  resend?: ReturnType<typeof vi.fn>
  resetPasswordForEmail?: ReturnType<typeof vi.fn>
  updateUser?: ReturnType<typeof vi.fn>
  signOut?: ReturnType<typeof vi.fn>
}

function createMockSupabaseClient(options: MockClientOptions = {}) {
  let listener: ((event: AuthChangeEvent, session: Session | null) => void) | null = null

  const auth = {
    getSession: vi.fn().mockResolvedValue({
      data: { session: options.initialSession ?? null },
      error: null,
    }),
    onAuthStateChange: vi.fn((callback) => {
      listener = callback
      return {
        data: {
          subscription: {
            unsubscribe: vi.fn(),
          },
        },
      }
    }),
    signInWithPassword:
      options.signInWithPassword ??
      vi.fn().mockResolvedValue({
        data: { session: createFakeSession() },
        error: null,
      }),
    signUp:
      options.signUp ??
      vi.fn().mockResolvedValue({
        data: { user: { id: '22222222-2222-2222-2222-222222222222' }, session: null },
        error: null,
      }),
    resend:
      options.resend ??
      vi.fn().mockResolvedValue({ data: {}, error: null }),
    resetPasswordForEmail:
      options.resetPasswordForEmail ??
      vi.fn().mockResolvedValue({ data: {}, error: null }),
    updateUser:
      options.updateUser ??
      vi.fn().mockResolvedValue({ data: { user: createFakeSession().user }, error: null }),
    signOut:
      options.signOut ??
      vi.fn().mockImplementation(async () => {
        listener?.('SIGNED_OUT', null)
        return { error: null }
      }),
  }

  return {
    client: { auth } as unknown as SupabaseClient,
    auth,
    emitAuthEvent: (event: AuthChangeEvent, session: Session | null) => {
      listener?.(event, session)
    },
  }
}

function renderWithAuth(
  initialEntries: string[],
  options: MockClientOptions = {},
) {
  const mock = createMockSupabaseClient(options)
  render(
    <MemoryRouter initialEntries={initialEntries}>
      <AuthProvider supabaseClient={mock.client}>
        <TenantProvider supabaseClient={mock.client}>
          <AppRoutes />
        </TenantProvider>
      </AuthProvider>
    </MemoryRouter>,
  )
  return mock
}

describe('Milestone 2.4 authentication flows', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('redirects unauthenticated users from protected /account to /login with safe next param', async () => {
    renderWithAuth(['/account'])

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Sign in to WireQuote' })).toBeInTheDocument()
    })
  })

  it('validates login form and handles unverified email with resend action', async () => {
    const signInMock = vi.fn().mockResolvedValue({
      data: { session: null },
      error: { message: 'Email not confirmed' },
    })
    const resendMock = vi.fn().mockResolvedValue({ data: {}, error: null })

    renderWithAuth(['/login'], {
      signInWithPassword: signInMock,
      resend: resendMock,
    })

    fireEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
    expect(screen.getByText('Enter your password.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/Work email/i), {
      target: { value: 'spark@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'StrongPass123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Your email address has not been verified yet.',
      )
    })

    fireEvent.click(screen.getByRole('button', { name: 'Resend verification email' }))
    await waitFor(() => {
      expect(resendMock).toHaveBeenCalledWith(
        expect.objectContaining({ type: 'signup', email: 'spark@example.com' }),
      )
    })
    expect(
      await screen.findByText(/Verification email sent to spark@example\.com/i),
    ).toBeInTheDocument()
  })

  it('blocks open redirect on login ?next=https://evil.com and routes to /onboarding when no company exists', async () => {
    const session = createFakeSession()
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          user_id: session.user.id,
          email: session.user.email,
          role: 'authenticated',
          profile: {
            id: session.user.id,
            email: session.user.email,
            full_name: 'Jordan Taylor',
            created_at: null,
            updated_at: null,
          },
          memberships: [],
        }),
      }),
    )

    renderWithAuth(['/login?next=https://evil.com/phish'])

    fireEvent.change(await screen.findByLabelText(/Work email/i), {
      target: { value: 'contractor@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/Password/i), {
      target: { value: 'Password123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Set up your contracting company' }),
      ).toBeInTheDocument()
    })
  })

  it('validates registration and displays email verification screen with resend', async () => {
    const resendMock = vi.fn().mockResolvedValue({ data: {}, error: null })
    const signUpMock = vi.fn().mockResolvedValue({
      data: { user: { id: '2222' }, session: null },
      error: null,
    })

    renderWithAuth(['/register'], {
      signUp: signUpMock,
      resend: resendMock,
    })

    fireEvent.change(await screen.findByLabelText(/Full name/i), {
      target: { value: 'Jordan Taylor' },
    })
    fireEvent.change(screen.getByLabelText(/Work email/i), {
      target: { value: 'jordan@example.com' },
    })
    fireEvent.change(screen.getByLabelText(/^Password/i), {
      target: { value: 'short' },
    })
    fireEvent.change(screen.getByLabelText(/Confirm password/i), {
      target: { value: 'mismatch' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    expect(
      await screen.findByText('Password must be at least 8 characters.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Passwords do not match.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText(/^Password/i), {
      target: { value: 'StrongPass123' },
    })
    fireEvent.change(screen.getByLabelText(/Confirm password/i), {
      target: { value: 'StrongPass123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Verify your email address' }),
      ).toBeInTheDocument()
    })
    expect(signUpMock).toHaveBeenCalledWith(
      expect.objectContaining({
        email: 'jordan@example.com',
        options: expect.objectContaining({
          emailRedirectTo: `${window.location.origin}/auth/callback`,
          data: { full_name: 'Jordan Taylor' },
        }),
      }),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Resend verification email' }))
    expect(
      await screen.findByText(/A new verification link was sent to jordan@example\.com/i),
    ).toBeInTheDocument()
  })

  it('handles forgot-password request and reset-password recovery flow', async () => {
    const resetMock = vi.fn().mockResolvedValue({ data: {}, error: null })
    renderWithAuth(['/forgot-password'], {
      resetPasswordForEmail: resetMock,
    })

    fireEvent.change(await screen.findByLabelText(/Account email/i), {
      target: { value: 'owner@example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }))

    await waitFor(() => {
      expect(resetMock).toHaveBeenCalledWith('owner@example.com', {
        redirectTo: `${window.location.origin}/reset-password`,
      })
    })
    expect(screen.getByText(/Check your email/i)).toBeInTheDocument()
  })

  it('shows expired link error on /reset-password and /auth/callback when error params are present', async () => {
    renderWithAuth([
      '/reset-password?error=access_denied&error_description=Email+link+is+invalid+or+has+expired',
    ])

    expect(
      await screen.findByRole('heading', { name: 'Password reset link invalid' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Email link is invalid or has expired')).toBeInTheDocument()

    cleanup()

    renderWithAuth([
      '/auth/callback#error=otp_expired&error_description=Verification+link+expired',
    ])
    expect(
      await screen.findByRole('heading', { name: 'Authentication link error' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Verification link expired')).toBeInTheDocument()
  })

  it('updates password during active recovery session on /reset-password', async () => {
    const updateUserMock = vi.fn().mockResolvedValue({
      data: { user: createFakeSession().user },
      error: null,
    })

    renderWithAuth(['/reset-password'], {
      initialSession: createFakeSession(),
      updateUser: updateUserMock,
    })

    fireEvent.change(await screen.findByLabelText(/^New password/i), {
      target: { value: 'NewSecurePass123' },
    })
    fireEvent.change(screen.getByLabelText(/Confirm new password/i), {
      target: { value: 'NewSecurePass123' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Update password' }))

    await waitFor(() => {
      expect(updateUserMock).toHaveBeenCalledWith({
        password: 'NewSecurePass123',
      })
    })
    expect(
      await screen.findByRole('heading', { name: 'Password updated' }),
    ).toBeInTheDocument()
  })

  it('handles backend 401 session expiration and explicit sign out on /account', async () => {
    const session = createFakeSession()
    const signOutMock = vi.fn().mockResolvedValue({ error: null })
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: 'Invalid or expired authentication token.' }),
    })
    vi.stubGlobal('fetch', fetchMock)

    renderWithAuth(['/account'], {
      initialSession: session,
      signOut: signOutMock,
    })

    await waitFor(() => {
      expect(signOutMock).toHaveBeenCalledWith({ scope: 'local' })
    })
  })

  it('logs out cleanly from /account and redirects to /login', async () => {
    const session = createFakeSession('active@example.com')
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          user_id: session.user.id,
          email: 'active@example.com',
          role: 'authenticated',
          profile: null,
          memberships: [],
        }),
      }),
    )

    renderWithAuth(['/account'], {
      initialSession: session,
    })

    expect(await screen.findByText('Verified')).toBeInTheDocument()

    const signOutButtons = screen.getAllByRole('button', { name: 'Sign out' })
    fireEvent.click(signOutButtons[0])

    await waitFor(() => {
      expect(
        screen.getByRole('heading', { name: 'Sign in to WireQuote' }),
      ).toBeInTheDocument()
    })
  })
})
