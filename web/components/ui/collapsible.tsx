'use client'

// Adapted from coss ui Collapsible (MIT) — https://coss.com/ui/docs/components/collapsible
// Base UI collapsible; the panel height follows --collapsible-panel-height in CSS.
import { Collapsible as CollapsiblePrimitive } from '@base-ui/react/collapsible'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Collapsible(props: CollapsiblePrimitive.Root.Props): React.ReactElement {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...props} />
}

export function CollapsibleTrigger({ className, ...props }: CollapsiblePrimitive.Trigger.Props): React.ReactElement {
  return <CollapsiblePrimitive.Trigger className={cn('prism-collapsible-trigger', className)} data-slot="collapsible-trigger" {...props} />
}

export function CollapsiblePanel({ className, ...props }: CollapsiblePrimitive.Panel.Props): React.ReactElement {
  return <CollapsiblePrimitive.Panel className={cn('prism-collapsible-panel', className)} data-slot="collapsible-panel" {...props} />
}
