'use client'

// Adapted from coss ui Pagination (MIT) — https://coss.com/ui/docs/components/pagination
// Prism change: Previous / Next are Prism Buttons (real <button>s, because paging re-queries
// the pinned snapshot in place rather than following a link).
import { ChevronLeftIcon, ChevronRightIcon } from 'lucide-react'
import type * as React from 'react'
import { Button, type ButtonProps } from '@/components/ui/button'
import { cn } from '@/lib/utils'

export function Pagination({ className, ...props }: React.ComponentProps<'nav'>): React.ReactElement {
  return <nav aria-label="Pagination" className={cn('prism-pagination', className)} data-slot="pagination" {...props} />
}

export function PaginationContent({ className, ...props }: React.ComponentProps<'ul'>): React.ReactElement {
  return <ul className={cn('prism-pagination-content', className)} data-slot="pagination-content" {...props} />
}

export function PaginationItem(props: React.ComponentProps<'li'>): React.ReactElement {
  return <li data-slot="pagination-item" {...props} />
}

export function PaginationPrevious(props: ButtonProps): React.ReactElement {
  return <Button variant="outline" size="sm" aria-label="Previous page" {...props}>
    <ChevronLeftIcon aria-hidden="true" />
    <span>Previous</span>
  </Button>
}

export function PaginationNext(props: ButtonProps): React.ReactElement {
  return <Button variant="outline" size="sm" aria-label="Next page" {...props}>
    <span>Next</span>
    <ChevronRightIcon aria-hidden="true" />
  </Button>
}
