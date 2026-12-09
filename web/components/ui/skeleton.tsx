// Adapted from coss ui Skeleton (MIT) — https://coss.com/ui/docs/components/skeleton
import type React from 'react'
import { cn } from '@/lib/utils'

export function Skeleton({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div aria-hidden="true" className={cn('prism-skeleton', className)} data-slot="skeleton" {...props} />
}
