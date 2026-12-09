'use client'

// Adapted from Magic UI Number Ticker (MIT) — https://magicui.design/docs/components/number-ticker
// Prism rule: count once, only up to the measured value; render the final value with no motion
// under reduced motion, and keep the exact value available to assistive technology.
import { useEffect, useRef, type ComponentPropsWithoutRef } from 'react'
import { animate, useInView, useMotionValue, useReducedMotion } from 'motion/react'
import { prismDuration, prismEase } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

interface NumberTickerProps extends ComponentPropsWithoutRef<'span'> {
  value: number
  decimalPlaces?: number
  delay?: number
  /** Text after the number (e.g. "%"), kept in the exact accessible value too. */
  suffix?: string
}

function format(value: number, decimalPlaces: number) {
  return Intl.NumberFormat('en-US', { minimumFractionDigits: decimalPlaces, maximumFractionDigits: decimalPlaces }).format(Number(value.toFixed(decimalPlaces)))
}

export function NumberTicker({ value, decimalPlaces = 0, delay = 0, suffix = '', className, ...props }: NumberTickerProps) {
  const ref = useRef<HTMLSpanElement>(null)
  const reduce = useReducedMotion()
  const motionValue = useMotionValue(reduce ? value : 0)
  const hasCounted = useRef(false)
  const isInView = useInView(ref, { once: true, margin: '0px' })

  useEffect(() => {
    if (reduce) {
      if (ref.current) ref.current.textContent = format(value, decimalPlaces)
      return
    }
    if (!isInView) return
    // First reveal counts up over the draw token; later measured changes settle quickly.
    const first = !hasCounted.current
    hasCounted.current = true
    const controls = animate(motionValue, value, first
      ? { duration: prismDuration.draw, ease: prismEase.out, delay }
      : { duration: prismDuration.base, ease: prismEase.out })
    return () => controls.stop()
  }, [motionValue, isInView, delay, value, reduce, decimalPlaces])

  useEffect(() => motionValue.on('change', (latest) => {
    if (ref.current && !reduce) ref.current.textContent = format(latest, decimalPlaces)
  }), [motionValue, decimalPlaces, reduce])

  return <span className={cn('prism-number', className)} {...props}>
    <span aria-hidden="true"><span ref={ref}>{format(reduce ? value : 0, decimalPlaces)}</span>{suffix}</span>
    <span className="sr-only">{format(value, decimalPlaces)}{suffix}</span>
  </span>
}
