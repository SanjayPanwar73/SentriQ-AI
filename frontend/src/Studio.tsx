import type { ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'
import './intelligence.css'

export type Provider = { configured: boolean; provider: string; model: string | null }

export function StudioPanel({title, icon: Icon, action, children, className = ''}: {
  title: string
  icon?: LucideIcon
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return <section className={'panel studio-panel '+className}>
    <div className="studio-panel-head"><h2>{Icon && <Icon size={17} aria-hidden="true"/>}{title}</h2>{action}</div>
    {children}
  </section>
}

export function StudioEmpty({title, icon: Icon, children, action}: {
  title: string
  icon: LucideIcon
  children?: ReactNode
  action?: ReactNode
}) {
  return <div className="studio-empty">
    <span className="studio-empty-icon"><Icon size={21} aria-hidden="true"/></span>
    <h3>{title}</h3>
    {children && <p>{children}</p>}
    {action}
  </div>
}

export function ProviderStatus({provider}: {provider: Provider}) {
  return <span className={'studio-provider '+(provider.configured?'is-configured':'')} title={provider.configured?provider.model||provider.provider:undefined}>
    <i aria-hidden="true"/>{provider.configured ? provider.model || provider.provider : 'Contract mode'}
  </span>
}

export function StudioSkeleton({rows = 3}: {rows?: number}) {
  return <div className="studio-skeleton" role="status" aria-label="Loading content">{Array.from({length:rows}, (_, index)=><span key={index}/>)}</div>
}
