'use client'

import { useContext } from 'react'
import { LayoutGroup, motion, useReducedMotion } from 'motion/react'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Radio, RadioGroup } from '@/components/ui/radio-group'
import { modelFamilies, type ModelAvailability, type ModelId } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'
import { prismDuration, prismEase, prismSpring } from '@/lib/prism/motion'

// Geometry shared by the figure and the option rows: each band ends at the vertical centre of its row.
const ROW = 56
const GAP = 8
const HEIGHT = ROW * 3 + GAP * 2
const WIDTH = 200
const bandY = (index: number) => index * (ROW + GAP) + ROW / 2
const MID = HEIGHT / 2
const EXIT_X = 82
const FAN_X = 150

/**
 * The dispersion figure, sized to the model options beside it: the request ray enters the prism and
 * leaves as one band per model, and every band runs straight into its option. The selected band is
 * heavy and carries the marker. Bands draw only once availability is known, and unavailable models
 * are dashed. Presentational only: the options and the status line carry the same facts.
 */
function BenchFigure({ selectedId, models, checking }: { selectedId: ModelId | null; models: readonly ModelAvailability[]; checking: boolean }) {
  const reduce = useReducedMotion()
  return (
    <svg className="tl-bench-figure" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} width={WIDTH} height={HEIGHT} aria-hidden="true" focusable="false">
      <motion.path
        d={`M0 ${MID}H66`}
        className="dispersion-ray"
        initial={reduce ? false : { pathLength: 0 }}
        animate={{ pathLength: 1 }}
        transition={reduce ? { duration: 0 } : { duration: prismDuration.base, ease: prismEase.out }}
      />
      <path d={`M58 ${MID + 19} 72 ${MID - 19} 86 ${MID + 19}Z`} className="dispersion-prism" />
      {modelFamilies.map((family, index) => {
        const y = bandY(index)
        const d = `M${EXIT_X} ${MID} L${FAN_X} ${y} H${WIDTH}`
        if (checking) return <path key={family.id} d={d} className="dispersion-band is-pending" />
        const model = models.find((candidate) => candidate.id === family.id)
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
            animate={{ pathLength: 1, strokeWidth: family.id === selectedId ? 3 : 1.5 }}
            transition={{
              pathLength: reduce ? { duration: 0 } : { duration: prismDuration.draw, ease: prismEase.out, delay: 0.06 + index * 0.06 },
              strokeWidth: reduce ? { duration: 0 } : { duration: prismDuration.base, ease: prismEase.inOut },
            }}
          />
        )
      })}
      {selectedId && !checking && (
        <motion.circle
          className="dispersion-marker"
          r={3.5}
          cx={FAN_X + 4}
          initial={false}
          animate={{ cy: bandY(modelFamilies.findIndex(({ id }) => id === selectedId)) }}
          transition={reduce ? { duration: 0 } : prismSpring.glide}
          fill={modelIdentity[selectedId].band}
        />
      )}
    </svg>
  )
}

function OptionDetail({ model, checking }: { model: ModelAvailability | undefined; checking: boolean }) {
  if (checking) return <span className="tl-model-detail">Checking availability…</span>
  if (model?.status === 'ready') {
    return (
      <span className="tl-model-detail">
        {model.source === 'mock' ? <Badge variant="mock" size="sm">Development mock</Badge> : <span>Trained</span>}
        <span className="tl-model-revision" title={model.revision}>
          <span aria-hidden="true">rev {shortRevision(model.revision)}</span>
          <span className="sr-only">revision {model.revision}</span>
        </span>
      </span>
    )
  }
  const reason = model?.status === 'unavailable' ? model.reason : 'Availability unknown'
  return <span className="tl-model-detail is-unavailable" title={reason}><span>Unavailable</span><span className="tl-model-reason">{reason}</span></span>
}

/** Model selection for the Testing Lab: the figure plus one radio option per model, in LR, DT, ANN order. */
export function ModelBench() {
  const { selectedModel, availableModels, unavailableReason, discoveryStatus, checkAvailability, selectModel } = useContext(ModelSelectionContext)
  const checking = discoveryStatus === 'loading'
  const selectedId = selectedModel?.id ?? null
  const someReady = availableModels.some((model) => model.status === 'ready')

  return (
    <section className="tl-bench" aria-labelledby="tl-bench-title">
      <div className="tl-bench-copy">
        <h2 id="tl-bench-title" className="prism-card-title">Model</h2>
        <p className="tl-bench-lede">One request in, three independently trained models out. Every mode below runs on the selected model, and its revision is locked when an analysis starts.</p>
        <p id="model-availability-status" className="tl-bench-status" role="status">
          {selectedModel?.status === 'ready'
            ? <>Analyses use <strong>{selectedModel.label}</strong>{selectedModel.source === 'mock' ? ' (development mock).' : '.'}</>
            : <>{discoveryStatus === 'ready' && selectedModel?.status === 'unavailable' && <strong>{selectedModel.label} unavailable. </strong>}{unavailableReason}{selectedModel?.status === 'unavailable' && someReady && ' Choose a ready model to continue.'}</>}
        </p>
        <Button
          variant="link"
          className="tl-bench-recheck"
          aria-disabled={checking || undefined}
          onClick={() => { if (!checking) void checkAvailability() }}
        >
          Check model availability
        </Button>
      </div>
      <BenchFigure selectedId={selectedId} models={availableModels} checking={checking} />
      <LayoutGroup id="tl-model-options">
        <RadioGroup
          className="tl-model-options"
          value={selectedId ?? ''}
          onValueChange={(value) => selectModel(value as ModelId)}
          aria-labelledby="tl-bench-title"
          aria-describedby="model-availability-status"
        >
          {modelFamilies.map((family) => {
            const model = availableModels.find(({ id }) => id === family.id)
            const selected = family.id === selectedId
            const ready = model?.status === 'ready'
            return (
              <label key={family.id} className="tl-model-option" data-selected={selected || undefined} data-disabled={!ready || undefined}>
                {selected && <motion.span layoutId="tl-model-plate" className="tl-model-plate" transition={prismSpring.glide} aria-hidden="true" />}
                <Radio value={family.id} disabled={!ready} />
                <span className="tl-model-code" aria-hidden="true">{modelIdentity[family.id].code}</span>
                <span className="tl-model-text">
                  <span className="tl-model-name">{family.label}</span>
                  <OptionDetail model={model} checking={checking} />
                </span>
              </label>
            )
          })}
        </RadioGroup>
      </LayoutGroup>
    </section>
  )
}
