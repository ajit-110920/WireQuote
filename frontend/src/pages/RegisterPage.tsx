import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AuthLayout } from '@/components/layout/AuthLayout'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useAuth } from '@/context/auth-context'

export function RegisterPage() {
  const { signUp, resendVerificationEmail, isConfigured } = useAuth()
  const navigate = useNavigate()

  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')

  const [emailError, setEmailError] = useState<string | null>(null)
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [confirmError, setConfirmError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [verificationSentTo, setVerificationSentTo] = useState<string | null>(null)
  const [resendNotice, setResendNotice] = useState<string | null>(null)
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

    if (password.length < 8) {
      setPasswordError('Password must be at least 8 characters.')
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
    setResendNotice(null)

    if (!validate()) {
      return
    }

    setSubmitting(true)
    try {
      const result = await signUp({
        email,
        password,
        fullName,
      })

      if (result.error) {
        setFormError(result.error)
        return
      }

      if (result.needsEmailVerification) {
        setVerificationSentTo(email.trim())
        return
      }

      navigate('/dashboard', { replace: true })
    } finally {
      setSubmitting(false)
    }
  }

  const handleResend = async () => {
    if (!verificationSentTo) {
      return
    }
    setResending(true)
    setFormError(null)
    setResendNotice(null)
    try {
      const result = await resendVerificationEmail(verificationSentTo)
      if (result.error) {
        setFormError(result.error)
      } else {
        setResendNotice(`A new verification link was sent to ${verificationSentTo}.`)
      }
    } finally {
      setResending(false)
    }
  }

  if (verificationSentTo) {
    return (
      <AuthLayout
        title="Verify your email address"
        subtitle="One quick step before signing in."
        footer={
          <Link
            to="/login"
            className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
          >
            Back to sign in
          </Link>
        }
      >
        <Alert variant="success" title="Verification email sent">
          We sent a confirmation link to <strong>{verificationSentTo}</strong>.
          Open the link in your email to activate your account.
        </Alert>

        {resendNotice && <Alert variant="info">{resendNotice}</Alert>}
        {formError && <Alert variant="error">{formError}</Alert>}

        <div className="space-y-3">
          <Button
            type="button"
            variant="outline"
            className="w-full"
            loading={resending}
            onClick={() => void handleResend()}
          >
            {resending ? 'Sending...' : 'Resend verification email'}
          </Button>
          <p className="text-xs text-center text-slate-500">
            Did not see it? Check your spam or promotions folder.
          </p>
        </div>
      </AuthLayout>
    )
  }

  return (
    <AuthLayout
      title="Create your WireQuote account"
      subtitle="Start automating electrical estimates in minutes."
      footer={
        <span>
          Already have an account?{' '}
          <Link
            to="/login"
            className="font-medium text-slate-900 underline underline-offset-4 hover:text-slate-700"
          >
            Sign in
          </Link>
        </span>
      }
    >
      {!isConfigured && (
        <Alert variant="warning" title="Configuration required">
          Supabase environment variables are missing in <code>frontend/.env</code>.
        </Alert>
      )}

      {formError && <Alert variant="error">{formError}</Alert>}

      <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
        <Input
          label="Full name"
          type="text"
          name="fullName"
          autoComplete="name"
          placeholder="Jordan Taylor"
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
        />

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

        <Input
          label="Password"
          type="password"
          name="password"
          autoComplete="new-password"
          placeholder="Create a strong password"
          hint="Minimum 8 characters."
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={passwordError}
        />

        <Input
          label="Confirm password"
          type="password"
          name="confirmPassword"
          autoComplete="new-password"
          placeholder="Re-enter your password"
          required
          value={confirmPassword}
          onChange={(e) => setConfirmPassword(e.target.value)}
          error={confirmError}
        />

        <Button
          type="submit"
          className="w-full"
          size="lg"
          loading={submitting}
          disabled={!isConfigured}
        >
          {submitting ? 'Creating account...' : 'Create account'}
        </Button>
      </form>
    </AuthLayout>
  )
}
