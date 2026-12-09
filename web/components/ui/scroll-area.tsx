'use client'

// Adapted from coss ui Scroll Area (MIT) — https://coss.com/ui/docs/components/scroll-area
// Prism change: thin hairline-bright thumb; the viewport is keyboard-focusable so arrow keys
// scroll long request evidence, with the ink focus ring.
import { ScrollArea as ScrollAreaPrimitive } from '@base-ui/react/scroll-area'
import type React from 'react'
import { cn } from '@/lib/utils'

export function ScrollArea({
  className,
  viewportClassName,
  viewportLabel,
  children,
  ...props
}: ScrollAreaPrimitive.Root.Props & { viewportClassName?: string; viewportLabel?: string }): React.ReactElement {
  return (
    <ScrollAreaPrimitive.Root className={cn('prism-scroll-area', className)} {...props}>
      <ScrollAreaPrimitive.Viewport
        className={cn('prism-scroll-viewport', viewportClassName)}
        data-slot="scroll-area-viewport"
        tabIndex={0}
        aria-label={viewportLabel}
        role={viewportLabel ? 'region' : undefined}
      >
        <ScrollAreaPrimitive.Content data-slot="scroll-area-content" style={{ minWidth: 0 }}>
          {children}
        </ScrollAreaPrimitive.Content>
      </ScrollAreaPrimitive.Viewport>
      <ScrollBar orientation="vertical" />
      <ScrollBar orientation="horizontal" />
      <ScrollAreaPrimitive.Corner data-slot="scroll-area-corner" />
    </ScrollAreaPrimitive.Root>
  )
}

export function ScrollBar({ className, orientation = 'vertical', ...props }: ScrollAreaPrimitive.Scrollbar.Props): React.ReactElement {
  return (
    <ScrollAreaPrimitive.Scrollbar className={cn('prism-scrollbar', className)} data-slot="scroll-area-scrollbar" orientation={orientation} {...props}>
      <ScrollAreaPrimitive.Thumb className="prism-scrollbar-thumb" data-slot="scroll-area-thumb" />
    </ScrollAreaPrimitive.Scrollbar>
  )
}
