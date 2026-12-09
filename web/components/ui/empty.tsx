// Adapted from coss ui Empty (MIT) — https://coss.com/ui/docs/components/empty
import type React from 'react'
import { cn } from '@/lib/utils'

export function Empty({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div className={cn('prism-empty', className)} data-slot="empty" {...props} />
}

export function EmptyHeader({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div className={cn('prism-empty-header', className)} data-slot="empty-header" {...props} />
}

export function EmptyMedia({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div className={cn('prism-empty-media', className)} data-slot="empty-media" {...props} />
}

export function EmptyTitle({ className, ...props }: React.ComponentProps<'h2'>): React.ReactElement {
  return <h2 className={cn('prism-empty-title', className)} data-slot="empty-title" {...props} />
}

export function EmptyDescription({ className, ...props }: React.ComponentProps<'p'>): React.ReactElement {
  return <p className={cn('prism-empty-description', className)} data-slot="empty-description" {...props} />
}

export function EmptyContent({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div className={cn('prism-empty-content', className)} data-slot="empty-content" {...props} />
}
