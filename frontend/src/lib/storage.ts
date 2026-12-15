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

export type CompanyAssetFolder = 'logo' | 'letterhead' | 'signature'

export function buildCompanyAssetPath(
  companyId: string,
  folder: CompanyAssetFolder,
  file: File,
): string {
  const extension = MIME_TO_EXTENSION[file.type] ?? 'png'
  const uniquePart =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

  return `${companyId}/${folder}/${folder}-${Date.now()}-${uniquePart}.${extension}`
}

export function buildCompanyLogoPath(companyId: string, file: File): string {
  return buildCompanyAssetPath(companyId, 'logo', file)
}

export function isValidCompanyAssetPath(
  companyId: string,
  assetPath: string,
  folder: CompanyAssetFolder,
): boolean {
  if (!assetPath || assetPath.includes('..')) {
    return false
  }
  return assetPath.startsWith(`${companyId}/${folder}/`)
}

export function isValidCompanyLogoPath(
  companyId: string,
  logoPath: string,
): boolean {
  return isValidCompanyAssetPath(companyId, logoPath, 'logo')
}

export async function uploadCompanyBrandingAsset(
  client: SupabaseClient,
  companyId: string,
  folder: CompanyAssetFolder,
  file: File,
): Promise<string> {
  const validationError = validateLogoFile(file)
  if (validationError) {
    throw new Error(validationError)
  }

  const objectPath = buildCompanyAssetPath(companyId, folder, file)
  const { error } = await client.storage
    .from(COMPANY_ASSETS_BUCKET)
    .upload(objectPath, file, {
      contentType: file.type,
      cacheControl: '3600',
      upsert: false,
    })

  if (error) {
    throw new Error(error.message || `Failed to upload company ${folder}.`)
  }

  return objectPath
}

export async function uploadCompanyLogo(
  client: SupabaseClient,
  companyId: string,
  file: File,
): Promise<string> {
  return uploadCompanyBrandingAsset(client, companyId, 'logo', file)
}

export async function createSignedAssetUrl(
  client: SupabaseClient,
  companyId: string,
  assetPath: string,
  folder: CompanyAssetFolder,
  expiresInSeconds = 300,
): Promise<string | null> {
  if (!isValidCompanyAssetPath(companyId, assetPath, folder)) {
    return null
  }

  const { data, error } = await client.storage
    .from(COMPANY_ASSETS_BUCKET)
    .createSignedUrl(assetPath, expiresInSeconds)

  if (error || !data?.signedUrl) {
    return null
  }

  return data.signedUrl
}

export async function createSignedLogoUrl(
  client: SupabaseClient,
  companyId: string,
  logoPath: string,
  expiresInSeconds = 300,
): Promise<string | null> {
  return createSignedAssetUrl(client, companyId, logoPath, 'logo', expiresInSeconds)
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

export async function removeCompanyBrandingAssetObject(
  client: SupabaseClient,
  companyId: string,
  assetPath: string,
  folder: CompanyAssetFolder,
): Promise<boolean> {
  if (!isValidCompanyAssetPath(companyId, assetPath, folder)) {
    return false
  }

  try {
    const { error } = await client.storage
      .from(COMPANY_ASSETS_BUCKET)
      .remove([assetPath])

    if (error) {
      console.warn(
        `[WireQuote] Non-blocking company ${folder} cleanup warning (${formatSafeStorageWarning(error)}).`,
      )
      return false
    }

    return true
  } catch (error: unknown) {
    console.warn(
      `[WireQuote] Non-blocking company ${folder} cleanup warning (${formatSafeStorageWarning(error)}).`,
    )
    return false
  }
}

export async function removeCompanyLogoObject(
  client: SupabaseClient,
  companyId: string,
  logoPath: string,
): Promise<boolean> {
  return removeCompanyBrandingAssetObject(client, companyId, logoPath, 'logo')
}
