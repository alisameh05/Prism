'use client'

// Adapted from coss ui Badge (MIT) — https://coss.com/ui/docs/components/badge
// Restyled for Prism: status badges carry an icon plus a word, set in mono capitals.
import { mergeProps } from '@base-ui/react/merge-props'
import { useRender } from '@base-ui/react/use-render'
import { cva, type VariantProps } from 'class-variance-authority'
import type React from 'react'
import { cn } from '@/lib/utils'

export const badgeVariants = cva('prism-badge', {
  defaultVariants: { size: 'default', variant: 'neutral' },
  variants: {
    size: { default: '', sm: 'is-small', lg: 'is-large' },
    variant: {
      neutral: 'status-unknown',
      legitimate: 'status-legitimate',
      malicious: 'status-malicious',
      warning: 'status-warning',
      information: 'status-information',
      error: 'status-error',
      success: 'status-success',
      processing: 'status-processing',
      unknown: 'status-unknown',
      mock: 'status-mock',
      outline: 'is-outline',
    },
  },
})

export interface BadgeProps extends useRender.ComponentProps<'span'> {
  variant?: VariantProps<typeof badgeVariants>['variant']
  size?: VariantProps<typeof badgeVariants>['size']
}

export function Badge({ className, variant, size, render, ...props }: BadgeProps): React.ReactElement {
  const defaultProps = { className: cn(badgeVariants({ className, size, variant })), 'data-slot': 'badge' }
  return useRender({ defaultTagName: 'span', props: mergeProps<'span'>(defaultProps, props), render })
}
