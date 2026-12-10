import { describe, expect, it } from 'vitest'
import {
  buildAuthRedirectUrl,
  parseAuthUrlError,
  sanitizeRedirectPath,
} from '@/lib/redirects'

describe('redirect safety helpers', () => {
  it('allows safe internal relative paths', () => {
    expect(sanitizeRedirectPath('/account')).toBe('/account')
    expect(sanitizeRedirectPath('/account?tab=security#top')).toBe(
      '/account?tab=security#top',
    )
    expect(sanitizeRedirectPath(' /health ')).toBe('/health')
  })

  it('rejects external URLs, protocol-relative paths, and control characters', () => {
    expect(sanitizeRedirectPath('https://evil.example.com')).toBe('/account')
    expect(sanitizeRedirectPath('http://evil.example.com/login')).toBe('/account')
    expect(sanitizeRedirectPath('//evil.example.com')).toBe('/account')
    expect(sanitizeRedirectPath('/\\evil.example.com')).toBe('/account')
    expect(sanitizeRedirectPath('javascript:alert(1)')).toBe('/account')
    expect(sanitizeRedirectPath('account')).toBe('/account')
    expect(sanitizeRedirectPath('/account\nLocation: https://evil.com')).toBe(
      '/account',
    )
    expect(sanitizeRedirectPath(null, '/login')).toBe('/login')
  })

  it('builds auth redirect URLs anchored to current origin', () => {
    expect(buildAuthRedirectUrl('/auth/callback')).toBe(
      `${window.location.origin}/auth/callback`,
    )
    expect(buildAuthRedirectUrl('https://evil.com')).toBe(
      `${window.location.origin}/auth/callback`,
    )
  })

  it('parses auth errors from query string and hash fragments', () => {
    expect(
      parseAuthUrlError('?error=access_denied&error_description=Email+link+expired', ''),
    ).toBe('Email link expired')
    expect(
      parseAuthUrlError('', '#error=otp_expired&error_description=Token+expired'),
    ).toBe('Token expired')
    expect(parseAuthUrlError('', '')).toBeNull()
  })
})
