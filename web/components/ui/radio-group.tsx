'use client'

// Adapted from coss ui Radio Group (MIT) — https://coss.com/ui/docs/components/radio-group
// Prism change: the group is styled by its caller (the Testing Lab model cards), and the radio
// indicator is ink, never a brand hue (The Ink Rule).
import { Radio as RadioPrimitive } from '@base-ui/react/radio'
import { RadioGroup as RadioGroupPrimitive } from '@base-ui/react/radio-group'
import type React from 'react'
import { cn } from '@/lib/utils'

export function RadioGroup({ className, ...props }: RadioGroupPrimitive.Props): React.ReactElement {
  return <RadioGroupPrimitive className={cn('prism-radio-group', className)} data-slot="radio-group" {...props} />
}

export function Radio({ className, ...props }: RadioPrimitive.Root.Props): React.ReactElement {
  return (
    <RadioPrimitive.Root className={cn('prism-radio', className)} data-slot="radio" {...props}>
      <RadioPrimitive.Indicator className="prism-radio-indicator" data-slot="radio-indicator" />
    </RadioPrimitive.Root>
  )
}

export { RadioGroupPrimitive, RadioPrimitive }
