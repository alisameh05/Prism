'use client'

import { useId, type HTMLAttributes, type ReactNode, type TableHTMLAttributes } from 'react'
import { LayoutGroup, motion } from 'motion/react'
import { InView } from '@/components/motion-primitives/in-view'
import { prismSpring } from '@/lib/prism/motion'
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

/** A figure caption: states what the panel measures, its split, units and averaging. */
export function PrismFigureCaption({ figure, children, className }: { figure?: string; children: ReactNode; className?: string }) {
  return <p className={cn('prism-figure-caption', className)}>{figure && <span className="prism-figure-number">Fig. {figure}</span>}{children}</p>
}

/** Page-entrance wrapper: panels rise and fade in once, staggered by index. */
export function PrismReveal({ index = 0, className, children }: { index?: number; className?: string; children: ReactNode }) {
  return <InView index={index} className={className}>{children}</InView>
}

export function PrismTable({ className, ...props }: TableHTMLAttributes<HTMLTableElement>) {
  return <table className={cn('prism-table', className)} {...props} />
}

/** Tabs whose underline glides to the selected tab (after Animate UI's tabs, built on motion). */
export function PrismTabs({ children, label, className }: { children: ReactNode; label: string; className?: string }) {
  const group = useId()
  return <LayoutGroup id={group}>
    <div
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
  </LayoutGroup>
}

export function PrismTab({ children, selected = false, ...props }: HTMLAttributes<HTMLButtonElement> & { selected?: boolean }) {
  return <button type="button" role="tab" aria-selected={selected} tabIndex={selected ? 0 : -1} className={cn('prism-tab', selected && 'is-selected')} {...props}>
    {children}
    {selected && <motion.span layoutId="tab-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}
  </button>
}

export function PrismDialog({ children, className, ...props }: HTMLAttributes<HTMLDialogElement>) {
  return <dialog className={cn('prism-dialog', className)} {...props}>{children}</dialog>
}

export function PrismPanelHeading({ title, description }: { eyebrow?: string; title: string; description?: string }) {
  return <div className="prism-panel-heading">
    <h2 className="prism-card-title">{title}</h2>
    {description && <p className="prism-panel-description">{description}</p>}
  </div>
}
