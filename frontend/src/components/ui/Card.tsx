import type { ReactNode } from 'react'

export interface CardProps {
  children: ReactNode
  className?: string
}

export function Card({ children, className = '' }: CardProps) {
  return (
    <section
      className={`rounded-xl border border-[#DFE6EF] bg-white shadow-[0_1px_2px_rgba(25,41,67,0.04)] ${className}`.trim()}
    >
      {children}
    </section>
  )
}
