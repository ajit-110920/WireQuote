import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'
import { sanitizeRedirectPath } from '@/lib/redirects'

interface LocationState {
  notice?: string
}

export function LoginPage() {
  const { signInWithPassword, resendVerificationEmail, isConfigured } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const locationState = location.state as LocationState | null
  const nextPath = sanitizeRedirectPath(searchParams.get('next'), '/dashboard')

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [emailError, setEmailError] = useState<string | null>(null)
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [needsVerification, setNeedsVerification] = useState(false)
  const [resendMessage, setResendMessage] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [resending, setResending] = useState(false)

  const validate = (): boolean => {
    let valid = true
    const trimmedEmail = email.trim()

    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setEmailError('Enter a valid email address.')
      valid = false
    } else {
      setEmailError(null)
    }

    if (!password) {
      setPasswordError('Enter your password.')
      valid = false
    } else {
      setPasswordError(null)
    }

    return valid
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setFormError(null)
    setResendMessage(null)
    setNeedsVerification(false)

    if (!validate()) {
      return
    }

    setSubmitting(true)
    try {
      const result = await signInWithPassword(email, password)
      if (result.error) {
        setFormError(result.error)
        setNeedsVerification(result.needsEmailVerification)
        return
      }
      navigate(nextPath, { replace: true })
    } finally {
      setSubmitting(false)
    }
  }

  const handleResend = async () => {
    setResending(true)
    setResendMessage(null)
    try {
      const result = await resendVerificationEmail(email)
      if (result.error) {
        setFormError(result.error)
      } else {
        setResendMessage(
          `Verification email sent to ${email.trim()}. Check your inbox and spam folder.`,
        )
      }
    } finally {
      setResending(false)
    }
  }

  return (
    <AuthLayout
      title="Sign in to WireQuote"
      subtitle="Access your contractor workspace and quotation tools."
      footer={
        <span>
          New to WireQuote?{' '}
          <Link
            to="/register"
            className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
          >
            Create an account
          </Link>
        </span>
      }
    >
      {!isConfigured && (
        <Alert variant="warning" title="Configuration required">
          Supabase environment variables are missing in <code>frontend/.env</code>.
        </Alert>
      )}

      {locationState?.notice && (
        <Alert variant="success">{locationState.notice}</Alert>
      )}

      {resendMessage && <Alert variant="success">{resendMessage}</Alert>}

      {formError && (
        <Alert variant="error">
          <div className="space-y-2">
            <p>{formError}</p>
            {needsVerification && email.trim() && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                loading={resending}
                onClick={() => void handleResend()}
              >
                Resend verification email
              </Button>
            )}
          </div>
        </Alert>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
        <Input
          label="Work email"
          type="email"
          name="email"
          autoComplete="email"
          placeholder="you@company.com"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={emailError}
        />

        <div className="space-y-1">
          <Input
            label="Password"
            type="password"
            name="password"
            autoComplete="current-password"
            placeholder="Enter your password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={passwordError}
          />
          <div className="flex justify-end">
            <Link
              to="/forgot-password"
              className="text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              Forgot password?
            </Link>
          </div>
        </div>

        <Button
          type="submit"
          className="w-full"
          size="lg"
          loading={submitting}
          disabled={!isConfigured}
        >
          {submitting ? 'Signing in...' : 'Sign in'}
        </Button>
      </form>
    </AuthLayout>
  )
}
