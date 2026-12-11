import type { SupabaseClient } from '@supabase/supabase-js'

export const COMPANY_ASSETS_BUCKET = 'company-assets'
export const MAX_LOGO_SIZE_BYTES = 2 * 1024 * 1024 // 2 MB (matches bucket limit)
export const ALLOWED_LOGO_MIME_TYPES = [
  'image/png',
  'image/jpeg',
  'image/webp',
] as const

const MIME_TO_EXTENSION: Record<string, string> = {
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
}

export function validateLogoFile(file: File): string | null {
  if (
    !ALLOWED_LOGO_MIME_TYPES.includes(
      file.type as (typeof ALLOWED_LOGO_MIME_TYPES)[number],
    )
  ) {
    return 'Logo must be a PNG, JPEG, or WebP image.'
  }

  if (file.size <= 0) {
    return 'Selected file is empty.'
  }

  if (file.size > MAX_LOGO_SIZE_BYTES) {
    return 'Logo file size must not exceed 2 MB.'
  }

  return null
}

export function buildCompanyLogoPath(companyId: string, file: File): string {
  const extension = MIME_TO_EXTENSION[file.type] ?? 'png'
  const uniquePart =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

  return `${companyId}/logo/logo-${Date.now()}-${uniquePart}.${extension}`
}

export function isValidCompanyLogoPath(
  companyId: string,
  logoPath: string,
): boolean {
  if (!logoPath || logoPath.includes('..')) {
    return false
  }
  return logoPath.startsWith(`${companyId}/logo/`)
}

export async function uploadCompanyLogo(
  client: SupabaseClient,
  companyId: string,
  file: File,
): Promise<string> {
  const validationError = validateLogoFile(file)
  if (validationError) {
    throw new Error(validationError)
  }

  const objectPath = buildCompanyLogoPath(companyId, file)
  const { error } = await client.storage
    .from(COMPANY_ASSETS_BUCKET)
    .upload(objectPath, file, {
      contentType: file.type,
      cacheControl: '3600',
      upsert: false,
    })

  if (error) {
    throw new Error(error.message || 'Failed to upload company logo.')
  }

  return objectPath
}

export async function createSignedLogoUrl(
  client: SupabaseClient,
  companyId: string,
  logoPath: string,
  expiresInSeconds = 300,
): Promise<string | null> {
  if (!isValidCompanyLogoPath(companyId, logoPath)) {
    return null
  }

  const { data, error } = await client.storage
    .from(COMPANY_ASSETS_BUCKET)
    .createSignedUrl(logoPath, expiresInSeconds)

  if (error || !data?.signedUrl) {
    return null
  }

  return data.signedUrl
}

function formatSafeStorageWarning(error: unknown): string {
  if (
    typeof error === 'object' &&
    error !== null &&
    'statusCode' in error &&
    (typeof (error as { statusCode?: unknown }).statusCode === 'string' ||
      typeof (error as { statusCode?: unknown }).statusCode === 'number')
  ) {
    return `status=${String((error as { statusCode: string | number }).statusCode)}`
  }
  return 'storage_cleanup_error'
}

export async function removeCompanyLogoObject(
  client: SupabaseClient,
  companyId: string,
  logoPath: string,
): Promise<boolean> {
  if (!isValidCompanyLogoPath(companyId, logoPath)) {
    return false
  }

  try {
    const { error } = await client.storage
      .from(COMPANY_ASSETS_BUCKET)
      .remove([logoPath])

    if (error) {
      console.warn(
        `[WireQuote] Non-blocking company logo cleanup warning (${formatSafeStorageWarning(error)}).`,
      )
      return false
    }

    return true
  } catch (error: unknown) {
    console.warn(
      `[WireQuote] Non-blocking company logo cleanup warning (${formatSafeStorageWarning(error)}).`,
    )
    return false
  }
}
