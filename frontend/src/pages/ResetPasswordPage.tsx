import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { parseAuthUrlError } from '@/lib/redirects'

export function ResetPasswordPage() {
  const { session, loading, updatePassword } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()

  const urlError = parseAuthUrlError(location.search, location.hash)

  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [confirmError, setConfirmError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [updated, setUpdated] = useState(false)

  const validate = (): boolean => {
    let valid = true
    if (password.length < 8) {
      setPasswordError('New password must be at least 8 characters.')
      valid = false
    } else {
      setPasswordError(null)
    }

    if (confirmPassword !== password) {
      setConfirmError('Passwords do not match.')
      valid = false
    } else {
      setConfirmError(null)
    }
    return valid
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)

    if (!validate()) {
      return
    }

    setSubmitting(true)
    try {
      const result = await updatePassword(password)
      if (result.error) {
        setFormError(result.error)
        return
      }
      setUpdated(true)
    } finally {
      setSubmitting(false)
    }
  }

  if (urlError) {
    return (
      <AuthLayout
        title="Password reset link invalid"
        subtitle="Your recovery link may have expired or already been used."
      >
        <Alert variant="error" title="Unable to verify reset link">
          {urlError}
        </Alert>
        <Link
          to="/forgot-password"
          className="inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
        >
          Request a new reset link
        </Link>
      </AuthLayout>
    )
  }

  if (loading) {
    return (
      <AuthLayout
        title="Validating reset link"
        subtitle="Please wait while we verify your recovery session."
      >
        <p role="status" className="text-sm text-slate-600">
          Verifying recovery token...
        </p>
      </AuthLayout>
    )
  }

  if (!session && !updated) {
    return (
      <AuthLayout
        title="Recovery session expired"
        subtitle="Request a fresh password reset link to continue."
        footer={
          <Link
            to="/login"
            className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
          >
            Back to sign in
          </Link>
        }
      >
        <Alert variant="warning">
          No active password recovery session was found. Links expire after one
          use or after their validity window.
        </Alert>
        <Link
          to="/forgot-password"
          className="inline-flex w-full items-center justify-center rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
        >
          Request a new reset link
        </Link>
      </AuthLayout>
    )
  }

  if (updated) {
    return (
      <AuthLayout
        title="Password updated"
        subtitle="Your account password has been changed."
      >
        <Alert variant="success">
          Your password was updated successfully. You are signed in and ready to
          continue.
        </Alert>
        <Button
          type="button"
          className="w-full"
          size="lg"
          onClick={() => navigate('/dashboard', { replace: true })}
        >
          Continue to Workspace
        </Button>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Choose a new password"
      subtitle="Enter a new password for your WireQuote account."
    >
      {formError && <Alert variant="error">{formError}</Alert>}

      <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
        <Input
          label="New password"
          type="password"
          name="password"
          autoComplete="new-password"
          placeholder="Enter new password"
          hint="Minimum 8 characters."
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={passwordError}
        />

        <Input
          label="Confirm new password"
          type="password"
          name="confirmPassword"
          autoComplete="new-password"
          placeholder="Re-enter new password"
          required
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          error={confirmError}
        />

        <Button type="submit" className="w-full" size="lg" loading={submitting}>
          {submitting ? 'Updating password...' : 'Update password'}
        </Button>
      </form>
    </AuthLayout>
  )
}
