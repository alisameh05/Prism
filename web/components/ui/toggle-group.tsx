'use client'

// Adapted from coss ui Toggle Group (MIT) — https://coss.com/ui/docs/components/toggle-group
// Prism change: one segmented control with joined edges; arrow keys move between items.
import { ToggleGroup as ToggleGroupPrimitive } from '@base-ui/react/toggle-group'
import type { Toggle as TogglePrimitive } from '@base-ui/react/toggle'
import type React from 'react'
import { Toggle } from '@/components/ui/toggle'
import { cn } from '@/lib/utils'

export function ToggleGroup({ className, ...props }: ToggleGroupPrimitive.Props): React.ReactElement {
  return <ToggleGroupPrimitive className={cn('prism-toggle-group', className)} data-slot="toggle-group" {...props} />
}

export function ToggleGroupItem({ className, ...props }: TogglePrimitive.Props): React.ReactElement {
  return <Toggle className={cn('prism-toggle-group-item', className)} {...props} />
}
