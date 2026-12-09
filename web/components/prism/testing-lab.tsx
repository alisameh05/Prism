'use client'

import { useContext } from 'react'
import { useSearchParams } from 'next/navigation'
import { LayoutGroup, motion } from 'motion/react'
import { prismSpring } from '@/lib/prism/motion'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { BulkStaging } from '@/components/prism/bulk-staging'
import { ManualAnalysis } from '@/components/prism/manual-analysis'
import { ModelBench } from '@/components/prism/model-bench'
import { SimulationMode } from '@/components/prism/simulation-mode'

type Mode = 'manual' | 'simulation' | 'bulk'

const modeItems: { id: Mode; label: string; detail: string }[] = [
  { id: 'manual', label: 'Manual Analysis', detail: 'One request at a time' },
  { id: 'simulation', label: 'Automatic Simulation', detail: 'Replay the held-out sample pack' },
  { id: 'bulk', label: 'Bulk Analysis', detail: 'Validate and analyze a CSV' },
]

export function TestingLab() {
  const { selectedModel, availableModels } = useContext(ModelSelectionContext)
  const requestedMode = useSearchParams()?.get('mode')
  const mode = modeItems.find((item) => item.id === requestedMode)?.id ?? 'manual'

  function setMode(value: Mode) {
    const url = new URL(window.location.href)
    if (value === 'manual') url.searchParams.delete('mode')
    else url.searchParams.set('mode', value)
    window.history.replaceState(null, '', url)
  }

  return <div className="page-stack tl-page">
    <header className="page-heading tl-heading">
      <h1 tabIndex={-1}>Testing Lab</h1>
      <p className="tl-lede">Analyze one HTTP request, replay the held-out sample pack, or run a CSV through the selected model.</p>
    </header>
    <ModelBench />
    <LayoutGroup id="lab-mode-tabs">
      <div className="tl-mode-tabs" role="tablist" aria-label="Testing mode" onKeyDown={(event) => {
        const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
        const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
        const next = event.key === 'ArrowRight' ? (current + 1) % buttons.length
          : event.key === 'ArrowLeft' ? (current - 1 + buttons.length) % buttons.length
            : event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : -1
        if (next >= 0) {
          event.preventDefault()
          buttons[next].focus()
          setMode(buttons[next].id.replace('lab-tab-', '') as Mode)
        }
      }}>
        {modeItems.map((item) => <button
          type="button" role="tab" id={`lab-tab-${item.id}`} key={item.id}
          aria-selected={mode === item.id} aria-controls="lab-mode-panel" tabIndex={mode === item.id ? 0 : -1}
          className="tl-mode-tab" onClick={() => setMode(item.id)}
        >
          <span className="tl-mode-label">{item.label}</span>
          <span className="tl-mode-detail">{item.detail}</span>
          {mode === item.id && <motion.span layoutId="lab-mode-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}
        </button>)}
      </div>
    </LayoutGroup>
    <section id="lab-mode-panel" className="tl-mode-panel" role="tabpanel" aria-labelledby={`lab-tab-${mode}`} tabIndex={0}>
      <div hidden={mode !== 'manual'}><ManualAnalysis model={selectedModel} availableModels={availableModels} /></div>
      {mode === 'simulation' && <SimulationMode />}
      <div hidden={mode !== 'bulk'}><BulkStaging /></div>
    </section>
  </div>
}
