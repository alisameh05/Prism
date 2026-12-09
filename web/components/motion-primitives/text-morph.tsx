'use client'

// Adapted from Motion Primitives Text Morph (MIT) — https://motion-primitives.com/docs/text-morph
// Prism change: used only for control labels that change with state (Start → Pause → Resume).
// The accessible name is the plain label; under reduced motion the label swaps instantly.
import { useId, useMemo } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { prismDuration, prismEase } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

export function TextMorph({ children, className }: { children: string; className?: string }) {
  const uniqueId = useId()
  const reduce = useReducedMotion()
  const characters = useMemo(() => {
    const counts: Record<string, number> = {}
    return children.split('').map((char) => {
      const lower = char.toLowerCase()
      counts[lower] = (counts[lower] ?? 0) + 1
      return { id: `${uniqueId}-${lower}${counts[lower]}`, label: char === ' ' ? ' ' : char }
    })
  }, [children, uniqueId])

  if (reduce) return <span className={className}>{children}</span>
  return (
    <span className={cn('prism-text-morph', className)}>
      <span className="sr-only">{children}</span>
      <AnimatePresence mode="popLayout" initial={false}>
        {characters.map((character) => (
          <motion.span
            key={character.id}
            layoutId={character.id}
            className="inline-block"
            aria-hidden="true"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: prismDuration.base, ease: prismEase.out }}
          >
            {character.label}
          </motion.span>
        ))}
      </AnimatePresence>
    </span>
  )
}
