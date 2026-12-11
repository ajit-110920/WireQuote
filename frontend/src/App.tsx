import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CompanyRequiredRoute } from '@/components/auth/CompanyRequiredRoute'
import { ProtectedRoute } from '@/components/auth/ProtectedRoute'
import { PublicOnlyRoute } from '@/components/auth/PublicOnlyRoute'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import { AccountPage } from '@/pages/AccountPage'
import { AuthCallbackPage } from '@/pages/AuthCallbackPage'
import { ComingSoonPage } from '@/pages/ComingSoonPage'
import { CompanySettingsPage } from '@/pages/CompanySettingsPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { ForgotPasswordPage } from '@/pages/ForgotPasswordPage'
import { HealthStatusPage } from '@/pages/HealthStatusPage'
import { LoginPage } from '@/pages/LoginPage'
import { OnboardingPage } from '@/pages/OnboardingPage'
import { RegisterPage } from '@/pages/RegisterPage'
import { ResetPasswordPage } from '@/pages/ResetPasswordPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HealthStatusPage />} />
      <Route path="/health" element={<HealthStatusPage />} />
      <Route
        path="/login"
        element={
          <PublicOnlyRoute>
            <LoginPage />
          </PublicOnlyRoute>
        }
      />
      <Route
        path="/register"
        element={
          <PublicOnlyRoute>
            <RegisterPage />
          </PublicOnlyRoute>
        }
      />
      <Route
        path="/forgot-password"
        element={
          <PublicOnlyRoute>
            <ForgotPasswordPage />
          </PublicOnlyRoute>
        }
      />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/auth/callback" element={<AuthCallbackPage />} />
      <Route
        path="/onboarding"
        element={
          <ProtectedRoute>
            <OnboardingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/dashboard"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <DashboardPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings/company"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <CompanySettingsPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/quotations"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <ComingSoonPage
                title="Quotations"
                description="AI-powered electrical quotation drafting, revision tracking, and branded PDF/Word document export will be available here."
              />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/customers"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <ComingSoonPage
                title="Customers"
                description="Manage contracting clients, billing contacts, and job site records scoped to your active company."
              />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/products"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <ComingSoonPage
                title="Products & Materials"
                description="Maintain company-specific electrical work items, material pricing, and historical labor rates."
              />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/account"
        element={
          <ProtectedRoute>
            <AccountPage />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <TenantProvider>
          <AppRoutes />
        </TenantProvider>
      </AuthProvider>
    </BrowserRouter>
  )
}

export default App
