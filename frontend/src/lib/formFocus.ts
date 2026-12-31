/**
 * Scrolls the first invalid field or alert inside a form into view and focuses it.
 * Ensures validation and conflict errors are never silently offscreen on mobile viewports.
 */
export function focusFirstFormError(form: HTMLFormElement | null): void {
  if (!form) return
  window.requestAnimationFrame(() => {
    const invalidField = form.querySelector<HTMLElement>(
      '[aria-invalid="true"]:not([disabled])',
    )
    if (invalidField) {
      if (typeof invalidField.scrollIntoView === 'function') {
        invalidField.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
      invalidField.focus({ preventScroll: true })
      return
    }
    const alertEl = form.querySelector<HTMLElement>('[role="alert"]')
    if (alertEl && typeof alertEl.scrollIntoView === 'function') {
      alertEl.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  })
}
