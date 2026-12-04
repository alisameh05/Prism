'use client'

import { type MouseEvent, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, CircleHelp, FileUp, FlaskConical, LoaderCircle, Pause, Play, RotateCcw, Square, Upload } from 'lucide-react'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { manualExample } from '@/lib/prism/manual-example'
import { mockTestingService, type LabPrediction, type CsvRow } from '@/lib/testing-lab-mock'

type Mode = 'manual' | 'simulation' | 'bulk'
type RunState = 'idle' | 'running' | 'paused' | 'stopped' | 'complete'

const modeItems: { id: Mode; label: string; detail: string }[] = [
  { id: 'manual', label: 'Manual Analysis', detail: 'Inspect one request at a time' },
  { id: 'simulation', label: 'Automatic Simulation', detail: 'Replay the local sample pack' },
  { id: 'bulk', label: 'Bulk Analysis', detail: 'Validate and evaluate a CSV file' },
]
const sampleRequests = [
  { name: 'Routine browser request', request: 'GET /products?category=books HTTP/1.1\nHost: shop.example.local\nUser-Agent: Mozilla/5.0\nAccept: text/html,application/xhtml+xml\n\n' },
  { name: 'Encoded path traversal', request: 'GET /download?file=%2e%2e%2fprivate%2fkeys HTTP/1.1\nHost: portal.example.local\nUser-Agent: curl/8.1.0\nAccept: */*\n\n' },
  { name: 'Suspicious command parameter', request: 'POST /api/search HTTP/1.1\nHost: api.example.local\nContent-Type: application/x-www-form-urlencoded\nContent-Length: 31\n\nq=%3Bcat%20%2Fetc%2Fpasswd' },
]

function MockNotice() {
  return <div className="lab-mock-notice" role="note"><span className="lab-mock-dot" /> DEMO FIXTURES · MOCK OUTPUTS ONLY <span className="lab-notice-detail">The analysis controls below use local fixtures.</span></div>
}

function PredictionPanel({ prediction }: { prediction: LabPrediction }) {
  return <section className="lab-result" aria-live="polite" aria-label="Illustrative mock prediction result">
    <div className="lab-result-head"><div><p className="eyebrow">ILLUSTRATIVE MOCK OUTPUT</p><h3>Prediction result</h3></div><span className={`lab-class-pill ${prediction.classification === 'Malicious' ? 'is-malicious' : 'is-legitimate'}`}>{prediction.classification}</span></div>
    <div className="lab-result-stats"><div><span>Predicted class</span><strong>{prediction.classification}</strong></div><div><span>Mock confidence</span><strong>{Math.round(prediction.confidence * 100)}%</strong></div><div><span>Provider</span><strong>Mock fixture</strong></div></div>
    <p className="lab-result-footnote">This deterministic demonstration output is not evidence of model training, accuracy, or security efficacy.</p>
  </section>
}

function ManualMode({ analysisBlocked }: { analysisBlocked: boolean }) {
  const [request, setRequest] = useState('')
  const [loadedSample, setLoadedSample] = useState(false)
  const [prediction, setPrediction] = useState<LabPrediction | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const editor = useRef<HTMLTextAreaElement>(null)
  const replaceDialog = useRef<HTMLDialogElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])

  function updateRequest(text: string, fromSample = false) {
    setRequest(text)
    setLoadedSample(fromSample)
    setPrediction(null)
    setError('')
  }

  function loadSample() {
    updateRequest(manualExample.requestText, true)
    editor.current?.focus()
  }

  function chooseSample(event: MouseEvent<HTMLButtonElement>) {
    if (!request.length) {
      loadSample()
      return
    }
    // The native dialog restores focus to the element focused before it opened.
    event.currentTarget.focus()
    replaceDialog.current?.showModal()
  }

  function analyze() {
    if (!request.trim()) {
      setError('Enter a request before analysis.')
      editor.current?.focus()
      return
    }
    setError(''); setPrediction(null); setLoading(true)
    timer.current = setTimeout(() => {
      setPrediction(mockTestingService.predict(request))
      setLoading(false)
    }, 450)
  }
  return <div className="lab-mode-layout">
    <PrismCard>
      <PrismCardHeader>
        <div className="lab-card-title-row">
          <div><p className="eyebrow">SINGLE REQUEST</p><PrismCardTitle>Request editor</PrismCardTitle></div>
          <button type="button" className="lab-button lab-sample-button" onClick={chooseSample} disabled={loading}>Load sample</button>
        </div>
      </PrismCardHeader>
      <PrismCardContent>
        <label className="lab-field-label" htmlFor="manual-request">Raw HTTP request <span>Editable fixture input</span></label>
        <p id="manual-sample-source" className="lab-description lab-sample-source" role="status">{loadedSample ? manualExample.provenance : ''}</p>
        <textarea
          ref={editor}
          id="manual-request"
          className="lab-textarea lab-request-editor"
          spellCheck={false}
          value={request}
          onChange={(event) => updateRequest(event.target.value)}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? 'manual-request-help manual-sample-source manual-request-error' : 'manual-request-help manual-sample-source'}
        />
        <div className="lab-editor-footer"><p id="manual-request-help">Request content is treated as inert input and is not sent to a backend.</p><button type="button" className="lab-button lab-button-primary" onClick={analyze} disabled={analysisBlocked || loading}>{loading ? <LoaderCircle className="lab-spin" aria-hidden="true" /> : <FlaskConical aria-hidden="true" />} {loading ? 'Analyzing…' : 'Analyze request'}</button></div>
        {error && <p id="manual-request-error" className="lab-inline-error" role="alert"><AlertCircle aria-hidden="true" />{error}</p>}
      </PrismCardContent>
      <dialog ref={replaceDialog} className="prism-dialog lab-replace-dialog" aria-labelledby="replace-request-title" aria-describedby="replace-request-help">
        <h3 id="replace-request-title" className="prism-card-title">Replace request text?</h3>
        <p id="replace-request-help" className="lab-description">Loading the bundled example will replace the current request text.</p>
        <div className="lab-control-row">
          <button type="button" className="lab-button" onClick={() => replaceDialog.current?.close()}>Keep current text</button>
          <button type="button" className="lab-button lab-button-primary" onClick={() => { replaceDialog.current?.close(); loadSample() }}>Replace with sample</button>
        </div>
      </dialog>
    </PrismCard>
    <PrismCard className="lab-output-card">
      <PrismCardHeader><p className="eyebrow">RESULTS</p><PrismCardTitle>Prediction</PrismCardTitle></PrismCardHeader>
      <PrismCardContent>{prediction ? <PredictionPanel prediction={prediction} /> : <div className="lab-empty" role="status"><div className="lab-empty-icon"><FlaskConical aria-hidden="true" /></div><strong>{loading ? 'Running local mock analysis' : 'No request analyzed yet'}</strong><span>{loading ? 'A fixture response will appear here.' : 'Choose a sample or edit the request, then analyze it.'}</span></div>}</PrismCardContent>
    </PrismCard>
  </div>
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

function parseCsvText(text: string): { rows: CsvRow[]; errors: string[] } {
  const source = text.replace(/^\uFEFF/, '')
  if (!source.trim()) return { rows: [], errors: ['The CSV file is empty.'] }
  const records: string[][] = []
  let record: string[] = []
  let cell = ''
  let quoted = false
  for (let index = 0; index < source.length; index++) {
    const character = source[index]
    if (character === '"' && quoted && source[index + 1] === '"') { cell += '"'; index++ }
    else if (character === '"') quoted = !quoted
    else if (character === ',' && !quoted) { record.push(cell); cell = '' }
    else if ((character === '\n' || character === '\r') && !quoted) {
      if (character === '\r' && source[index + 1] === '\n') index++
      record.push(cell)
      if (record.some((value) => value.trim())) records.push(record)
      record = []; cell = ''
    } else cell += character
  }
  if (quoted) return { rows: [], errors: ['CSV contains an unclosed quoted field.'] }
  record.push(cell)
  if (record.some((value) => value.trim())) records.push(record)
  if (!records.length) return { rows: [], errors: ['The CSV file is empty.'] }
  if (records.length === 1) return { rows: [], errors: ['The CSV includes a header but no data rows.'] }
  const headers = records[0].map((value) => value.trim().toLowerCase())
  const requestIndex = headers.findIndex((header) => ['request', 'raw_request', 'http_request'].includes(header))
  const labelIndex = headers.findIndex((header) => ['label', 'reference_label', 'class'].includes(header))
  if (requestIndex < 0) return { rows: [], errors: ['Missing request column. Use request, raw_request, or http_request.'] }
  if (records.length > 1001) return { rows: [], errors: ['This demo accepts up to 1,000 data rows.'] }
  const rows = records.slice(1).map((cells, index) => {
    const rawLabel = labelIndex >= 0 ? cells[labelIndex]?.trim().toLowerCase() : undefined
    const reference: CsvRow['reference'] = ['legitimate', 'normal', 'benign'].includes(rawLabel ?? '') ? 'Legitimate' : ['malicious', 'attack'].includes(rawLabel ?? '') ? 'Malicious' : undefined
    return { id: index + 1, request: cells[requestIndex]?.trim() ?? '', reference, invalidLabel: Boolean(rawLabel && !reference) }
  })
  return { rows, errors: [] }
}

function BulkMode({ analysisBlocked }: { analysisBlocked: boolean }) {
  const [rows, setRows] = useState<CsvRow[]>([])
  const [fileName, setFileName] = useState('')
  const [validation, setValidation] = useState<string[]>([])
  const [predictions, setPredictions] = useState<(LabPrediction | null)[] | null>(null)
  const [busy, setBusy] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  async function loadFile(file?: File) {
    if (!file) return
    setPredictions(null); setValidation([]); setRows([]); setFileName(file.name)
    if (!file.name.toLowerCase().endsWith('.csv')) { setValidation(['Select a .csv file.']); return }
    if (file.size > 5 * 1024 * 1024) { setValidation(['Demo upload limit is 5 MB.']); return }
    try {
      const parsed = parseCsvText(await file.text())
      setValidation(parsed.errors)
      setRows(parsed.rows)
      if (parsed.rows.some((row) => !row.request)) setValidation((errors) => [...errors, 'Some rows have an empty request and will be skipped.'])
      if (parsed.rows.some((row) => row.invalidLabel)) setValidation((errors) => [...errors, 'Unrecognized reference labels are excluded from evaluation. Accepted values: legitimate, normal, benign, malicious, attack.'])
    } catch { setValidation(['The CSV could not be read. Check the encoding and try a plain UTF-8 CSV.']) }
  }
  const labeled = useMemo(() => rows.filter((row) => row.reference && row.request).length, [rows])
  const coverage = rows.length ? Math.round((labeled / rows.length) * 100) : 0
  const validRows = rows.filter((row) => row.request)
  const completed = predictions?.filter(Boolean).length ?? 0
  async function runAnalysis() {
    if (!rows.length || validation.some((item) => item.startsWith('Select') || item.startsWith('The CSV could not'))) return
    setBusy(true); setPredictions(null)
    const output: (LabPrediction | null)[] = []
    for (let index = 0; index < rows.length; index++) {
      const row = rows[index]
      output.push(row.request ? mockTestingService.predict(row.request) : null)
      setPredictions([...output, ...Array(Math.max(0, rows.length - output.length)).fill(null)])
      if (index % 8 === 7) await new Promise((resolve) => setTimeout(resolve, 25))
    }
    setBusy(false)
  }
  const evalRows = rows.map((row, index) => ({ row, prediction: predictions?.[index] })).filter((item) => item.row.reference && item.prediction)
  const correct = evalRows.filter(({ row, prediction }) => row.reference === prediction?.classification).length
  return <div className="lab-mode-layout">
    <PrismCard><PrismCardHeader><p className="eyebrow">CSV IMPORT</p><PrismCardTitle>Upload request dataset</PrismCardTitle></PrismCardHeader><PrismCardContent>
      <p className="lab-description">Import one request per row. Reference labels are used only after prediction for evaluation; they are never sent to the mock predictor.</p>
      <input ref={inputRef} className="lab-file-input" type="file" accept=".csv,text/csv" aria-label="Choose CSV file" onChange={(event) => { void loadFile(event.currentTarget.files?.[0]); event.currentTarget.value = '' }} />
      <button className="lab-dropzone" type="button" onClick={() => inputRef.current?.click()} onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); void loadFile(event.dataTransfer.files?.[0]) }} aria-describedby="csv-format-help"><span className="lab-upload-icon"><Upload aria-hidden="true" /></span><strong>{fileName || 'Choose a CSV file or drop it here'}</strong><span>CSV only · demo limit 5 MB and 1,000 rows</span></button>
      <p id="csv-format-help" className="lab-format-hint">Required column: <code>request</code>. Optional reference column: <code>label</code> with values legitimate/normal/benign or malicious/attack.</p>
      <div className="lab-actions-row"><button type="button" className="lab-button lab-button-quiet" onClick={() => { const blob = new Blob(['request,label\n"GET / HTTP/1.1 Host: shop.local",legitimate\n"GET /download?file=%2e%2e%2fsecret",malicious\n"POST /search q=hello",normal\n'], { type: 'text/csv' }); void loadFile(new File([blob], 'prism-demo-fixtures.csv', { type: 'text/csv' })) }}><FileUp aria-hidden="true" /> Load demo CSV</button><button type="button" className="lab-button lab-button-primary" onClick={runAnalysis} disabled={analysisBlocked || !validRows.length || busy}>{busy ? <LoaderCircle className="lab-spin" aria-hidden="true" /> : <FlaskConical aria-hidden="true" />}{busy ? `Analyzing ${completed} / ${rows.length}` : 'Run bulk analysis'}</button></div>
      {validation.map((item) => <p className="lab-validation-message" role="status" key={item}><CircleHelp aria-hidden="true" />{item}</p>)}
    </PrismCardContent></PrismCard>
    <PrismCard><PrismCardHeader><p className="eyebrow">VALIDATION & EVALUATION</p><PrismCardTitle>Dataset overview</PrismCardTitle></PrismCardHeader><PrismCardContent>
      {!rows.length ? <div className="lab-empty lab-empty-short" role="status"><strong>No dataset loaded</strong><span>Load the demo CSV or select a local file to validate it.</span></div> : <><div className="lab-bulk-metrics"><div><span>Rows found</span><strong>{rows.length}</strong></div><div><span>Usable requests</span><strong>{validRows.length}</strong></div><div><span>Reference labels</span><strong>{labeled} <small>({coverage}%)</small></strong></div></div>
        <div className="lab-label-coverage"><div className="lab-progress-meta"><span>Evaluation coverage</span><strong>{labeled} / {rows.length} labeled</strong></div><div className="lab-progress-track" role="progressbar" aria-label="Reference label coverage" aria-valuemin={0} aria-valuemax={rows.length} aria-valuenow={labeled}><span style={{ width: `${coverage}%` }} /></div><p>Only valid, mapped reference labels are included in evaluation.</p></div>
        {predictions && <div className="lab-evaluation" aria-live="polite"><div className="lab-eval-heading"><strong>Reference-labeled evaluation</strong><span>MOCK FIXTURE · NOT MODEL EVIDENCE</span></div><div className="lab-eval-metrics"><div><span>Evaluated</span><strong>{evalRows.length}</strong></div><div><span>Correct</span><strong>{correct}</strong></div><div><span>Fixture agreement</span><strong>{evalRows.length ? `${Math.round(correct / evalRows.length * 100)}%` : 'N/A'}</strong></div></div><p>Agreement is shown only for mock fixture output and must not be interpreted as model accuracy.</p></div>}
        <div className="lab-table-wrap"><table className="prism-table lab-bulk-table"><caption className="sr-only">Bulk analysis predictions with reference labels</caption><thead><tr><th scope="col">Row</th><th scope="col">Request preview</th><th scope="col">Reference label</th><th scope="col">Mock prediction</th></tr></thead><tbody>{rows.slice(0, 20).map((row, index) => { const prediction = predictions?.[index]; return <tr key={row.id}><td>{row.id}</td><td><code>{row.request.slice(0, 68) || '—'}</code></td><td>{row.reference ? <span className={`lab-class-pill ${row.reference === 'Malicious' ? 'is-malicious' : 'is-legitimate'}`}>{row.reference}</span> : <span className="lab-not-labeled">Not labeled</span>}</td><td>{prediction ? <span className={`lab-class-pill ${prediction.classification === 'Malicious' ? 'is-malicious' : 'is-legitimate'}`}>{prediction.classification}</span> : <span className="lab-not-labeled">{busy ? 'Queued' : '—'}</span>}</td></tr>})}</tbody></table></div>{rows.length > 20 && <p className="lab-format-hint">Showing first 20 of {rows.length} rows in this preview.</p>}</>}
    </PrismCardContent></PrismCard>
  </div>
}

export function TestingLab() {
  const { selectedModel, unavailableReason } = useContext(ModelSelectionContext)
  const analysisBlocked = unavailableReason !== null
  const [mode, setMode] = useState<Mode>('manual')
  return <div className="page-stack lab-page">
    <header className="page-heading lab-page-heading"><div><p className="eyebrow">PRISM WORKSPACE / ANALYSIS</p><h1 tabIndex={-1}>Testing Lab</h1><p className="lab-lede">Explore request analysis workflows with clearly labeled local demo fixtures.</p></div><div className="lab-model-summary"><span>Selected model</span><strong>{selectedModel?.label ?? 'See workspace selector'}</strong><small>{unavailableReason ?? (selectedModel?.status === 'ready' && selectedModel.source === 'mock' ? 'Development mock' : 'Trained model')}</small></div></header>
    <MockNotice />
    <div className="lab-mode-tabs" role="tablist" aria-label="Testing mode" onKeyDown={(event) => { const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')); const current = buttons.indexOf(document.activeElement as HTMLButtonElement); const next = event.key === 'ArrowRight' ? (current + 1) % buttons.length : event.key === 'ArrowLeft' ? (current - 1 + buttons.length) % buttons.length : event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : -1; if (next >= 0) { event.preventDefault(); buttons[next].focus(); setMode(buttons[next].id.replace('lab-tab-', '') as Mode) } }}>
      {modeItems.map((item) => <button type="button" role="tab" id={`lab-tab-${item.id}`} aria-selected={mode === item.id} aria-controls="lab-mode-panel" tabIndex={mode === item.id ? 0 : -1} className={`lab-mode-tab ${mode === item.id ? 'is-active' : ''}`} key={item.id} onClick={() => setMode(item.id)}><span>{item.label}</span><small>{item.detail}</small></button>)}
    </div>
    <section id="lab-mode-panel" role="tabpanel" aria-labelledby={`lab-tab-${mode}`} tabIndex={0}>{mode === 'manual' ? <ManualMode analysisBlocked={analysisBlocked} /> : mode === 'simulation' ? <SimulationMode analysisBlocked={analysisBlocked} /> : <BulkMode analysisBlocked={analysisBlocked} />}</section>
    <p className="lab-contract-note"><AlertCircle aria-hidden="true" /><span>Analysis results on this page are generated by the frontend fixture service.</span></p>
  </div>
}
