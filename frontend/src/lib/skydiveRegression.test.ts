import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  confirmLeaveIfDirty,
  isWorkspaceDirty,
  registerDirtyGuard,
} from './dirtyNavGuard'
import { createResponseGuard } from './lineEditorGuard'

describe('Skydive stabilization named regression tests', () => {
  afterEach(() => {
    registerDirtyGuard(null)
    vi.restoreAllMocks()
  })

  it('WQ-01: dirtyNavGuard blocks navigation when unsaved and allows after cancel/clean', () => {
    const confirmSpy = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true)
    registerDirtyGuard(() => true)

    expect(isWorkspaceDirty()).toBe(true)
    expect(confirmLeaveIfDirty('Unsaved draft')).toBe(false)
    expect(confirmSpy).toHaveBeenCalledWith('Unsaved draft')

    expect(confirmLeaveIfDirty('Unsaved draft')).toBe(true)

    registerDirtyGuard(null)
    expect(isWorkspaceDirty()).toBe(false)
    expect(confirmLeaveIfDirty('Unsaved draft')).toBe(true)
    expect(confirmSpy).toHaveBeenCalledTimes(2)
  })

  it('WQ-07: createResponseGuard rejects stale out-of-order and cross-company replies', () => {
    const guard = createResponseGuard()
    const applied: string[] = []
    const applyA1 = guard.begin('generate', 'company-a')
    const applyA2 = guard.begin('generate', 'company-a')

    // Older in-flight response for same company must be ignored
    expect(applyA1('company-a', () => applied.push('a1'))).toBe(false)
    expect(applyA2('company-a', () => applied.push('a2'))).toBe(true)
    expect(applied).toEqual(['a2'])

    // Switching companies invalidates all previous responses
    const applyCross = guard.begin('generate', 'company-a')
    expect(applyCross('company-b', () => applied.push('cross'))).toBe(false)
    expect(applied).toEqual(['a2'])

    // Explicit invalidate clears pending responses
    const applyCancelled = guard.begin('generate', 'company-b')
    guard.invalidate()
    expect(applyCancelled('company-b', () => applied.push('cancelled'))).toBe(false)
    expect(applied).toEqual(['a2'])
  })
})
