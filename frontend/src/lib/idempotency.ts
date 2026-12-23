/**
 * Lightweight, privacy-safe client_request_id persistence for quotation draft creation.
 * Stores ONLY the opaque UUID string in sessionStorage, scoped by userId + scope + companyId
 * (zero quotation content or PII; cleared on sign-out and completed submission).
 */

const PREFIX = 'wq:draft_req_id:'

function storageKey(scope: string, companyId: string, userId: string): string {
  return `${PREFIX}${userId}:${scope}:${companyId}`
}

export function generateClientRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export function getOrCreatePendingDraftRequestId(
  scope: string,
  companyId: string,
  userId = 'anon',
): string {
  const key = storageKey(scope, companyId, userId)
  try {
    const existing = window.sessionStorage.getItem(key)
    if (existing && /^[0-9a-f-]{36}$/i.test(existing)) {
      return existing
    }
  } catch {
    // Ignore storage unavailability (private browsing / restricted context)
  }
  const fresh = generateClientRequestId()
  try {
    window.sessionStorage.setItem(key, fresh)
  } catch {
    // Fallback to in-memory UUID returned for this attempt
  }
  return fresh
}

export function clearPendingDraftRequestId(
  scope: string,
  companyId: string,
  userId = 'anon',
): void {
  try {
    window.sessionStorage.removeItem(storageKey(scope, companyId, userId))
  } catch {
    // Ignore storage unavailability
  }
}

export function clearAllPendingDraftRequestIds(): void {
  try {
    const toRemove: string[] = []
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const k = window.sessionStorage.key(i)
      if (k && k.startsWith(PREFIX)) {
        toRemove.push(k)
      }
    }
    for (const k of toRemove) {
      window.sessionStorage.removeItem(k)
    }
  } catch {
    // Ignore storage unavailability
  }
}
