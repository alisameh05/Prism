'use client'

// Adapted from Magic UI Animated List (MIT) — https://magicui.design/docs/components/animated-list
// Prism change: rows arrive when the data arrives. The original reveals children on a timer, which
// would fake arrival; here every keyed child renders at once and only newly keyed rows animate in.
import React, { useState, type ComponentPropsWithoutRef } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { prismDuration, prismSpring } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

export function AnimatedListItem({ children, highlight = true }: { children: React.ReactNode; highlight?: boolean }) {
  return (
    <motion.div
      layout
      className="prism-list-item"
      initial={{ scale: 0.96, opacity: 0 }}
      animate={{ scale: 1, opacity: 1, originY: 0 }}
      exit={{ opacity: 0, transition: { duration: prismDuration.fast } }}
      transition={prismSpring.arrive}
      data-arrival={highlight ? '' : undefined}
    >
      {children}
    </motion.div>
  )
}

export interface AnimatedListProps extends ComponentPropsWithoutRef<'div'> {
  children: React.ReactNode
}

export const AnimatedList = React.memo(({ children, className, ...props }: AnimatedListProps) => {
  const items = React.Children.toArray(children) as React.ReactElement[]
  // Rows present on first render are already "seen": only rows keyed later get the arrival highlight.
  const [initialKeys] = useState(() => new Set(items.map((item) => item.key)))
  return (
    <div className={cn('prism-animated-list', className)} {...props}>
      <AnimatePresence initial={false}>
        {items.map((item) => (
          <AnimatedListItem key={item.key} highlight={!initialKeys.has(item.key)}>{item}</AnimatedListItem>
        ))}
      </AnimatePresence>
    </div>
  )
})

AnimatedList.displayName = 'AnimatedList'
