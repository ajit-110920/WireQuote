import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'

export function ForgotPasswordPage() {
  const { requestPasswordReset, isConfigured } = useAuth()

  const [email, setEmail] = useState('')
  const [emailError, setEmailError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [submittedEmail, setSubmittedEmail] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)

    const trimmedEmail = email.trim()
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setEmailError('Enter a valid email address.')
      return
    }
    setEmailError(null)

    setSubmitting(true)
    try {
      const result = await requestPasswordReset(trimmedEmail)
      if (result.error) {
        setFormError(result.error)
        return
      }
      setSubmittedEmail(trimmedEmail)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your email address and we will send a recovery link."
      footer={
        <Link
          to="/login"
          className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
        >
          Back to sign in
        </Link>
      }
    >
      {submittedEmail ? (
        <div className="space-y-4">
          <Alert variant="success" title="Check your email">
            If an account exists for <strong>{submittedEmail}</strong>, a
            password recovery link has been sent.
          </Alert>
          <Button
            type="button"
            variant="outline"
            className="w-full"
            onClick={() => setSubmittedEmail(null)}
          >
            Send another link
          </Button>
        </div>
      ) : (
        <>
          {formError && <Alert variant="error">{formError}</Alert>}

          <form
            onSubmit={(e) => void handleSubmit(e)}
            noValidate
            className="space-y-4"
          >
            <Input
              label="Account email"
              type="email"
              name="email"
              autoComplete="email"
              placeholder="you@company.com"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              error={emailError}
            />

            <Button
              type="submit"
              className="w-full"
              size="lg"
              loading={submitting}
              disabled={!isConfigured}
            >
              {submitting ? 'Sending link...' : 'Send reset link'}
            </Button>
          </form>
        </>
      )}
    </AuthLayout>
  )
}
