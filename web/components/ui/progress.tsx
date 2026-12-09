'use client'

// Adapted from coss ui Progress (MIT) — https://coss.com/ui/docs/components/progress
// Prism change: a 4px ink bar on surface-high. The width settles on the base token and only ever
// shows confirmed counts; under reduced motion the global stylesheet makes it jump.
import { Progress as ProgressPrimitive } from '@base-ui/react/progress'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Progress({ className, children, ...props }: ProgressPrimitive.Root.Props): React.ReactElement {
  return (
    <ProgressPrimitive.Root className={cn('prism-progress', className)} data-slot="progress" {...props}>
      {children ?? <ProgressTrack><ProgressIndicator /></ProgressTrack>}
    </ProgressPrimitive.Root>
  )
}

export function ProgressLabel({ className, ...props }: ProgressPrimitive.Label.Props): React.ReactElement {
  return <ProgressPrimitive.Label className={cn('prism-progress-label', className)} data-slot="progress-label" {...props} />
}

export function ProgressTrack({ className, ...props }: ProgressPrimitive.Track.Props): React.ReactElement {
  return <ProgressPrimitive.Track className={cn('prism-progress-track', className)} data-slot="progress-track" {...props} />
}

export function ProgressIndicator({ className, ...props }: ProgressPrimitive.Indicator.Props): React.ReactElement {
  return <ProgressPrimitive.Indicator className={cn('prism-progress-indicator', className)} data-slot="progress-indicator" {...props} />
}

export function ProgressValue({ className, ...props }: ProgressPrimitive.Value.Props): React.ReactElement {
  return <ProgressPrimitive.Value className={cn('prism-progress-value', className)} data-slot="progress-value" {...props} />
}
