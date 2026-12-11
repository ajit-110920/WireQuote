// Valid 1x1 transparent PNG (67 bytes)
const TINY_PNG_BASE64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='

export interface UploadFilePayload {
  name: string
  mimeType: string
  buffer: Buffer
}

export function createValidPngFile(name = 'company-logo.png'): UploadFilePayload {
  return {
    name,
    mimeType: 'image/png',
    buffer: Buffer.from(TINY_PNG_BASE64, 'base64'),
  }
}

export function createUnsupportedSvgFile(name = 'invalid-logo.svg'): UploadFilePayload {
  return {
    name,
    mimeType: 'image/svg+xml',
    buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"/>'),
  }
}

export function createOversizedPngFile(name = 'oversized-logo.png'): UploadFilePayload {
  const header = Buffer.from(TINY_PNG_BASE64, 'base64')
  const oversizedLength = 2 * 1024 * 1024 + 1024 // 2 MB + 1 KB
  const buffer = Buffer.alloc(oversizedLength)
  header.copy(buffer)
  return {
    name,
    mimeType: 'image/png',
    buffer,
  }
}
