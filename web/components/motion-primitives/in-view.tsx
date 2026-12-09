'use client'

// Adapted from Motion Primitives In View (MIT) — https://motion-primitives.com/docs/in-view
// Prism default: panels rise 8px and fade in once, staggered by their index.
import { type ReactNode, useRef } from 'react'
import { motion, useInView, type Transition, type UseInViewOptions, type Variant } from 'motion/react'
import { prismDuration, prismEase, prismEntrance } from '@/lib/prism/motion'

export type InViewProps = {
  children: ReactNode
  variants?: { hidden: Variant; visible: Variant }
  transition?: Transition
  viewOptions?: UseInViewOptions
  index?: number
  className?: string
  as?: 'div' | 'section' | 'article' | 'li'
}

export function InView({ children, variants = prismEntrance, transition, viewOptions, index = 0, className, as = 'div' }: InViewProps) {
  const ref = useRef(null)
  const isInView = useInView(ref, { once: true, ...viewOptions })
  const MotionComponent = motion[as]
  return (
    <MotionComponent
      ref={ref}
      className={className}
      initial="hidden"
      animate={isInView ? 'visible' : 'hidden'}
      variants={variants}
      transition={transition ?? { duration: prismDuration.entrance, ease: prismEase.out, delay: index * prismDuration.stagger }}
    >
      {children}
    </MotionComponent>
  )
}
