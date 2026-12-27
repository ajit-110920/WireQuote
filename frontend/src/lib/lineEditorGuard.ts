/**
 * Framework-independent response guard adapted from Design A reference/lineEditor.ts.
 * Prevents delayed or out-of-order responses from overwriting newer edits or switching tenants.
 */
export function createResponseGuard() {
  const pending = new Map<string, symbol>()
  return {
    invalidate() {
      pending.clear()
    },
    begin(channel: string, scope: string) {
      const id = Symbol()
      pending.set(channel, id)
      return (currentScope: string, apply: () => void): boolean => {
        if (pending.get(channel) !== id) return false
        pending.delete(channel)
        if (!scope || scope !== currentScope) return false
        apply()
        return true
      }
    },
  }
}
