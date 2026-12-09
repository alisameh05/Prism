'use client'

// Adapted from coss ui Alert Dialog (MIT) — https://coss.com/ui/docs/components/alert-dialog
// Prism change: flat 8px plate with the popover shadow, ink scrim without blur, and a 0.98 scale-in
// on the fast token. Under reduced motion the global stylesheet removes the transition.
import { AlertDialog as AlertDialogPrimitive } from '@base-ui/react/alert-dialog'
import type React from 'react'
import { cn } from '@/lib/utils'

export const AlertDialog: typeof AlertDialogPrimitive.Root = AlertDialogPrimitive.Root

export function AlertDialogPopup({ className, ...props }: AlertDialogPrimitive.Popup.Props): React.ReactElement {
  return (
    <AlertDialogPrimitive.Portal>
      <AlertDialogPrimitive.Backdrop className="prism-alert-backdrop" data-slot="alert-dialog-backdrop" />
      <AlertDialogPrimitive.Viewport className="prism-alert-viewport" data-slot="alert-dialog-viewport">
        <AlertDialogPrimitive.Popup className={cn('prism-alert-popup', className)} data-slot="alert-dialog-popup" {...props} />
      </AlertDialogPrimitive.Viewport>
    </AlertDialogPrimitive.Portal>
  )
}

export function AlertDialogTitle({ className, ...props }: AlertDialogPrimitive.Title.Props): React.ReactElement {
  return <AlertDialogPrimitive.Title className={cn('prism-alert-title', className)} data-slot="alert-dialog-title" {...props} />
}

export function AlertDialogDescription({ className, ...props }: AlertDialogPrimitive.Description.Props): React.ReactElement {
  return <AlertDialogPrimitive.Description className={cn('prism-alert-description', className)} data-slot="alert-dialog-description" {...props} />
}

export function AlertDialogFooter({ className, ...props }: React.ComponentProps<'div'>): React.ReactElement {
  return <div className={cn('prism-alert-footer', className)} data-slot="alert-dialog-footer" {...props} />
}

export function AlertDialogClose(props: AlertDialogPrimitive.Close.Props): React.ReactElement {
  return <AlertDialogPrimitive.Close data-slot="alert-dialog-close" {...props} />
}
