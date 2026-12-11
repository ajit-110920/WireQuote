import { describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import {
  MAX_LOGO_SIZE_BYTES,
  buildCompanyLogoPath,
  createSignedLogoUrl,
  isValidCompanyLogoPath,
  removeCompanyLogoObject,
  uploadCompanyLogo,
  validateLogoFile,
} from '@/lib/storage'

function makeFile(name: string, type: string, sizeBytes: number): File {
  const file = new File(['x'], name, { type })
  Object.defineProperty(file, 'size', { value: sizeBytes })
  return file
}

describe('company logo storage helpers', () => {
  it('validates allowed image MIME types and 2 MB size cap', () => {
    expect(validateLogoFile(makeFile('logo.png', 'image/png', 1024))).toBeNull()
    expect(validateLogoFile(makeFile('logo.jpg', 'image/jpeg', 2048))).toBeNull()
    expect(
      validateLogoFile(makeFile('logo.webp', 'image/webp', MAX_LOGO_SIZE_BYTES)),
    ).toBeNull()

    expect(
      validateLogoFile(makeFile('logo.svg', 'image/svg+xml', 512)),
    ).toBe('Logo must be a PNG, JPEG, or WebP image.')
    expect(
      validateLogoFile(makeFile('empty.png', 'image/png', 0)),
    ).toBe('Selected file is empty.')
    expect(
      validateLogoFile(
        makeFile('huge.png', 'image/png', MAX_LOGO_SIZE_BYTES + 1),
      ),
    ).toBe('Logo file size must not exceed 2 MB.')
  })

  it('builds and validates tenant-scoped logo paths', () => {
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    const path = buildCompanyLogoPath(
      companyId,
      makeFile('brand.webp', 'image/webp', 500),
    )

    expect(path.startsWith(`${companyId}/logo/logo-`)).toBe(true)
    expect(path.endsWith('.webp')).toBe(true)
    expect(isValidCompanyLogoPath(companyId, path)).toBe(true)
    expect(
      isValidCompanyLogoPath(companyId, 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/logo/a.png'),
    ).toBe(false)
    expect(isValidCompanyLogoPath(companyId, `${companyId}/logo/../a.png`)).toBe(
      false,
    )
  })

  it('uploads logo to private bucket and generates short-lived signed URL', async () => {
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    const uploadMock = vi.fn().mockResolvedValue({ data: {}, error: null })
    const createSignedUrlMock = vi.fn().mockResolvedValue({
      data: { signedUrl: 'https://demo.supabase.co/storage/v1/signed/logo.png' },
      error: null,
    })

    const mockClient = {
      storage: {
        from: vi.fn().mockReturnValue({
          upload: uploadMock,
          createSignedUrl: createSignedUrlMock,
        }),
      },
    } as unknown as SupabaseClient

    const uploadedPath = await uploadCompanyLogo(
      mockClient,
      companyId,
      makeFile('brand.png', 'image/png', 2048),
    )

    expect(uploadMock).toHaveBeenCalledWith(
      uploadedPath,
      expect.any(File),
      expect.objectContaining({ contentType: 'image/png', upsert: false }),
    )

    const signedUrl = await createSignedLogoUrl(
      mockClient,
      companyId,
      uploadedPath,
      300,
    )
    expect(createSignedUrlMock).toHaveBeenCalledWith(uploadedPath, 300)
    expect(signedUrl).toBe('https://demo.supabase.co/storage/v1/signed/logo.png')
  })

  it('logs a safe non-sensitive warning when logo cleanup fails', async () => {
    const companyId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    const logoPath = `${companyId}/logo/old-secret-path.png`
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})

    const mockClient = {
      storage: {
        from: vi.fn().mockReturnValue({
          remove: vi.fn().mockResolvedValue({
            data: null,
            error: {
              message: 'Bucket error with Bearer eyJhbGciOiJIUzI1NiJ9',
              statusCode: '403',
            },
          }),
        }),
      },
    } as unknown as SupabaseClient

    const removed = await removeCompanyLogoObject(mockClient, companyId, logoPath)

    expect(removed).toBe(false)
    expect(warnSpy).toHaveBeenCalledTimes(1)
    const warningMessage = String(warnSpy.mock.calls[0][0])
    expect(warningMessage).toContain('status=403')
    expect(warningMessage).not.toContain('Bearer')
    expect(warningMessage).not.toContain('eyJ')
    expect(warningMessage).not.toContain(logoPath)

    warnSpy.mockRestore()
  })
})
