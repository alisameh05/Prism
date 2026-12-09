// Adapted from coss ui Spinner (MIT) — https://coss.com/ui/docs/components/spinner
import { Loader2Icon } from 'lucide-react'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Spinner({ className, ...props }: React.ComponentProps<typeof Loader2Icon>): React.ReactElement {
  return <Loader2Icon aria-hidden="true" className={cn('prism-spinner', className)} {...props} />
}
