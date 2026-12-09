'use client'

// Adapted from coss ui Popover (MIT) — https://coss.com/ui/docs/components/popover
// Restyled for Prism: surface-raised plate, hairline border, popover shadow, 8px corners,
// scales in from 0.98 (instant under reduced motion through the global rule).
import { Popover as PopoverPrimitive } from '@base-ui/react/popover'
import type React from 'react'
import { cn } from '@/lib/utils'

export const Popover: typeof PopoverPrimitive.Root = PopoverPrimitive.Root

export function PopoverTrigger(props: PopoverPrimitive.Trigger.Props): React.ReactElement {
  return <PopoverPrimitive.Trigger data-slot="popover-trigger" {...props} />
}

export function PopoverPopup({
  children,
  className,
  side = 'bottom',
  align = 'end',
  sideOffset = 6,
  ...props
}: PopoverPrimitive.Popup.Props & {
  side?: PopoverPrimitive.Positioner.Props['side']
  align?: PopoverPrimitive.Positioner.Props['align']
  sideOffset?: PopoverPrimitive.Positioner.Props['sideOffset']
}): React.ReactElement {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Positioner align={align} side={side} sideOffset={sideOffset} className="z-50" data-slot="popover-positioner">
        <PopoverPrimitive.Popup className={cn('prism-popover', className)} data-slot="popover-popup" {...props}>
          {children}
        </PopoverPrimitive.Popup>
      </PopoverPrimitive.Positioner>
    </PopoverPrimitive.Portal>
  )
}

export function PopoverTitle({ className, ...props }: PopoverPrimitive.Title.Props): React.ReactElement {
  return <PopoverPrimitive.Title className={cn('prism-popover-title', className)} data-slot="popover-title" {...props} />
}

export function PopoverDescription({ className, ...props }: PopoverPrimitive.Description.Props): React.ReactElement {
  return <PopoverPrimitive.Description className={cn('prism-popover-description', className)} data-slot="popover-description" {...props} />
}

export function PopoverClose(props: PopoverPrimitive.Close.Props): React.ReactElement {
  return <PopoverPrimitive.Close data-slot="popover-close" {...props} />
}
