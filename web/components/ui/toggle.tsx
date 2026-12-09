'use client'

// Adapted from coss ui Toggle (MIT) — https://coss.com/ui/docs/components/toggle
// Restyled for Prism: 6px corners, hairline border; pressed = selection surface with ink text.
import { Toggle as TogglePrimitive } from '@base-ui/react/toggle'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Toggle({ className, ...props }: TogglePrimitive.Props): React.ReactElement {
  return <TogglePrimitive className={cn('prism-toggle', className)} data-slot="toggle" {...props} />
}
