'use client'

// Segmented model switch: Base UI Toggle Group with a plate that glides to the pressed model,
// after Animate UI's Highlight (MIT) — https://animate-ui.com/docs/primitives/animate-ui/highlight
// The plate uses the same glide spring as the sidebar plate; MotionConfig drops it under reduced motion.
import { useId } from 'react'
import { Toggle } from '@base-ui/react/toggle'
import { ToggleGroup } from '@base-ui/react/toggle-group'
import { LayoutGroup, motion } from 'motion/react'
import { modelIdentity } from '@/lib/prism/model-identity'
import { prismSpring } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

type ModelOption<Id extends keyof typeof modelIdentity> = { id: Id; name: string; disabled?: boolean }

export function ModelBandSwitch<Id extends keyof typeof modelIdentity>({
  models,
  value,
  onValueChange,
  label,
  className,
}: {
  models: readonly ModelOption<Id>[]
  value: Id
  onValueChange: (value: Id) => void
  label: string
  className?: string
}) {
  const group = useId()
  return (
    <LayoutGroup id={group}>
      <ToggleGroup
        className={cn('prism-band-switch', className)}
        value={[value]}
        // A single-choice switch: pressing the selected model again keeps it selected.
        onValueChange={(next) => {
          const picked = next.find((item) => item !== value) ?? next[0]
          if (picked) onValueChange(picked as Id)
        }}
        aria-label={label}
        loopFocus
      >
        {models.map((model) => {
          const selected = model.id === value
          const identity = modelIdentity[model.id]
          return (
            <Toggle key={model.id} value={model.id} className="prism-band-switch-item" aria-label={model.name} disabled={model.disabled}>
              {selected && (
                <motion.span layoutId="band-switch-plate" className="prism-band-switch-plate" transition={prismSpring.glide} aria-hidden="true" />
              )}
              <span className="prism-band-switch-band" style={{ background: identity.band }} aria-hidden="true" />
              <span className="prism-band-switch-code" aria-hidden="true">{identity.code}</span>
              <span className="prism-band-switch-name" aria-hidden="true">{model.name}</span>
            </Toggle>
          )
        })}
      </ToggleGroup>
    </LayoutGroup>
  )
}
