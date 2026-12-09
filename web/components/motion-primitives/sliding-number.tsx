'use client'

// Adapted from Motion Primitives Sliding Number (MIT) — https://motion-primitives.com/docs/sliding-number
// Prism changes: no react-use-measure (digits move in em units on a 1em line), integers only,
// and the exact value is plain text for screen readers. Under reduced motion it renders the
// number as text with no movement. It only ever shows the measured value it is given.
import { useEffect } from 'react'
import { motion, motionValue, useReducedMotion, useSpring, useTransform, type MotionValue } from 'motion/react'
import { cn } from '@/lib/utils'

const spring = { stiffness: 280, damping: 24, mass: 0.3 }

function Digit({ value, place }: { value: number; place: number }) {
  const digit = Math.floor(value / place) % 10
  const animated = useSpring(motionValue(digit), spring)
  useEffect(() => { animated.set(digit) }, [animated, digit])
  return <span className="prism-sliding-digit">
    <span className="invisible">0</span>
    {Array.from({ length: 10 }, (_, number) => <DigitFace key={number} mv={animated} number={number} />)}
  </span>
}

function DigitFace({ mv, number }: { mv: MotionValue<number>; number: number }) {
  const y = useTransform(mv, (latest) => {
    const offset = (10 + number - (latest % 10)) % 10
    return `${offset > 5 ? offset - 10 : offset}em`
  })
  return <motion.span style={{ y }} className="prism-sliding-face">{number}</motion.span>
}

export function SlidingNumber({ value, className }: { value: number; className?: string }) {
  const reduce = useReducedMotion()
  const safe = Math.max(0, Math.floor(value))
  if (reduce) return <span className={cn('prism-sliding-number', className)}>{safe}</span>
  const digits = String(safe).split('')
  return <span className={cn('prism-sliding-number', className)}>
    <span className="sr-only">{safe}</span>
    <span aria-hidden="true" className="prism-sliding-digits">
      {digits.map((_, index) => {
        const place = 10 ** (digits.length - index - 1)
        return <Digit key={`place-${place}`} value={safe} place={place} />
      })}
    </span>
  </span>
}
