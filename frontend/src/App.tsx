import { Suspense, lazy } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CompanyRequiredRoute } from '@/components/auth/CompanyRequiredRoute'
import { ProtectedRoute } from '@/components/auth/ProtectedRoute'
import { PublicOnlyRoute } from '@/components/auth/PublicOnlyRoute'
import { AuthProvider } from '@/context/AuthContext'
import { TenantProvider } from '@/context/TenantContext'
import { HealthStatusPage } from '@/pages/HealthStatusPage'

const AccountPage = lazy(() =>
  import('@/pages/AccountPage').then((m) => ({ default: m.AccountPage })),
)
const AssistantPage = lazy(() =>
  import('@/pages/AssistantPage').then((m) => ({ default: m.AssistantPage })),
)
const AuthCallbackPage = lazy(() =>
  import('@/pages/AuthCallbackPage').then((m) => ({ default: m.AuthCallbackPage })),
)
const CompanySettingsPage = lazy(() =>
  import('@/pages/CompanySettingsPage').then((m) => ({ default: m.CompanySettingsPage })),
)
const CustomersPage = lazy(() =>
  import('@/pages/CustomersPage').then((m) => ({ default: m.CustomersPage })),
)
const DashboardPage = lazy(() =>
  import('@/pages/DashboardPage').then((m) => ({ default: m.DashboardPage })),
)
const DocumentTemplatesPage = lazy(() =>
  import('@/pages/DocumentTemplatesPage').then((m) => ({
    default: m.DocumentTemplatesPage,
  })),
)
const ForgotPasswordPage = lazy(() =>
  import('@/pages/ForgotPasswordPage').then((m) => ({ default: m.ForgotPasswordPage })),
)
const KnowledgeBasePage = lazy(() =>
  import('@/pages/KnowledgeBasePage').then((m) => ({ default: m.KnowledgeBasePage })),
)
const NLQuotationBuilderPage = lazy(() =>
  import('@/pages/NLQuotationBuilderPage').then((m) => ({
    default: m.NLQuotationBuilderPage,
  })),
)
const LoginPage = lazy(() =>
  import('@/pages/LoginPage').then((m) => ({ default: m.LoginPage })),
)
const OnboardingPage = lazy(() =>
  import('@/pages/OnboardingPage').then((m) => ({ default: m.OnboardingPage })),
)
const ProductsPage = lazy(() =>
  import('@/pages/ProductsPage').then((m) => ({ default: m.ProductsPage })),
)
const QuotationEditorPage = lazy(() =>
  import('@/pages/QuotationEditorPage').then((m) => ({ default: m.QuotationEditorPage })),
)
const QuotationsPage = lazy(() =>
  import('@/pages/QuotationsPage').then((m) => ({ default: m.QuotationsPage })),
)
const RegisterPage = lazy(() =>
  import('@/pages/RegisterPage').then((m) => ({ default: m.RegisterPage })),
)
const ResetPasswordPage = lazy(() =>
  import('@/pages/ResetPasswordPage').then((m) => ({ default: m.ResetPasswordPage })),
)
const ServicesPage = lazy(() =>
  import('@/pages/ServicesPage').then((m) => ({ default: m.ServicesPage })),
)

export function AppRoutes() {
  return (
    <Suspense
      fallback={
        <div
          className="min-h-screen flex flex-col items-center justify-center gap-3 bg-[#F5F7FB] text-sm text-[#566982]"
          role="status"
          aria-live="polite"
        >
          <span
            aria-hidden="true"
            className="h-6 w-6 animate-spin rounded-full border-2 border-[#225BDC] border-t-transparent"
          />
          <span>Loading workspace...</span>
        </div>
      }
    >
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
        path="/assistant"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <AssistantPage />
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
        path="/quotations/ai"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <NLQuotationBuilderPage />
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
        path="/knowledge-base"
        element={
          <ProtectedRoute>
            <CompanyRequiredRoute>
              <KnowledgeBasePage />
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
    </Suspense>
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
