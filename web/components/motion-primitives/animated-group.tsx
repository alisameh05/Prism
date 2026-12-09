'use client'

// Adapted from Motion Primitives Animated Group (MIT) — https://motion-primitives.com/docs/animated-group
// Prism change: one preset only, the system's arrival (6px rise + fade on the ease-out token), with a
// stagger set by the caller. Children are revealed when their data has arrived, never on a timer.
// MotionConfig reducedMotion="user" drops the rise; the fade still lands in one frame.
import React, { type ReactNode } from 'react'
import { motion, type Variants } from 'motion/react'
import { prismDuration, prismEase } from '@/lib/prism/motion'

const item: Variants = {
  hidden: { opacity: 0, y: 6 },
  visible: { opacity: 1, y: 0, transition: { duration: prismDuration.entrance, ease: prismEase.out } },
}

export function AnimatedGroup({ children, className, stagger = 0.09, delay = 0 }: {
  children: ReactNode
  className?: string
  /** Seconds between consecutive children. */
  stagger?: number
  delay?: number
}) {
  const container: Variants = { hidden: {}, visible: { transition: { staggerChildren: stagger, delayChildren: delay } } }
  return (
    <motion.div className={className} initial="hidden" animate="visible" variants={container}>
      {React.Children.map(children, (child, index) => child && <motion.div key={index} variants={item}>{child}</motion.div>)}
    </motion.div>
  )
}
