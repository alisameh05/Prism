import type { HTMLAttributes, ReactNode, TableHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

export function PrismCard({ className, ...props }: HTMLAttributes<HTMLElement>) {
  return <section className={cn('prism-card', className)} {...props} />
}

export function PrismCardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('prism-card-header', className)} {...props} />
}

export function PrismCardTitle({ className, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  return <h2 className={cn('prism-card-title', className)} {...props} />
}

export function PrismCardContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('prism-card-content', className)} {...props} />
}

export function PrismTable({ className, ...props }: TableHTMLAttributes<HTMLTableElement>) {
  return <table className={cn('prism-table', className)} {...props} />
}

export function PrismTabs({ children, label, className }: { children: ReactNode; label: string; className?: string }) {
  return <div
    className={cn('prism-tabs', className)}
    role="tablist"
    aria-label={label}
    onKeyDown={(event) => {
      const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
      const currentIndex = tabs.indexOf(document.activeElement as HTMLButtonElement)
      let nextIndex = -1
      if (event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % tabs.length
      if (event.key === 'ArrowLeft') nextIndex = (currentIndex - 1 + tabs.length) % tabs.length
      if (event.key === 'Home') nextIndex = 0
      if (event.key === 'End') nextIndex = tabs.length - 1
      if (nextIndex >= 0 && tabs.length) {
        event.preventDefault()
        tabs[nextIndex].focus()
      }
    }}
  >{children}</div>
}

export function PrismTab({ children, selected = false, ...props }: HTMLAttributes<HTMLButtonElement> & { selected?: boolean }) {
  return <button type="button" role="tab" aria-selected={selected} tabIndex={selected ? 0 : -1} className={cn('prism-tab', selected && 'is-selected')} {...props}>{children}</button>
}

export function PrismDialog({ children, className, ...props }: HTMLAttributes<HTMLDialogElement>) {
  return <dialog className={cn('prism-dialog', className)} {...props}>{children}</dialog>
}

export function PrismPanelHeading({ eyebrow, title, description }: { eyebrow?: string; title: string; description?: string }) {
  return <div className="prism-panel-heading">
    {eyebrow && <p className="eyebrow">{eyebrow}</p>}
    <h2 className="prism-card-title">{title}</h2>
    {description && <p className="prism-panel-description">{description}</p>}
  </div>
}
