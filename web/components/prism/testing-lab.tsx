'use client'

import { useContext, useEffect, useState } from 'react'
import { LoaderCircle, Pause, Play, RotateCcw, Square } from 'lucide-react'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { BulkStaging } from '@/components/prism/bulk-staging'
import { ManualAnalysis } from '@/components/prism/manual-analysis'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { mockTestingService, type LabPrediction } from '@/lib/testing-lab-mock'

type Mode = 'manual' | 'simulation' | 'bulk'
type RunState = 'idle' | 'running' | 'paused' | 'stopped' | 'complete'

const modeItems: { id: Mode; label: string; detail: string }[] = [
  { id: 'manual', label: 'Manual Analysis', detail: 'Inspect one request at a time' },
  { id: 'simulation', label: 'Automatic Simulation', detail: 'Replay the local sample pack' },
  { id: 'bulk', label: 'Bulk Analysis', detail: 'Validate and stage a CSV file' },
]
const sampleRequests = [
  { name: 'Routine browser request', request: 'GET /products?category=books HTTP/1.1\nHost: shop.example.local\nUser-Agent: Mozilla/5.0\nAccept: text/html,application/xhtml+xml\n\n' },
  { name: 'Encoded path traversal', request: 'GET /download?file=%2e%2e%2fprivate%2fkeys HTTP/1.1\nHost: portal.example.local\nUser-Agent: curl/8.1.0\nAccept: */*\n\n' },
  { name: 'Suspicious command parameter', request: 'POST /api/search HTTP/1.1\nHost: api.example.local\nContent-Type: application/x-www-form-urlencoded\nContent-Length: 31\n\nq=%3Bcat%20%2Fetc%2Fpasswd' },
]

function MockNotice() {
  return <div className="lab-mock-notice" role="note"><span className="lab-mock-dot" /> DEMO FIXTURES · MOCK OUTPUTS ONLY <span className="lab-notice-detail">The analysis controls below use local fixtures.</span></div>
}

function SimulationMode({ analysisBlocked }: { analysisBlocked: boolean }) {
  const [runState, setRunState] = useState<RunState>('idle')
  const [index, setIndex] = useState(0)
  const [speed, setSpeed] = useState('1')
  const [results, setResults] = useState<LabPrediction[]>([])
  const [sampleLoaded, setSampleLoaded] = useState(false)
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (runState !== 'running' || !sampleLoaded) return
    const timeout = window.setTimeout(() => {
      const next = index + 1
      setResults((items) => [...items, mockTestingService.predict(sampleRequests[index].request)])
      setIndex(next)
      if (next >= sampleRequests.length) setRunState('complete')
    }, Math.max(450, 1800 / Number(speed)))
    return () => window.clearTimeout(timeout)
  }, [runState, sampleLoaded, speed, index])
  function loadPack() { setSampleLoaded(true); setIndex(0); setResults([]); setRunState('idle'); setMessage('Local demonstration pack loaded: 3 illustrative request fixtures.') }
  function start() { if (!sampleLoaded) { setMessage('Load the sample pack before starting.'); return } if (runState === 'complete' || runState === 'stopped') { setIndex(0); setResults([]) } setMessage('Simulation is using local mock fixtures only.'); setRunState('running') }
  function stop() { setRunState('stopped'); setMessage('Simulation stopped. Completed mock results remain available.') }
  return <div className="lab-mode-layout">
    <PrismCard>
      <PrismCardHeader><div className="lab-card-title-row"><div><p className="eyebrow">LOCAL SAMPLE PACK</p><PrismCardTitle>Simulation controls</PrismCardTitle></div><span className={`lab-run-status state-${runState}`}>{runState === 'running' ? <LoaderCircle className="lab-spin" aria-hidden="true" /> : <span className="lab-run-dot" />} {runState[0].toUpperCase() + runState.slice(1)}</span></div></PrismCardHeader>
      <PrismCardContent>
        <div className="lab-simulation-intro"><div className="lab-simulation-icon"><Play aria-hidden="true" /></div><div><strong>Demo request stream</strong><span>Three locally defined fixtures · no network calls</span></div></div>
        <div className="lab-control-row"><button className="lab-button" type="button" onClick={loadPack}><RotateCcw aria-hidden="true" /> Load sample pack</button><label className="lab-speed-control">Playback speed <select className="lab-select" value={speed} onChange={(event) => setSpeed(event.target.value)}><option value="0.5">0.5×</option><option value="1">1×</option><option value="2">2×</option><option value="4">4×</option></select></label></div>
        <div className="lab-progress-meta"><span>Simulation progress</span><strong>{index} / {sampleLoaded ? sampleRequests.length : 0}</strong></div><div className="lab-progress-track" role="progressbar" aria-label="Simulation progress" aria-valuemin={0} aria-valuemax={sampleRequests.length} aria-valuenow={index}><span style={{ width: `${sampleLoaded ? (index / sampleRequests.length) * 100 : 0}%` }} /></div>
        <div className="lab-control-row lab-run-actions"><button className="lab-button lab-button-primary" type="button" onClick={start} disabled={analysisBlocked || runState === 'running'}><Play aria-hidden="true" /> {runState === 'paused' ? 'Resume simulation' : 'Start simulation'}</button><button className="lab-button" type="button" onClick={() => { if (runState === 'running') setRunState('paused') }} disabled={runState !== 'running'}><Pause aria-hidden="true" /> Pause</button><button className="lab-button lab-button-danger" type="button" onClick={stop} disabled={!['running', 'paused'].includes(runState)}><Square aria-hidden="true" /> Stop</button></div>
        {message && <p className="lab-status-message" role="status">{message}</p>}
      </PrismCardContent>
    </PrismCard>
    <PrismCard><PrismCardHeader><p className="eyebrow">RUN OUTPUT</p><PrismCardTitle>Simulation results <span className="lab-count">{results.length}</span></PrismCardTitle></PrismCardHeader><PrismCardContent>{results.length ? <div className="lab-result-list">{results.map((result, row) => <div className="lab-result-row" key={`${row}-${result.classification}`}><span className="lab-row-number">{String(row + 1).padStart(2, '0')}</span><span>{sampleRequests[row]?.name}</span><span className={`lab-class-pill ${result.classification === 'Malicious' ? 'is-malicious' : 'is-legitimate'}`}>{result.classification}</span></div>)}</div> : <div className="lab-empty lab-empty-short" role="status"><strong>{sampleLoaded ? 'Ready to simulate' : 'Sample pack not loaded'}</strong><span>{sampleLoaded ? 'Start the simulation to generate mock predictions.' : 'Load the local demonstration pack to begin.'}</span></div>}<p className="lab-result-footnote">All outputs are illustrative mock predictions, not trained-model results.</p></PrismCardContent></PrismCard>
  </div>
}

export function TestingLab() {
  const { selectedModel, availableModels, unavailableReason } = useContext(ModelSelectionContext)
  const analysisBlocked = unavailableReason !== null
  const [mode, setMode] = useState<Mode>('manual')
  return <div className="page-stack lab-page">
    <header className="page-heading lab-page-heading"><div><p className="eyebrow">PRISM WORKSPACE / ANALYSIS</p><h1 tabIndex={-1}>Testing Lab</h1><p className="lab-lede">Inspect an HTTP request, replay a simulation, or stage a CSV for analysis.</p></div><div className="lab-model-summary"><span>Selected model</span><strong>{selectedModel?.label ?? 'See workspace selector'}</strong><small>{unavailableReason ?? (selectedModel?.status === 'ready' && selectedModel.source === 'mock' ? 'Development mock' : 'Trained model')}</small></div></header>
    <div className="lab-mode-tabs" role="tablist" aria-label="Testing mode" onKeyDown={(event) => { const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')); const current = buttons.indexOf(document.activeElement as HTMLButtonElement); const next = event.key === 'ArrowRight' ? (current + 1) % buttons.length : event.key === 'ArrowLeft' ? (current - 1 + buttons.length) % buttons.length : event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : -1; if (next >= 0) { event.preventDefault(); buttons[next].focus(); setMode(buttons[next].id.replace('lab-tab-', '') as Mode) } }}>
      {modeItems.map((item) => <button type="button" role="tab" id={`lab-tab-${item.id}`} aria-selected={mode === item.id} aria-controls="lab-mode-panel" tabIndex={mode === item.id ? 0 : -1} className={`lab-mode-tab ${mode === item.id ? 'is-active' : ''}`} key={item.id} onClick={() => setMode(item.id)}><span>{item.label}</span><small>{item.detail}</small></button>)}
    </div>
    <section id="lab-mode-panel" role="tabpanel" aria-labelledby={`lab-tab-${mode}`} tabIndex={0}>
      <div hidden={mode !== 'manual'}><ManualAnalysis model={selectedModel} availableModels={availableModels} /></div>
      {mode === 'simulation' && <><MockNotice /><SimulationMode analysisBlocked={analysisBlocked} /></>}
      <div hidden={mode !== 'bulk'}><BulkStaging /></div>
    </section>
  </div>
}
