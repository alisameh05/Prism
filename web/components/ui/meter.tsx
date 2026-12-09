'use client'

// Adapted from coss ui Meter (MIT) — https://coss.com/ui/docs/components/meter
// A thin neutral bar for a measured share (0–1). It shows only measured values: callers
// render "N/A" text instead of a meter when a value is missing.
import { Meter as MeterPrimitive } from '@base-ui/react/meter'
import type React from 'react'
import { cn } from '@/lib/utils'

export function Meter({ value, label, className }: { value: number; label: string; className?: string }): React.ReactElement {
  const clamped = Math.min(1, Math.max(0, value))
  return (
    <MeterPrimitive.Root
      className={cn('prism-meter', className)}
      value={clamped * 100}
      min={0}
      max={100}
      aria-label={label}
      getAriaValueText={() => `${(clamped * 100).toFixed(1)} percent`}
    >
      <MeterPrimitive.Track className="prism-meter-track">
        <MeterPrimitive.Indicator className="prism-meter-indicator" />
      </MeterPrimitive.Track>
    </MeterPrimitive.Root>
  )
}
