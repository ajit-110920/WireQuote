/**
 * Lightweight dirty-navigation guard registry so unsaved quotation drafts
 * protect internal sidebar/SPA link clicks in addition to browser beforeunload.
 * Sign-out deliberately bypasses this guard so users are never trapped.
 */

let activeDirtyCheck: (() => boolean) | null = null

export function registerDirtyGuard(check: (() => boolean) | null): void {
  activeDirtyCheck = check
}

export function isWorkspaceDirty(): boolean {
  return activeDirtyCheck ? activeDirtyCheck() : false
}

export function confirmLeaveIfDirty(
  message = 'You have unsaved quotation changes. Leave without saving?',
): boolean {
  if (!isWorkspaceDirty()) return true
  return window.confirm(message)
}
