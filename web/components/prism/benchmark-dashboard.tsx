'use client'

import { useState } from 'react'
import { AlertTriangle, ArrowDownToLine, ArrowRight, BookOpen, Database, FileCode2, FlaskConical, Gauge, Info, RefreshCw, ShieldCheck } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { benchmarkModels, type BenchmarkModelId, type BenchmarkSnapshot } from '@/lib/prism/benchmark-service'
import { ErrorState, LoadingState, StatusIndicator } from '@/components/prism/status-indicator'

const sections = [
  { id: 'comparison', label: 'Comparison' },
  { id: 'model-details', label: 'Model details' },
  { id: 'experiments', label: 'Experiments & evidence' },
]

function showValue(value: number | null | undefined, digits = 3, suffix = '') {
  return value == null || !Number.isFinite(value) ? 'N/A' : `${value.toFixed(digits)}${suffix}`
}

function showPercent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? 'N/A' : `${(value * 100).toFixed(1)}%`
}

function ComparisonCharts({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  const testMetrics = [
    ['Accuracy', 'accuracy'], ['Precision', 'precision'], ['Recall', 'recall'], ['F1', 'f1'],
  ] as const
  const testIdentityIsComplete = Boolean(snapshot.split.testId && snapshot.dataset.revision && snapshot.bundle.id && snapshot.bundle.featureSchema && snapshot.bundle.labelSchema && snapshot.protocol.summary)
  const hasComparableTest = snapshot.state === 'ready' && testIdentityIsComplete && benchmarkModels.every(({ id }) => snapshot.models[id].source === 'trained' && snapshot.models[id].revision && snapshot.models[id].test)
  if (!hasComparableTest) return <PanelState title="Comparison charts unavailable" detail="The common held-out split and matching model revisions are not verified. Combined charts are withheld until comparable evidence is installed." />
  const chartData = testMetrics.map(([metric, key]) => ({ metric, ...Object.fromEntries(benchmarkModels.map(({ id }) => [id, snapshot.models[id].test?.[key] ?? null])) }))
  return <div className="benchmark-chart-block"><div className="benchmark-subheading"><h3>Held-out classification metrics</h3><p>Proportion · common frozen test split · exact values are in the table</p></div><div className="benchmark-chart" role="img" aria-label="Grouped comparison of held-out accuracy, precision, recall, and F1 for the three models. Exact values are provided in the comparison table."><ResponsiveContainer width="100%" height="100%"><BarChart data={chartData} margin={{ top: 10, right: 14, bottom: 2, left: -10 }} accessibilityLayer><CartesianGrid stroke="var(--prism-color-hairline)" vertical={false} /><XAxis dataKey="metric" tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} /><YAxis domain={[0, 1]} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 10 }} /><Tooltip contentStyle={{ background: 'var(--prism-color-surface-raised)', border: '1px solid var(--prism-color-hairline-strong)', borderRadius: 8, color: 'var(--prism-color-ink)' }} formatter={(value) => [showPercent(typeof value === 'number' ? value : null)]} /><Bar dataKey="logistic_regression" name="Logistic Regression" fill="var(--prism-color-chart-logistic-regression)" radius={[3, 3, 0, 0]} /><Bar dataKey="decision_tree" name="Decision Tree" fill="var(--prism-color-chart-decision-tree)" radius={[3, 3, 0, 0]} /><Bar dataKey="ann" name="Artificial Neural Network" fill="var(--prism-color-chart-artificial-neural-network)" radius={[3, 3, 0, 0]} /></BarChart></ResponsiveContainer></div><ModelKey /></div>
}

function EvidenceValue({ value }: { value: string | number | null }) {
  return <span className={value == null ? 'benchmark-missing' : ''}>{value ?? 'Not recorded'}</span>
}

function PanelState({ title, detail, action }: { title: string; detail: string; action?: React.ReactNode }) {
  return <div className="benchmark-state"><Info aria-hidden="true" /><strong>{title}</strong><p>{detail}</p>{action}</div>
}

function ModelKey() {
  return <ul className="benchmark-model-key" aria-label="Model color and line key">
    {benchmarkModels.map((model) => <li className={`model-key-${model.id}`} key={model.id}><span aria-hidden="true" />{model.name}</li>)}
  </ul>
}

function DataTable({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  return <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable comparison table">
    <table className="benchmark-table">
      <caption className="sr-only">Model comparison. Validation and held-out test metrics are separate. All unavailable metrics are N/A.</caption>
      <thead><tr><th scope="col">Model</th><th scope="colgroup" colSpan={4}>Validation · selection only</th><th scope="colgroup" colSpan={8}>Held-out test · final evaluation</th></tr>
        <tr><th scope="col">Classifier</th><th scope="col">Macro F1</th><th scope="col">FPR</th><th scope="col">Attack recall</th><th scope="col">Latency</th><th scope="col">Accuracy</th><th scope="col">Precision</th><th scope="col">Recall</th><th scope="col">F1</th><th scope="col">Macro F1</th><th scope="col">Weighted F1</th><th scope="col">FPR</th><th scope="col">FNR</th></tr></thead>
      <tbody>{benchmarkModels.map((model) => {
        const result = snapshot.models[model.id]
        return <tr key={model.id} className={`benchmark-row-${model.id}`}><th scope="row"><span className="benchmark-model-name"><i aria-hidden="true" />{model.name}</span><small>{result.revision ? `Revision ${result.revision}` : 'Revision not verified'}</small></th>
          <td>{showValue(result.validation?.macroF1)}</td><td>{showPercent(result.validation?.falsePositiveRate)}</td><td>{showPercent(result.validation?.attackRecall)}</td><td>{showValue(result.validation?.inferenceLatencyMs, 2, ' ms')}</td>
          <td>{showPercent(result.test?.accuracy)}</td><td>{showPercent(result.test?.precision)}</td><td>{showPercent(result.test?.recall)}</td><td>{showPercent(result.test?.f1)}</td><td>{showValue(result.test?.macroF1, 3)}</td><td>{showValue(result.test?.weightedF1, 3)}</td><td>{showPercent(result.test?.falsePositiveRate)}</td><td>{showPercent(result.test?.falseNegativeRate)}</td>
        </tr>
      })}</tbody>
    </table>
  </div>
}

function Provenance({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  const metadata = [
    ['Dataset', snapshot.dataset.name], ['Dataset revision', snapshot.dataset.revision], ['Bundle ID', snapshot.bundle.id],
    ['Validation split · n', snapshot.split.validationId ? `${snapshot.split.validationId} · ${snapshot.split.validationCount ?? 'N/A'}` : null],
    ['Held-out test split · n', snapshot.split.testId ? `${snapshot.split.testId} · ${snapshot.split.testCount ?? 'N/A'}` : null],
    ['Feature schema', snapshot.bundle.featureSchema], ['Label schema', snapshot.bundle.labelSchema], ['Seed', snapshot.split.seed],
    ['Measurement protocol', snapshot.protocol.summary], ['Hardware', snapshot.protocol.hardware], ['Software versions', snapshot.protocol.software],
    ['Training cohort', snapshot.protocol.trainingCohort], ['Cleaning summary', snapshot.dataset.cleaning], ['Duplicate grouping', snapshot.dataset.groupSummary],
  ] as const
  return <section className="benchmark-panel" aria-labelledby="provenance-title">
    <div className="benchmark-panel-heading"><div><p className="eyebrow">DATASET & MEASUREMENT CONTEXT</p><h2 id="provenance-title">Evidence provenance</h2></div><Database aria-hidden="true" /></div>
    <dl className="benchmark-provenance-grid">{metadata.map(([label, value]) => <div key={label}><dt>{label}</dt><dd><EvidenceValue value={value} /></dd></div>)}</dl>
    <p className="benchmark-footnote">Model selection uses validation macro F1. The held-out test set is reserved for final comparison; test outcomes do not determine the recommendation.</p>
  </section>
}

function PerformancePanel({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  const metrics: Array<[string, (id: BenchmarkModelId) => string]> = [
    ['Training wall time', (id: BenchmarkModelId) => showValue(snapshot.models[id].performance?.trainingSeconds, 2, ' s')],
    ['Inference latency', (id: BenchmarkModelId) => showValue(snapshot.models[id].performance?.inferenceLatencyMs, 2, ' ms')],
    ['Throughput', (id: BenchmarkModelId) => showValue(snapshot.models[id].performance?.throughputRps, 2, ' req/s')],
    ['Model size', (id: BenchmarkModelId) => showValue(snapshot.models[id].performance?.modelSizeBytes, 0, ' bytes')],
    ['Training peak memory', (id: BenchmarkModelId) => showValue(snapshot.models[id].performance?.peakMemoryBytes, 0, ' bytes')],
  ]
  return <section className="benchmark-panel" aria-labelledby="performance-title">
    <div className="benchmark-panel-heading"><div><p className="eyebrow">COMPUTATIONAL PERFORMANCE</p><h2 id="performance-title">Measured cost & throughput</h2><p>Timing scope and hardware are shown above when recorded.</p></div><Gauge aria-hidden="true" /></div>
    <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable computational performance table"><table className="benchmark-table benchmark-performance-table"><caption className="sr-only">Computational measurements by model</caption><thead><tr><th scope="col">Measurement</th>{benchmarkModels.map((m) => <th key={m.id} scope="col">{m.name}</th>)}</tr></thead><tbody>{metrics.map(([label, value]) => <tr key={label}><th scope="row">{label}</th>{benchmarkModels.map((m) => <td key={m.id}>{value(m.id)}</td>)}</tr>)}</tbody></table></div>
    <p className="benchmark-footnote">Inference latency should include preprocessing and prediction, excluding HTTP transport and storage. Throughput is measured independently from any request scheduling rate.</p>
  </section>
}

function DetailPanel({ snapshot, modelId, onModelChange }: { snapshot: BenchmarkSnapshot; modelId: BenchmarkModelId; onModelChange: (model: BenchmarkModelId) => void }) {
  const model = benchmarkModels.find((item) => item.id === modelId)!
  const evidence = snapshot.models[modelId]
  return <section id="model-details" className="benchmark-panel benchmark-anchor" aria-labelledby="details-title">
    <div className="benchmark-panel-heading"><div><p className="eyebrow">PER-CLASS EVALUATION</p><h2 id="details-title">Model details</h2><p>Focused model evidence changes here only; it does not change the workspace model selection.</p></div><ShieldCheck aria-hidden="true" /></div>
    <div className="benchmark-detail-controls"><label htmlFor="benchmark-model-detail">Focused classifier</label><select id="benchmark-model-detail" value={modelId} onChange={(event) => onModelChange(event.target.value as BenchmarkModelId)}>{benchmarkModels.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select><span className={`benchmark-model-chip model-key-${modelId}`}><i aria-hidden="true" />{model.name}</span></div>
    {!evidence.test ? <PanelState title="Per-class results unavailable" detail="Verified label order, reference support, per-class metrics, and confusion counts require matching held-out evidence. No classes or counts are invented." /> : <>
      <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable per-class metrics"><table className="benchmark-table"><caption className="sr-only">Per-class precision, recall, F1 and support</caption><thead><tr><th scope="col">Reference class</th><th scope="col">Precision</th><th scope="col">Recall</th><th scope="col">F1</th><th scope="col">Support</th></tr></thead><tbody>{evidence.classes.map((row) => <tr key={row.name}><th scope="row">{row.name}</th><td>{showValue(row.precision)}</td><td>{showValue(row.recall)}</td><td>{showValue(row.f1)}</td><td>{row.support.toLocaleString()}</td></tr>)}</tbody></table></div>
      <ConfusionMatrix classes={evidence.classes} />
    </>}
  </section>
}

function ConfusionMatrix({ classes }: { classes: Array<{ name: string; support: number; confusion: number[] }> }) {
  if (!classes.length) return <PanelState title="Confusion matrix unavailable" detail="A verified label schema and actual-by-predicted counts are not present in the installed evidence." />
  return <div className="benchmark-matrix-section"><div className="benchmark-subheading"><h3>Confusion matrix</h3><p>Actual classes in rows · predicted classes in columns · cells show count and row share</p></div>
    <div className="benchmark-matrix-scroll" tabIndex={0} aria-label="Scrollable confusion matrix"><table className="benchmark-matrix"><caption className="sr-only">Actual-by-predicted confusion matrix showing counts and actual-row percentages</caption><thead><tr><th scope="col">Actual \ Predicted</th>{classes.map((item) => <th scope="col" key={item.name}>{item.name}</th>)}</tr></thead><tbody>{classes.map((actual, rowIndex) => <tr key={actual.name}><th scope="row">{actual.name}</th>{classes.map((predicted, columnIndex) => { const count = actual.confusion[columnIndex]; const share = actual.support ? count / actual.support : null; const bucket = share === null ? 'na' : share === 0 ? '0' : share <= .25 ? '1' : share <= .5 ? '2' : share <= .75 ? '3' : '4'; return <td key={predicted.name} data-bucket={bucket} aria-label={`${actual.name} predicted ${predicted.name}: ${count} (${share === null ? 'N/A' : `${(share * 100).toFixed(1)} percent`})`}><strong>{count}</strong><span>{share === null ? 'N/A' : `${(share * 100).toFixed(1)}%`}</span></td> })}</tr>)}</tbody></table></div>
    <div className="benchmark-matrix-summary"><span>False-positive rate: <strong>N/A</strong> · false-negative rate: <strong>N/A</strong></span><span>Attack classes are grouped against legitimate references when the verified label map is installed.</span></div>
  </div>
}

function ExperimentsPanel({ snapshot }: { snapshot: BenchmarkSnapshot }) {
  const icons = { notebook: BookOpen, script: FileCode2, results: ArrowDownToLine, instructions: FlaskConical }
  return <section id="experiments" className="benchmark-panel benchmark-anchor" aria-labelledby="experiments-title">
    <div className="benchmark-panel-heading"><div><p className="eyebrow">REPRODUCIBLE METHODS</p><h2 id="experiments-title">Experiments & local evidence</h2><p>Experiment outputs, run instructions, and files are read from an explicit local evidence index.</p></div><FlaskConical aria-hidden="true" /></div>
    <div className="benchmark-experiment-list">{snapshot.experiments.map((experiment) => <article className="benchmark-experiment" key={experiment.id}><div className="benchmark-experiment-top"><div><span className="benchmark-experiment-model">{experiment.modelId === 'shared' ? 'DATASET & SPLITS' : benchmarkModels.find((m) => m.id === experiment.modelId)?.name}</span><h3>{experiment.title}</h3></div><StatusIndicator status="unknown" label="Unavailable" /></div><dl><div><dt>Variable changed</dt><dd>{experiment.changed}</dd></div><div><dt>Evaluation split</dt><dd>{experiment.split ?? 'Not recorded'}</dd></div></dl><PanelState title="No indexed results" detail={experiment.note} /></article>)}</div>
    <div className="benchmark-file-heading"><div><h3>Local evidence library</h3><p>Only indexed local paths can be opened or downloaded. No external links are used.</p></div></div>
    <ul className="benchmark-file-list">{snapshot.files.map((file) => { const Icon = icons[file.kind]; return <li key={file.id}><Icon aria-hidden="true" /><span><strong>{file.label}</strong><small>{file.location ?? 'No indexed local file'}</small></span><button type="button" disabled aria-describedby={`file-${file.id}-status`}><ArrowRight aria-hidden="true" />Unavailable</button><span id={`file-${file.id}-status`} className="sr-only">This file is not available in the installed evidence index.</span></li> })}</ul>
    <p className="benchmark-footnote">To restore evidence, install a validated benchmark bundle and publish its matching evidence index. Exact download routes and schemas remain pending D7.</p>
  </section>
}

function matchingValidationModels(snapshot: BenchmarkSnapshot) {
  const identityIsComplete = Boolean(snapshot.split.validationId && snapshot.dataset.revision && snapshot.bundle.id && snapshot.bundle.featureSchema && snapshot.bundle.labelSchema && snapshot.protocol.summary)
  if (!identityIsComplete || !['ready', 'partial'].includes(snapshot.state)) return []
  const evidence = benchmarkModels.map(({ id }) => snapshot.models[id])
  if (evidence.some((model) => model.source !== 'trained' || !model.revision || model.validation?.macroF1 == null)) return []
  return evidence
}

function recommendationNames(snapshot: BenchmarkSnapshot) {
  const evidence = matchingValidationModels(snapshot)
  if (!evidence.length) return null
  const highest = Math.max(...evidence.map((model) => model.validation!.macroF1))
  return benchmarkModels.filter(({ id }) => snapshot.models[id].validation?.macroF1 === highest).map(({ name }) => name)
}

export function BenchmarkDashboard({ initialSnapshot }: { initialSnapshot: BenchmarkSnapshot }) {
  const [focusedModel, setFocusedModel] = useState<BenchmarkModelId>('logistic_regression')
  const [snapshot, setSnapshot] = useState(initialSnapshot)
  const [loading, setLoading] = useState(false)
  const [readError, setReadError] = useState<string | null>(null)

  async function checkEvidenceAgain() {
    setLoading(true)
    setReadError(null)
    try {
      const response = await import('@/lib/prism/benchmark-service').then(({ getBenchmarkSnapshot }) => getBenchmarkSnapshot())
      setSnapshot(response)
    } catch {
      setReadError('The evidence source could not be read. No stored evidence has been changed.')
    } finally {
      setLoading(false)
    }
  }

  const recommended = recommendationNames(snapshot)
  const recommendationAvailable = recommended !== null
  const recommendationLabel = recommended?.length === 1 ? recommended[0] : recommended?.join(' · tied with ')
  return <div className="page-stack benchmark-page">
    <header className="page-heading benchmark-heading"><div><p className="eyebrow">MODEL EVALUATION · LOCAL EVIDENCE</p><h1 tabIndex={-1}>Model Benchmark</h1><p>Compare validation selection evidence, held-out outcomes, computational cost, and reproducible experiments.</p></div><StatusIndicator status="warning" label="Development mock fixture" /></header>

    <div className="benchmark-source-banner" role="note"><AlertTriangle aria-hidden="true" /><p><strong>Mock fixture · not trained-model evidence.</strong> This screen uses a replaceable local fixture. It contains no trained scores or measured experiment results; all missing evidence is shown as unavailable.</p><button type="button" onClick={checkEvidenceAgain} disabled={loading}><RefreshCw aria-hidden="true" />{loading ? 'Checking…' : 'Check evidence again'}</button></div>

    {loading && <div className="benchmark-read-state"><LoadingState label="Checking local benchmark evidence" detail="Reading the replaceable evidence adapter." /></div>}
    {readError && <ErrorState title="Benchmark evidence could not be read" detail={readError} action={<button className="benchmark-link-button" type="button" onClick={checkEvidenceAgain}>Retry evidence check</button>} />}

    <nav className="benchmark-section-nav" aria-label="On this page">{sections.map((section) => <a key={section.id} href={`#${section.id}`}>{section.label}</a>)}</nav>

    <section className="benchmark-recommendation" aria-labelledby="recommendation-title"><div className="benchmark-recommendation-icon"><Info aria-hidden="true" /></div><div><p className="eyebrow">VALIDATION-ONLY SELECTION</p><h2 id="recommendation-title">{recommendationAvailable ? `Validation recommendation · ${recommendationLabel}` : 'Recommendation withheld'}</h2><p>{recommendationAvailable ? 'Ranked by matching validation macro F1 only. The held-out test results remain separate and do not select the model.' : 'Comparable matching validation macro F1, split membership, protocol, and all installed trained-model revisions cannot be verified. No model is ranked.'}</p></div><span className="benchmark-recommendation-value">{recommendationAvailable ? 'Validation macro F1' : 'No ranking'}</span></section>

    <section className="benchmark-panel benchmark-anchor" id="comparison" aria-labelledby="comparison-title"><div className="benchmark-panel-heading"><div><p className="eyebrow">COMPARISON · VALIDATION ≠ TEST</p><h2 id="comparison-title">Three models, separate evaluation splits</h2><p>Validation supports model selection. Held-out results are reported independently and are never used to choose the recommendation.</p></div><ArrowRight aria-hidden="true" /></div>
      <ModelKey />
      <div className="benchmark-split-labels"><div><span>VALIDATION · MODEL SELECTION</span><small>{snapshot.split.validationId ?? 'Split ID not verified'}{snapshot.split.validationCount != null ? ` · n=${snapshot.split.validationCount.toLocaleString()}` : ''}</small></div><div><span>HELD-OUT TEST · FINAL EVALUATION</span><small>{snapshot.split.testId ?? 'Split ID not verified'}{snapshot.split.testCount != null ? ` · n=${snapshot.split.testCount.toLocaleString()}` : ''}</small></div></div>
      {snapshot.state === 'error' ? <ErrorState title="Benchmark evidence could not be read" detail={snapshot.stateReason} action={<button className="benchmark-link-button" type="button" onClick={checkEvidenceAgain}>Retry</button>} /> : <>
        <DataTable snapshot={snapshot} />
        <ComparisonCharts snapshot={snapshot} />
        <div className="benchmark-definitions"><p><strong>Definitions.</strong> Attack FPR = legitimate references predicted malicious / all legitimate references. Attack FNR = malicious references predicted legitimate / all malicious references. Macro F1 weights included classes equally; weighted F1 uses reference support.</p><p>Undefined values are <strong>N/A</strong>. No values are estimated from prediction activity or development fixtures.</p></div>
        {snapshot.state !== 'ready' && <PanelState title={snapshot.state === 'empty' ? 'Benchmark results unavailable' : 'No comparable benchmark results installed'} detail={snapshot.stateReason} action={<button className="benchmark-link-button" type="button" onClick={checkEvidenceAgain} disabled={loading}>Check evidence again</button>} />}
      </> }
    </section>

    <div className="benchmark-two-column"><Provenance snapshot={snapshot} /><PerformancePanel snapshot={snapshot} /></div>
    <DetailPanel snapshot={snapshot} modelId={focusedModel} onModelChange={setFocusedModel} />
    <ExperimentsPanel snapshot={snapshot} />
  </div>
}
