'use client'

// Adapted from coss ui Button (MIT) — https://coss.com/ui/docs/components/button
// Restyled for Prism: flat ink primary, hairline secondary, 6px corners, 44px touch targets.
import { mergeProps } from '@base-ui/react/merge-props'
import { useRender } from '@base-ui/react/use-render'
import { cva, type VariantProps } from 'class-variance-authority'
import type * as React from 'react'
import { cn } from '@/lib/utils'
import { Spinner } from '@/components/ui/spinner'

export const buttonVariants = cva(
  "prism-button relative inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-[6px] border font-medium text-[14px] select-none pointer-coarse:after:absolute pointer-coarse:after:size-full pointer-coarse:after:min-h-11 pointer-coarse:after:min-w-11 disabled:pointer-events-none disabled:border-transparent disabled:bg-[var(--prism-color-surface-high)] disabled:text-[var(--prism-color-action-disabled-fg)] data-loading:select-none data-loading:text-transparent [&_svg:not([class*='size-'])]:size-4 [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    defaultVariants: { size: 'default', variant: 'default' },
    variants: {
      size: {
        default: 'h-9 px-3.5',
        xs: 'h-7 gap-1 px-2 text-[12px]',
        sm: 'h-8 gap-1.5 px-2.5 text-[13px]',
        lg: 'h-10 px-4',
        icon: 'size-9',
        'icon-xs': 'size-7',
        'icon-sm': 'size-8',
        'icon-lg': 'size-10',
      },
      variant: {
        default: 'border-[var(--prism-color-ink)] bg-[var(--prism-color-ink)] text-[var(--prism-color-canvas)] hover:bg-[var(--prism-color-action-ink-hover)] active:bg-[var(--prism-color-action-ink-pressed)] *:data-[slot=button-loading-indicator]:text-[var(--prism-color-canvas)]',
        secondary: 'border-[var(--prism-color-hairline-strong)] bg-[var(--prism-color-surface)] text-[var(--prism-color-ink)] hover:bg-[var(--prism-color-surface-high)] active:bg-[var(--prism-color-selection-surface)]',
        outline: 'border-[var(--prism-color-control-border)] bg-transparent text-[var(--prism-color-ink)] hover:bg-[var(--prism-color-surface-high)] active:bg-[var(--prism-color-selection-surface)]',
        ghost: 'border-transparent bg-transparent text-[var(--prism-color-body)] hover:bg-[var(--prism-color-surface-high)] hover:text-[var(--prism-color-ink)] aria-expanded:bg-[var(--prism-color-surface-high)]',
        destructive: 'border-[var(--prism-color-status-malicious)] bg-[var(--prism-color-status-malicious)] text-[var(--prism-color-on-status)] hover:opacity-90',
        'destructive-outline': 'border-[var(--prism-color-hairline-strong)] bg-transparent text-[var(--prism-color-status-malicious)] hover:bg-[var(--prism-color-status-malicious-bg)]',
        link: 'h-auto border-transparent px-0 text-[var(--prism-color-ink)] underline decoration-[var(--prism-color-hairline-bright)] underline-offset-4 hover:decoration-[var(--prism-color-ink)]',
      },
    },
  },
)

export interface ButtonProps extends useRender.ComponentProps<'button'> {
  variant?: VariantProps<typeof buttonVariants>['variant']
  size?: VariantProps<typeof buttonVariants>['size']
  loading?: boolean
}

export function Button({ className, variant, size, render, children, loading = false, disabled: disabledProp, ...props }: ButtonProps): React.ReactElement {
  const isDisabled = Boolean(loading || disabledProp)
  const defaultProps = {
    children: <>
      {children}
      {loading && <Spinner className="pointer-events-none absolute" data-slot="button-loading-indicator" />}
    </>,
    className: cn(buttonVariants({ className, size, variant })),
    'aria-disabled': loading || undefined,
    'data-loading': loading ? '' : undefined,
    'data-slot': 'button',
    disabled: isDisabled,
    type: render ? undefined : ('button' as const),
  }
  return useRender({ defaultTagName: 'button', props: mergeProps<'button'>(defaultProps, props), render })
}
