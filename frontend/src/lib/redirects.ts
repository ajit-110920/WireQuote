const DEFAULT_AUTH_REDIRECT = '/account'

export function sanitizeRedirectPath(
  rawPath: string | null | undefined,
  fallback: string = DEFAULT_AUTH_REDIRECT,
): string {
  if (!rawPath) {
    return fallback
  }

  const trimmed = rawPath.trim()
  if (!trimmed.startsWith('/')) {
    return fallback
  }
  if (trimmed.startsWith('//') || trimmed.startsWith('/\\')) {
    return fallback
  }
  if (/[\r\n\t]/.test(trimmed)) {
    return fallback
  }

  // Ensure URL parser resolves strictly against the same origin
  try {
    const base = 'https://wirequote.local'
    const parsed = new URL(trimmed, base)
    if (parsed.origin !== base) {
      return fallback
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`
  } catch {
    return fallback
  }
}

export function buildAuthRedirectUrl(relativePath: string): string {
  const safePath = sanitizeRedirectPath(relativePath, '/auth/callback')
  return `${window.location.origin}${safePath}`
}

export function parseAuthUrlError(
  search: string,
  hash: string,
): string | null {
  const searchParams = new URLSearchParams(search)
  const hashClean = hash.startsWith('#') ? hash.slice(1) : hash
  const hashParams = new URLSearchParams(hashClean)

  const rawDescription =
    searchParams.get('error_description') ??
    hashParams.get('error_description') ??
    searchParams.get('error') ??
    hashParams.get('error')

  if (!rawDescription) {
    return null
  }

  const normalized = rawDescription.replace(/\+/g, ' ').trim()
  return normalized || 'Authentication link is invalid or has expired.'
}
