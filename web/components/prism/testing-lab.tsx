'use client'

import { useContext } from 'react'
import { useSearchParams } from 'next/navigation'
import { LayoutGroup, motion } from 'motion/react'
import { prismSpring } from '@/lib/prism/motion'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { BulkStaging } from '@/components/prism/bulk-staging'
import { ManualAnalysis } from '@/components/prism/manual-analysis'
import { SimulationMode } from '@/components/prism/simulation-mode'

type Mode = 'manual' | 'simulation' | 'bulk'

const modeItems: { id: Mode; label: string; detail: string }[] = [
  { id: 'manual', label: 'Manual Analysis', detail: 'Inspect one request at a time' },
  { id: 'simulation', label: 'Automatic Simulation', detail: 'Replay the local sample pack' },
  { id: 'bulk', label: 'Bulk Analysis', detail: 'Validate and stage a CSV file' },
]

export function TestingLab() {
  const { selectedModel, availableModels, unavailableReason } = useContext(ModelSelectionContext)
  const requestedMode = useSearchParams()?.get('mode')
  const mode = modeItems.find((item) => item.id === requestedMode)?.id ?? 'manual'

  function setMode(value: Mode) {
    const url = new URL(window.location.href)
    if (value === 'manual') url.searchParams.delete('mode')
    else url.searchParams.set('mode', value)
    window.history.replaceState(null, '', url)
  }
  return <div className="page-stack lab-page">
    <header className="page-heading lab-page-heading">
      <div className="lab-heading-copy"><h1 tabIndex={-1}>Testing Lab</h1><p className="lab-lede">Inspect an HTTP request, replay a simulation, or stage a CSV for analysis.</p></div>
      <div className="lab-model-summary"><span>Selected model</span><strong>{selectedModel?.label ?? 'See workspace selector'}</strong><small>{unavailableReason ?? (selectedModel?.status === 'ready' && selectedModel.source === 'mock' ? 'Development mock' : 'Trained model')}</small></div>
    </header>
    <LayoutGroup id="lab-mode-tabs"><div className="lab-mode-tabs" role="tablist" aria-label="Testing mode" onKeyDown={(event) => { const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')); const current = buttons.indexOf(document.activeElement as HTMLButtonElement); const next = event.key === 'ArrowRight' ? (current + 1) % buttons.length : event.key === 'ArrowLeft' ? (current - 1 + buttons.length) % buttons.length : event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : -1; if (next >= 0) { event.preventDefault(); buttons[next].focus(); setMode(buttons[next].id.replace('lab-tab-', '') as Mode) } }}>
      {modeItems.map((item) => <button type="button" role="tab" id={`lab-tab-${item.id}`} aria-selected={mode === item.id} aria-controls="lab-mode-panel" tabIndex={mode === item.id ? 0 : -1} className={`lab-mode-tab ${mode === item.id ? 'is-active' : ''}`} key={item.id} onClick={() => setMode(item.id)}><span>{item.label}</span><small>{item.detail}</small>{mode === item.id && <motion.span layoutId="lab-mode-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}</button>)}
    </div></LayoutGroup>
    <section id="lab-mode-panel" role="tabpanel" aria-labelledby={`lab-tab-${mode}`} tabIndex={0}>
      <div hidden={mode !== 'manual'}><ManualAnalysis model={selectedModel} availableModels={availableModels} /></div>
      {mode === 'simulation' && <SimulationMode />}
      <div hidden={mode !== 'bulk'}><BulkStaging /></div>
    </section>
  </div>
}
