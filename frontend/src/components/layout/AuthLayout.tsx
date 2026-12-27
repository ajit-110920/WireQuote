import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { BrandMark } from '@/components/ui/BrandMark'
import { Card } from '@/components/ui/Card'

export interface AuthLayoutProps {
  title: string
  subtitle: string
  children: ReactNode
  footer?: ReactNode
}

export function AuthLayout({
  title,
  subtitle,
  children,
  footer,
}: AuthLayoutProps) {
  const appName = import.meta.env.VITE_APP_NAME?.trim() || 'WireQuote'

  return (
    <div className="min-h-screen bg-[#F5F7FB] text-[#192943] flex flex-col justify-center px-4 py-10 sm:px-6">
      <div className="mx-auto w-full max-w-md space-y-6">
        <div className="text-center space-y-2">
          <Link
            to="/"
            className="inline-flex items-center gap-2.5 text-lg font-semibold tracking-tight text-[#192943]"
          >
            <BrandMark className="h-8 w-8" />
            <span>{appName}</span>
          </Link>
          <p className="text-xs font-medium uppercase tracking-wider text-[#566982]">
            Quotation Automation for Electrical Contractors
          </p>
        </div>

        <Card className="p-6 sm:p-8 space-y-6">
          <div className="space-y-1.5">
            <h1 className="text-xl font-semibold tracking-tight text-[#192943]">
              {title}
            </h1>
            <p className="text-sm text-[#566982]">{subtitle}</p>
          </div>

          {children}
        </Card>

        {footer && (
          <div className="text-center text-sm text-[#566982]">{footer}</div>
        )}
      </div>
    </div>
  )
}
