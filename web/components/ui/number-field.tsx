'use client'

// Adapted from coss ui Number Field (MIT) — https://coss.com/ui/docs/components/number-field
// Prism change: control-border outline, 6px corners, mono tabular value, 44px steppers on touch.
// The scrub area is left out: the rate is set with the steppers or by typing.
import { NumberField as NumberFieldPrimitive } from '@base-ui/react/number-field'
import { MinusIcon, PlusIcon } from 'lucide-react'
import type React from 'react'
import { cn } from '@/lib/utils'

export function NumberField({ className, ...props }: NumberFieldPrimitive.Root.Props): React.ReactElement {
  return <NumberFieldPrimitive.Root className={cn('prism-number-field', className)} data-slot="number-field" {...props} />
}

export function NumberFieldGroup({ className, ...props }: NumberFieldPrimitive.Group.Props): React.ReactElement {
  return <NumberFieldPrimitive.Group className={cn('prism-number-field-group', className)} data-slot="number-field-group" {...props} />
}

export function NumberFieldDecrement({ className, ...props }: NumberFieldPrimitive.Decrement.Props): React.ReactElement {
  return (
    <NumberFieldPrimitive.Decrement className={cn('prism-number-field-step', className)} data-slot="number-field-decrement" {...props}>
      <MinusIcon aria-hidden="true" />
    </NumberFieldPrimitive.Decrement>
  )
}

export function NumberFieldIncrement({ className, ...props }: NumberFieldPrimitive.Increment.Props): React.ReactElement {
  return (
    <NumberFieldPrimitive.Increment className={cn('prism-number-field-step', className)} data-slot="number-field-increment" {...props}>
      <PlusIcon aria-hidden="true" />
    </NumberFieldPrimitive.Increment>
  )
}

export function NumberFieldInput({ className, ...props }: NumberFieldPrimitive.Input.Props): React.ReactElement {
  return <NumberFieldPrimitive.Input className={cn('prism-number-field-input', className)} data-slot="number-field-input" {...props} />
}
