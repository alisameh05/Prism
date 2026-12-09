'use client'

// Adapted from Motion Primitives Text Shimmer (MIT) — https://motion-primitives.com/docs/text-shimmer
// Loading text only. Colors come from Prism tokens; under reduced motion the label is static.
import React, { useMemo } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'

export type TextShimmerProps = {
  children: string
  as?: 'p' | 'span' | 'div'
  className?: string
  duration?: number
  spread?: number
}

function TextShimmerComponent({ children, as = 'span', className, duration = 1.6, spread = 2 }: TextShimmerProps) {
  const reduce = useReducedMotion()
  const dynamicSpread = useMemo(() => children.length * spread, [children, spread])
  if (reduce) {
    const Static = as
    return <Static className={cn('prism-shimmer-static', className)}>{children}</Static>
  }
  const MotionComponent = motion[as]
  return (
    <MotionComponent
      className={cn('prism-shimmer', className)}
      initial={{ backgroundPosition: '100% center' }}
      animate={{ backgroundPosition: '0% center' }}
      transition={{ repeat: Infinity, duration, ease: 'linear' }}
      style={{ '--spread': `${dynamicSpread}px` } as React.CSSProperties}
    >
      {children}
    </MotionComponent>
  )
}

export const TextShimmer = React.memo(TextShimmerComponent)
