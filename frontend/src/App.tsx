import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CompanyRequiredRoute } from '@/components/auth/CompanyRequiredRoute'
import { ProtectedRoute } from '@/components/auth/ProtectedRoute'
import { PublicOnlyRoute } from '@/components/auth/PublicOnlyRoute'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import { AccountPage } from '@/pages/AccountPage'
import { AuthCallbackPage } from '@/pages/AuthCallbackPage'
import { CompanySettingsPage } from '@/pages/CompanySettingsPage'
import { CustomersPage } from '@/pages/CustomersPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { DocumentTemplatesPage } from '@/pages/DocumentTemplatesPage'
import { ForgotPasswordPage } from '@/pages/ForgotPasswordPage'
import { HealthStatusPage } from '@/pages/HealthStatusPage'
import { LoginPage } from '@/pages/LoginPage'
import { OnboardingPage } from '@/pages/OnboardingPage'
import { ProductsPage } from '@/pages/ProductsPage'
import { QuotationEditorPage } from '@/pages/QuotationEditorPage'
import { QuotationsPage } from '@/pages/QuotationsPage'
import { RegisterPage } from '@/pages/RegisterPage'
import { ResetPasswordPage } from '@/pages/ResetPasswordPage'
import { ServicesPage } from '@/pages/ServicesPage'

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
        path="/settings/document-templates"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <DocumentTemplatesPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/quotations"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <QuotationsPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/quotations/new"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <QuotationEditorPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/quotations/:quotationId"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <QuotationEditorPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/customers"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <CustomersPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/products"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <ProductsPage />
            </CompanyRequiredRoute>
          </ProtectedRoute>
        }
      />
      <Route
        path="/services"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <ServicesPage />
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
