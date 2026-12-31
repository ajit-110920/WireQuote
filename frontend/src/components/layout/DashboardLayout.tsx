import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { BrandMark } from '@/components/ui/BrandMark'
import { Button } from '@/components/ui/Button'
import { useAuth } from '@/context/auth-context'
import { useTenant } from '@/context/tenant-context'
import { confirmLeaveIfDirty, registerDirtyGuard } from '@/lib/dirtyNavGuard'

interface NavItem {
  to: string
  label: string
  comingSoon?: boolean
  shortLabel: string
}

const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', label: 'Dashboard', shortLabel: 'D' },
  { to: '/assistant', label: 'AI Assistant', shortLabel: 'A' },
  { to: '/quotations', label: 'Quotations', shortLabel: 'Q' },
  { to: '/customers', label: 'Customers', shortLabel: 'C' },
  {
    to: '/products',
    label: 'Products & Materials',
    shortLabel: 'P',
  },
  {
    to: '/services',
    label: 'Labour & Services',
    shortLabel: 'L',
  },
  {
    to: '/knowledge-base',
    label: 'Knowledge Base',
    shortLabel: 'K',
  },
  {
    to: '/settings/document-templates',
    label: 'Document Templates',
    shortLabel: 'T',
  },
  { to: '/settings/company', label: 'Company Settings', shortLabel: 'S' },
]

function CompanyAvatar({
  name,
  logoUrl,
}: {
  name: string
  logoUrl: string | null
}) {
  if (logoUrl) {
    return (
      <img
        src={logoUrl}
        alt={`${name} logo`}
        className="h-9 w-9 rounded-lg border border-slate-200 bg-white object-contain p-0.5 shrink-0"
      />
    )
  }

  const initial = name.trim().charAt(0).toUpperCase() || 'W'
  return (
    <span
      aria-hidden="true"
      className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-sm font-semibold text-amber-900 border border-amber-200"
    >
      {initial}
    </span>
  )
}

export function DashboardLayout({ children }: { children: ReactNode }) {
  const appName = import.meta.env.VITE_APP_NAME?.trim() || 'WireQuote'
  const { user, backendAuth, signOut } = useAuth()
  const {
    memberships,
    activeCompanyId,
    activeMembership,
    activeCompany,
    activeRole,
    logoUrl,
    selectCompany,
  } = useTenant()
  const navigate = useNavigate()

  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const mobileMenuBtnRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (!mobileOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMobileOpen(false)
        mobileMenuBtnRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [mobileOpen])

  const displayCompanyName =
    activeCompany?.name ?? activeMembership?.company?.name ?? 'Workspace'
  const displayUserName =
    backendAuth?.profile?.full_name || user?.email || 'Authenticated User'

  const handleSignOut = async () => {
    // Never block a required sign-out to preserve an unsaved draft
    registerDirtyGuard(null)
    setSigningOut(true)
    try {
      await signOut()
      navigate('/login', { replace: true })
    } finally {
      setSigningOut(false)
    }
  }

  const renderSidebarContent = (isCompact: boolean) => (
    <div className="flex h-full flex-col justify-between">
      <div className="space-y-5">
        <div className="flex items-center justify-between gap-2 px-3 pt-4">
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-2.5 font-semibold tracking-tight text-slate-900"
          >
            <BrandMark />
            {!isCompact && <span>{appName}</span>}
          </Link>

          <button
            type="button"
            aria-label={isCompact ? 'Expand sidebar' : 'Collapse sidebar'}
            onClick={() => setCollapsed((prev) => !prev)}
            className="hidden lg:inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 text-xs text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            {isCompact ? '>' : '<'}
          </button>
        </div>

        {/* Active Tenant / Company Block */}
        <div className="px-3">
          <div
            className={`rounded-lg border border-slate-200 bg-slate-50 p-2.5 ${
              isCompact ? 'flex justify-center' : 'space-y-2.5'
            }`}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              <CompanyAvatar name={displayCompanyName} logoUrl={logoUrl} />
              {!isCompact && (
                <div className="min-w-0 flex-1">
                  <p
                    data-testid="sidebar-company-name"
                    className="truncate text-sm font-semibold text-slate-900"
                  >
                    {displayCompanyName}
                  </p>
                  <p className="text-xs capitalize text-slate-500">
                    {activeRole ?? 'member'}
                  </p>
                </div>
              )}
            </div>

            {!isCompact && memberships.length > 1 && (
              <div>
                <label
                  htmlFor="company-switcher"
                  className="block text-[11px] font-medium uppercase tracking-wider text-slate-500 mb-1"
                >
                  Switch company
                </label>
                <select
                  id="company-switcher"
                  aria-label="Switch company"
                  value={activeCompanyId ?? ''}
                  onChange={(e) => selectCompany(e.target.value)}
                  className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-900"
                >
                  {memberships.map((membership) => (
                    <option
                      key={membership.company_id}
                      value={membership.company_id}
                    >
                      {membership.company?.name ?? membership.company_id} (
                      {membership.role})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </div>

        {/* Primary Workspace Navigation */}
        <nav aria-label="Workspace navigation" className="px-2 space-y-1">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={(e) => {
                if (!confirmLeaveIfDirty()) {
                  e.preventDefault()
                  return
                }
                setMobileOpen(false)
              }}
              className={({ isActive }) =>
                `flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-[#EAF1FF] text-[#225BDC]'
                    : 'text-[#566982] hover:bg-[#F5F7FB] hover:text-[#192943]'
                }`
              }
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <span
                  aria-hidden="true"
                  className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-[11px] font-semibold bg-[#F5F7FB] text-current border border-[#DFE6EF]"
                >
                  {item.shortLabel}
                </span>
                {!isCompact && <span className="truncate">{item.label}</span>}
              </span>

              {!isCompact && item.comingSoon && (
                <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                  Soon
                </span>
              )}
            </NavLink>
          ))}
        </nav>
      </div>

      {/* Footer user & session controls */}
      <div className="border-t border-slate-200 p-3 space-y-3">
        {!isCompact && (
          <div className="space-y-1">
            <p className="truncate text-xs font-medium text-slate-900">
              {displayUserName}
            </p>
            <p className="truncate text-xs text-slate-500">{user?.email}</p>
          </div>
        )}

        <div
          className={`flex gap-2 ${
            isCompact ? 'flex-col items-center' : 'flex-wrap items-center'
          }`}
        >
          {!isCompact && (
            <>
              <Link
                to="/onboarding"
                className="text-xs font-medium text-slate-600 hover:text-slate-900"
              >
                + New company
              </Link>
              <span className="text-slate-300">•</span>
              <Link
                to="/account"
                className="text-xs font-medium text-slate-600 hover:text-slate-900"
              >
                Account
              </Link>
              <span className="text-slate-300">•</span>
              <Link
                to="/health"
                className="text-xs font-medium text-slate-600 hover:text-slate-900"
              >
                Health
              </Link>
            </>
          )}
        </div>

        <Button
          variant="outline"
          size="sm"
          className="w-full"
          loading={signingOut}
          onClick={() => void handleSignOut()}
        >
          {isCompact ? 'Exit' : 'Sign out'}
        </Button>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen bg-[#F5F7FB] text-[#192943] flex">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden lg:flex lg:flex-col lg:shrink-0 border-r border-[#DFE6EF] bg-white transition-all duration-200 ${
          collapsed ? 'lg:w-20' : 'lg:w-68'
        }`}
      >
        {renderSidebarContent(collapsed)}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-50 flex w-72 max-w-[85vw] flex-col bg-white shadow-xl">
            {renderSidebarContent(false)}
          </aside>
        </div>
      )}

      {/* Main Content */}
      <div className="flex flex-1 flex-col min-w-0">
        <header className="flex items-center justify-between gap-4 border-b border-slate-200 bg-white px-4 py-3 lg:hidden">
          <div className="flex items-center gap-3 min-w-0">
            <button
              ref={mobileMenuBtnRef}
              type="button"
              aria-label="Open navigation menu"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
              className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-[#CBD5E1] text-[#192943] hover:bg-[#F5F7FB] cursor-pointer"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-5 w-5" aria-hidden="true">
                <path d="M4 6h16M4 12h16M4 18h16" strokeLinecap="round" />
              </svg>
            </button>
            <span className="truncate font-semibold text-sm text-[#192943]">
              {displayCompanyName}
            </span>
          </div>

          <Button
            variant="outline"
            size="sm"
            loading={signingOut}
            onClick={() => void handleSignOut()}
          >
            Sign out
          </Button>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8">
          <div className="mx-auto max-w-7xl">{children}</div>
        </main>
      </div>
    </div>
  )
}
