'use client'

// Adapted from coss ui Select (MIT) — https://coss.com/ui/docs/components/select
import { Select as SelectPrimitive } from '@base-ui/react/select'
import { ChevronsUpDownIcon } from 'lucide-react'
import type * as React from 'react'
import { cn } from '@/lib/utils'

export const Select: typeof SelectPrimitive.Root = SelectPrimitive.Root

export function SelectTrigger({ className, children, ...props }: SelectPrimitive.Trigger.Props): React.ReactElement {
  return (
    <SelectPrimitive.Trigger className={cn('prism-select-trigger', className)} data-slot="select-trigger" {...props}>
      {children}
      <SelectPrimitive.Icon className="prism-select-icon" data-slot="select-icon">
        <ChevronsUpDownIcon aria-hidden="true" />
      </SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
  )
}

export function SelectValue({ className, ...props }: SelectPrimitive.Value.Props): React.ReactElement {
  return <SelectPrimitive.Value className={cn('prism-select-value', className)} data-slot="select-value" {...props} />
}

export function SelectPopup({
  className,
  children,
  side = 'bottom',
  sideOffset = 6,
  align = 'end',
  alignItemWithTrigger = false,
  ...props
}: SelectPrimitive.Popup.Props & {
  side?: SelectPrimitive.Positioner.Props['side']
  sideOffset?: SelectPrimitive.Positioner.Props['sideOffset']
  align?: SelectPrimitive.Positioner.Props['align']
  alignItemWithTrigger?: SelectPrimitive.Positioner.Props['alignItemWithTrigger']
}): React.ReactElement {
  return (
    <SelectPrimitive.Portal>
      <SelectPrimitive.Positioner align={align} alignItemWithTrigger={alignItemWithTrigger} className="z-50 select-none" data-slot="select-positioner" side={side} sideOffset={sideOffset}>
        <SelectPrimitive.Popup className={cn('prism-select-popup', className)} data-slot="select-popup" {...props}>
          <SelectPrimitive.List className="prism-select-list" data-slot="select-list">{children}</SelectPrimitive.List>
        </SelectPrimitive.Popup>
      </SelectPrimitive.Positioner>
    </SelectPrimitive.Portal>
  )
}

export function SelectItem({ className, children, ...props }: SelectPrimitive.Item.Props): React.ReactElement {
  return (
    <SelectPrimitive.Item className={cn('prism-select-item', className)} data-slot="select-item" {...props}>
      <SelectPrimitive.ItemIndicator className="prism-select-check">
        <svg aria-hidden="true" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24">
          <path d="M5.252 12.7 10.2 18.63 18.748 5.37" />
        </svg>
      </SelectPrimitive.ItemIndicator>
      <SelectPrimitive.ItemText className="prism-select-item-text">{children}</SelectPrimitive.ItemText>
    </SelectPrimitive.Item>
  )
}

export { SelectPrimitive, SelectPopup as SelectContent }
