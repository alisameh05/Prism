'use client'

import { motion, useReducedMotion } from 'motion/react'
import { modelFamilies, type ModelAvailability, type ModelId } from '@/lib/prism/model-discovery'
import { modelIdentity } from '@/lib/prism/model-identity'
import { prismDuration, prismEase, prismSpring } from '@/lib/prism/motion'

const BAND_Y: Record<ModelId, number> = { logistic_regression: 9, decision_tree: 22, ann: 35 }
const EXIT = { x: 75, y: 22 }
const FAN_END = 118
const LINE_END = 150

/**
 * The shell's signature figure. A neutral ray (the request) enters the prism and disperses into one
 * band per model. The selected model's band is drawn heavier and a marker settles on it; unavailable
 * models are dashed. Bands draw in only once availability is known, so the figure never animates
 * towards a state that was not measured. Purely presentational: the adjacent status text carries
 * the same facts.
 */
export function DispersionStrip({ selectedId, models, checking }: { selectedId: ModelId | null; models: readonly ModelAvailability[]; checking: boolean }) {
  const reduce = useReducedMotion()
  const settle = reduce ? { duration: 0 } : { duration: prismDuration.base, ease: prismEase.inOut }

  return (
    <svg className="dispersion-figure" viewBox="0 0 196 44" aria-hidden="true" focusable="false">
      <motion.path
        d="M2 22H61"
        className="dispersion-ray"
        initial={reduce ? false : { pathLength: 0 }}
        animate={{ pathLength: 1 }}
        transition={reduce ? { duration: 0 } : { duration: prismDuration.base, ease: prismEase.out }}
      />
      <path d="M56 38 67.5 6 79 38Z" className="dispersion-prism" />
      {modelFamilies.map((family, index) => {
        const y = BAND_Y[family.id]
        const d = `M${EXIT.x} ${EXIT.y} L${FAN_END} ${y} H${LINE_END}`
        // Unknown yet: a neutral dashed placeholder, no motion.
        if (checking) return <path key={family.id} d={d} className="dispersion-band is-pending" />
        const model = models.find((candidate) => candidate.id === family.id)
        const selected = family.id === selectedId
        // Unavailable: dashed in the model's own colour. Plain path, because motion's pathLength
        // drawing rewrites stroke-dasharray and would erase the dash cue.
        if (model?.status !== 'ready') {
          return <path key={family.id} d={d} className="dispersion-band is-unavailable" stroke={modelIdentity[family.id].band} />
        }
        return (
          <motion.path
            key={`${family.id}-ready`}
            d={d}
            className="dispersion-band"
            stroke={modelIdentity[family.id].band}
            initial={reduce ? false : { pathLength: 0, strokeWidth: 1.5 }}
            animate={{ pathLength: 1, strokeWidth: selected ? 3 : 1.5 }}
            transition={{
              pathLength: reduce ? { duration: 0 } : { duration: prismDuration.draw, ease: prismEase.out, delay: 0.06 + index * 0.06 },
              strokeWidth: settle,
            }}
          />
        )
      })}
      {modelFamilies.map((family) => (
        <text key={family.id} x={LINE_END + 6} y={BAND_Y[family.id] + 3.5} className={family.id === selectedId ? 'dispersion-code is-selected' : 'dispersion-code'}>
          {modelIdentity[family.id].code}
        </text>
      ))}
      {selectedId && !checking && (
        <motion.circle
          className="dispersion-marker"
          r={3.25}
          cx={LINE_END}
          cy={BAND_Y[selectedId]}
          initial={false}
          animate={{ cy: BAND_Y[selectedId] }}
          transition={reduce ? { duration: 0 } : prismSpring.glide}
          fill={modelIdentity[selectedId].band}
        />
      )}
    </svg>
  )
}
