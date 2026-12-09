'use client'

// Adapted from coss ui Tooltip (MIT) — https://coss.com/ui/docs/components/tooltip
import { Tooltip as TooltipPrimitive } from '@base-ui/react/tooltip'
import type React from 'react'
import { cn } from '@/lib/utils'

export const TooltipProvider: typeof TooltipPrimitive.Provider = TooltipPrimitive.Provider
export const Tooltip: typeof TooltipPrimitive.Root = TooltipPrimitive.Root

export function TooltipTrigger(props: TooltipPrimitive.Trigger.Props): React.ReactElement {
  return <TooltipPrimitive.Trigger data-slot="tooltip-trigger" {...props} />
}

export function TooltipPopup({
  className,
  align = 'center',
  sideOffset = 8,
  side = 'right',
  children,
  ...props
}: TooltipPrimitive.Popup.Props & {
  align?: TooltipPrimitive.Positioner.Props['align']
  side?: TooltipPrimitive.Positioner.Props['side']
  sideOffset?: TooltipPrimitive.Positioner.Props['sideOffset']
}): React.ReactElement {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Positioner align={align} className="z-50" data-slot="tooltip-positioner" side={side} sideOffset={sideOffset}>
        <TooltipPrimitive.Popup className={cn('prism-tooltip', className)} data-slot="tooltip-popup" {...props}>
          {children}
        </TooltipPrimitive.Popup>
      </TooltipPrimitive.Positioner>
    </TooltipPrimitive.Portal>
  )
}

export { TooltipPopup as TooltipContent }
