import { useId, type InputHTMLAttributes } from 'react'

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string
  error?: string | null
  hint?: string
}

export function Input({
  label,
  error,
  hint,
  id,
  className = '',
  required,
  onWheel,
  ...props
}: InputProps) {
  const generatedId = useId()
  const inputId = id ?? generatedId
  const errorId = `${inputId}-error`
  const hintId = `${inputId}-hint`

  const describedBy = [error ? errorId : null, hint ? hintId : null]
    .filter(Boolean)
    .join(' ')

  return (
    <div className="space-y-1.5">
      <label
        htmlFor={inputId}
        className="block text-sm font-medium text-slate-800"
      >
        {label}
        {required && (
          <span aria-hidden="true" className="text-red-600 ml-0.5">
            *
          </span>
        )}
      </label>

      <input
        id={inputId}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        onWheel={(event) => {
          // Prevent accidental mouse-wheel stepping on focused number inputs when scrolling forms
          if (props.type === 'number') {
            event.currentTarget.blur()
          }
          onWheel?.(event)
        }}
        className={`block w-full rounded-lg border bg-white px-3 py-2 text-sm text-[#192943] placeholder:text-[#889AB3] shadow-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 ${
          error
            ? 'border-red-400 focus-visible:ring-red-500'
            : 'border-[#CBD5E1] focus-visible:border-[#225BDC] focus-visible:ring-[#225BDC]'
        } ${className}`.trim()}
        {...props}
      />

      {hint && (
        <p id={hintId} className="text-xs text-slate-500">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} role="alert" className="text-xs font-medium text-red-600">
          {error}
        </p>
      )}
    </div>
  )
}
