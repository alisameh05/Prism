'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowRight,
  CheckCircle2,
  CircleX,
  Database,
  FlaskConical,
  Gauge,
  Info,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  BenchmarkApiError,
  benchmarkModels,
  deriveBenchmarkView,
  downloadEvidenceFile,
  fetchBenchmarkSnapshot,
  type BenchmarkClass,
  type BenchmarkComputationalMetricKey,
  type BenchmarkConfusionMatrix,
  type BenchmarkEvidenceFile,
  type BenchmarkExperimentRecord,
  type BenchmarkHeldOutProtocol,
  type BenchmarkModelId,
  type BenchmarkReason,
  type BenchmarkView,
  type EvidenceStatus,
} from '@/lib/prism/benchmark-service'
import { prismChartAnimation } from '@/components/prism/chart-config'
import { EmptyState, ErrorState, LoadingState, StatusIndicator } from '@/components/prism/status-indicator'

const FOCUSED_MODEL_STORAGE_KEY = 'prism.benchmark.focusedModel'

const sections = [
  { id: 'comparison', label: 'Comparison' },
  { id: 'model-details', label: 'Model details' },
  { id: 'experiments', label: 'Experiments & evidence' },
]

const fourMathStudies = [
  {
    protocol: 'l2-regularization',
    modelLabel: 'Logistic Regression & ANN',
    title: 'Cross-entropy, gradients & L2 regularization',
    variable: 'L2 regularization strength (λ)',
  },
  {
    protocol: 'tree-complexity',
    modelLabel: 'Decision Tree',
    title: 'Entropy, information gain & complexity',
    variable: 'Maximum tree depth & split criteria',
  },
  {
    protocol: 'ann-optimizers',
    modelLabel: 'Artificial Neural Network',
    title: 'Forward pass, backpropagation & optimizer convergence',
    variable: 'Gradient descent vs. Adam optimizer',
  },
  {
    protocol: 'ann-widths',
    modelLabel: 'Artificial Neural Network',
    title: 'Hidden-layer width & convergence',
    variable: 'Hidden-layer width',
  },
] as const

const computationalRows: Array<{
  key: BenchmarkComputationalMetricKey
  label: string
  digits: number
}> = [
  { key: 'training_wall_time', label: 'Training wall time', digits: 3 },
  { key: 'inference_latency', label: 'Inference latency', digits: 3 },
  { key: 'throughput', label: 'Throughput', digits: 1 },
  { key: 'serialized_model_size', label: 'Model size', digits: 0 },
  { key: 'peak_training_ram', label: 'Training peak memory', digits: 0 },
]

export type FileDownloadState =
  | { status: 'idle' }
  | { status: 'downloading' }
  | { status: 'downloaded'; filename: string; contentLength: number }
  | { status: 'failed'; code: string; message: string; unavailable: boolean }

function isBenchmarkModelId(value: string | null): value is BenchmarkModelId {
  return value === 'logistic_regression' || value === 'decision_tree' || value === 'ann'
}

function showValue(value: number | null | undefined, digits = 3, suffix = '') {
  return value == null || !Number.isFinite(value) ? 'N/A' : `${value.toFixed(digits)}${suffix}`
}

function showPercent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? 'N/A' : `${(value * 100).toFixed(1)}%`
}

function statusCue(status: EvidenceStatus) {
  if (status === 'current') return { tone: 'success' as const, label: 'Current' }
  if (status === 'historical') return { tone: 'warning' as const, label: 'Historical' }
  return { tone: 'unknown' as const, label: 'Unavailable' }
}

function modelName(modelId: BenchmarkModelId) {
  return benchmarkModels.find((item) => item.id === modelId)?.name ?? modelId
}

function classLabel(classes: BenchmarkClass[], classId: string) {
  return classes.find((item) => item.class_id === classId)?.display_label ?? classId
}

function formatAveragingLabel(metric: string, averaging: string | null | undefined) {
  if (!averaging) return metric
  return `${averaging.charAt(0).toUpperCase()}${averaging.slice(1)} ${metric}`
}

function formatProtocolSummary(protocol: BenchmarkHeldOutProtocol | null | undefined): string {
  if (!protocol) return 'Protocol not verified'
  const avg = protocol.averaging
  const avgText = avg
    ? `precision=${avg.precision ?? 'N/A'}, recall=${avg.recall ?? 'N/A'}, f1=${avg.f1 ?? 'N/A'}, macro_f1=${avg.macro_f1 ?? 'N/A'}, weighted_f1=${avg.weighted_f1 ?? 'N/A'}`
    : 'averaging N/A'
  return `${protocol.id ?? 'unidentified'} · ${avgText} · undefined=${protocol.undefined_class ?? 'N/A'}`
}

function isEpochSeries(value: unknown): value is Array<Record<string, number>> {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every(
      (item) =>
        Boolean(item) &&
        typeof item === 'object' &&
        !Array.isArray(item) &&
        typeof (item as Record<string, unknown>).epoch === 'number' &&
        Object.values(item as Record<string, unknown>).every((v) => typeof v === 'number' && Number.isFinite(v)),
    )
  )
}

function formatJsonSummary(value: unknown): string {
  if (value === null || value === undefined) return 'N/A'
  if (typeof value === 'number') {
    return Number.isFinite(value) ? (Number.isInteger(value) ? value.toLocaleString() : value.toFixed(4)) : 'N/A'
  }
  if (typeof value === 'string' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return `${value.length} recorded entries`
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${typeof v === 'object' && v !== null ? formatJsonSummary(v) : String(v)}`)
      .join(' · ')
  }
  return String(value)
}

function testSampleCountForView(view: BenchmarkView): number | null {
  const prep = view.datasetPreparation
  if (prep.status === 'current' && prep.record && prep.record.splits.test.split_id === view.raw.split_id) {
    return prep.record.splits.test.size
  }
  return (
    benchmarkModels
      .map(({ id }) => view.models[id].heldOut?.result)
      .find((res) => res?.split_id === view.raw.split_id && res.sample_count != null)?.sample_count ?? null
  )
}

function PanelState({ title, detail, action }: { title: string; detail: string; action?: React.ReactNode }) {
  return (
    <div className="benchmark-state">
      <Info aria-hidden="true" />
      <strong>{title}</strong>
      <p>{detail}</p>
      {action}
    </div>
  )
}

function EvidenceValue({ value }: { value: string | number | null | undefined }) {
  return <span className={value == null ? 'benchmark-missing' : ''}>{value ?? 'Not recorded'}</span>
}

function ModelKey() {
  return (
    <ul className="benchmark-model-key" aria-label="Model color and line key">
      {benchmarkModels.map((model) => (
        <li className={`model-key-${model.id}`} key={model.id}>
          <span aria-hidden="true" />
          {model.name}
        </li>
      ))}
    </ul>
  )
}

function MetricCell({ formatted, reason }: { formatted: string; reason?: BenchmarkReason }) {
  if (formatted !== 'N/A' || !reason) {
    return <td>{formatted}</td>
  }
  return (
    <td title={reason.message}>
      <span className="benchmark-na-value">N/A</span>
      <small className="benchmark-na-reason">{reason.message}</small>
    </td>
  )
}

function EvidenceDownloadControl({
  file,
  fileState,
  onDownload,
  compact = false,
}: {
  file: BenchmarkEvidenceFile | undefined
  fileState: FileDownloadState | undefined
  onDownload: (file: BenchmarkEvidenceFile) => void
  compact?: boolean
}) {
  const unavailable =
    !file ||
    file.availability !== 'available' ||
    !file.url ||
    (fileState?.status === 'failed' && fileState.unavailable)

  if (unavailable) {
    if (compact) {
      return <span className="benchmark-chip-unavailable">{file?.title ?? 'Attachment'} (Unavailable)</span>
    }
    return (
      <button type="button" disabled aria-describedby={`file-${file?.file_id ?? 'missing'}-status`}>
        <ArrowRight aria-hidden="true" />
        Unavailable
      </button>
    )
  }

  return (
    <a
      className={compact ? 'benchmark-chip-link' : 'benchmark-download-link'}
      href={file.url!}
      download
      aria-describedby={compact ? undefined : `file-${file.file_id}-status`}
      onClick={(event) => {
        event.preventDefault()
        if (fileState?.status !== 'downloading') onDownload(file)
      }}
    >
      <ArrowDownToLine aria-hidden="true" />
      {compact ? file.title : fileState?.status === 'downloading' ? 'Downloading…' : 'Download'}
    </a>
  )
}

function ComparisonCharts({ view }: { view: BenchmarkView }) {
  if (!view.heldOutComparison.chartComparable) {
    return (
      <PanelState
        title="Comparison chart withheld"
        detail={
          view.heldOutComparison.reason?.message ??
          'The common held-out split and matching model revisions are not verified. Combined charts are withheld until comparable current evidence is installed.'
        }
      />
    )
  }

  const testMetrics = [
    ['Accuracy', 'accuracy'],
    ['Precision', 'precision'],
    ['Recall', 'recall'],
    ['F1', 'f1'],
  ] as const

  const chartData = testMetrics.map(([metric, key]) => ({
    metric,
    ...Object.fromEntries(
      benchmarkModels.map(({ id }) => [id, view.models[id].heldOut?.result?.metrics[key] ?? null]),
    ),
  }))

  return (
    <div className="benchmark-chart-block">
      <div className="benchmark-subheading">
        <h3>Held-out classification metrics</h3>
        <p>Percentage · common frozen test split ({view.raw.split_id}) · exact values are in the table</p>
      </div>
      <div
        className="benchmark-chart"
        role="img"
        aria-label="Grouped comparison of held-out accuracy, precision, recall, and F1 percentages for the three models. Exact values are provided in the comparison table."
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} margin={{ top: 18, right: 14, bottom: 2, left: -10 }} accessibilityLayer>
            <CartesianGrid stroke="var(--prism-color-hairline)" vertical={false} />
            <XAxis dataKey="metric" tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} />
            <YAxis
              domain={[0, 1]}
              tickLine={false}
              axisLine={false}
              tickFormatter={(value) => `${Math.round(Number(value) * 100)}%`}
              tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }}
            />
            <Tooltip
              contentStyle={{
                background: 'var(--prism-color-surface-raised)',
                border: '1px solid var(--prism-color-hairline-strong)',
                borderRadius: 8,
                color: 'var(--prism-color-ink)',
              }}
              formatter={(value) => [showPercent(typeof value === 'number' ? value : null)]}
            />
            <Bar {...prismChartAnimation} dataKey="logistic_regression" name="Logistic Regression" fill="var(--prism-color-chart-logistic-regression)" radius={[3, 3, 0, 0]}>
              <LabelList dataKey="logistic_regression" position="top" formatter={(v) => showPercent(typeof v === 'number' ? v : null)} fill="var(--prism-color-muted)" fontSize={10} />
            </Bar>
            <Bar {...prismChartAnimation} dataKey="decision_tree" name="Decision Tree" fill="var(--prism-color-chart-decision-tree)" radius={[3, 3, 0, 0]}>
              <LabelList dataKey="decision_tree" position="top" formatter={(v) => showPercent(typeof v === 'number' ? v : null)} fill="var(--prism-color-muted)" fontSize={10} />
            </Bar>
            <Bar {...prismChartAnimation} dataKey="ann" name="Artificial Neural Network" fill="var(--prism-color-chart-artificial-neural-network)" radius={[3, 3, 0, 0]}>
              <LabelList dataKey="ann" position="top" formatter={(v) => showPercent(typeof v === 'number' ? v : null)} fill="var(--prism-color-muted)" fontSize={10} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <ModelKey />
    </div>
  )
}

function HeldOutPerformanceCards({ view }: { view: BenchmarkView }) {
  return (
    <div className="benchmark-summary-cards" aria-label="Held-out model summary cards">
      {benchmarkModels.map(({ id, name }) => {
        const entry = view.models[id]
        const heldOut = entry.heldOut
        const result = heldOut?.result ?? null
        const cue = statusCue(heldOut?.status ?? 'unavailable')
        const revisionMismatch =
          entry.status.installed_revision &&
          entry.status.evidence_revision &&
          entry.status.installed_revision !== entry.status.evidence_revision
        const averaging = result?.protocol?.averaging
        const sourceLabel = entry.status.source ? `${entry.status.source.charAt(0).toUpperCase()}${entry.status.source.slice(1)}` : 'Unverified source'

        return (
          <article key={id} className={`benchmark-summary-card benchmark-row-${id}`}>
            <div className="benchmark-summary-card-head">
              <div>
                <span className="benchmark-model-name">
                  <i aria-hidden="true" />
                  <strong>{name}</strong>
                </span>
                <small>
                  {sourceLabel} · {entry.status.evidence_revision ? `Evidence ${entry.status.evidence_revision}` : 'No evidence revision'}
                  {revisionMismatch ? ` · Installed ${entry.status.installed_revision}` : ''}
                </small>
              </div>
              <StatusIndicator status={cue.tone} label={cue.label} compact />
            </div>
            {result ? (
              <dl className="benchmark-summary-metrics">
                <div><dt>Accuracy</dt><dd>{showPercent(result.metrics.accuracy)}</dd></div>
                <div><dt>{formatAveragingLabel('precision', averaging?.precision)}</dt><dd>{showPercent(result.metrics.precision)}</dd></div>
                <div><dt>{formatAveragingLabel('recall', averaging?.recall)}</dt><dd>{showPercent(result.metrics.recall)}</dd></div>
                <div><dt>{formatAveragingLabel('F1', averaging?.f1)}</dt><dd>{showPercent(result.metrics.f1)}</dd></div>
              </dl>
            ) : (
              <p className="benchmark-card-unavailable">
                {heldOut?.reason?.message ?? 'Held-out summary unavailable for this classifier.'}
              </p>
            )}
          </article>
        )
      })}
    </div>
  )
}

function DataTable({ view }: { view: BenchmarkView }) {
  return (
    <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable comparison table">
      <table className="benchmark-table">
        <caption className="sr-only">
          Model comparison. Validation and held-out test metrics are separate. All unavailable metrics are N/A with their reason.
        </caption>
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="colgroup" colSpan={4}>Validation · selection only</th>
            <th scope="colgroup" colSpan={8}>Held-out test · final evaluation</th>
          </tr>
          <tr>
            <th scope="col">Classifier</th>
            <th scope="col" className="is-numeric">Macro F1</th>
            <th scope="col" className="is-numeric">FPR</th>
            <th scope="col" className="is-numeric">Attack recall</th>
            <th scope="col" className="is-numeric">Latency</th>
            <th scope="col" className="is-numeric">Accuracy</th>
            <th scope="col" className="is-numeric">Precision</th>
            <th scope="col" className="is-numeric">Recall</th>
            <th scope="col" className="is-numeric">F1</th>
            <th scope="col" className="is-numeric">Macro F1</th>
            <th scope="col" className="is-numeric">Weighted F1</th>
            <th scope="col" className="is-numeric">FPR</th>
            <th scope="col" className="is-numeric">FNR</th>
          </tr>
        </thead>
        <tbody>
          {benchmarkModels.map((model) => {
            const entry = view.models[model.id]
            const val = entry.validation
            const test = entry.heldOut?.result
            const sourceText = entry.status.source ? `${entry.status.source} · ` : ''
            const mismatch =
              !entry.status.evidence_is_current &&
              entry.status.installed_revision &&
              entry.status.evidence_revision
                ? ` · installed ${entry.status.installed_revision}`
                : ''

            return (
              <tr key={model.id} className={`benchmark-row-${model.id}`}>
                <th scope="row">
                  <span className="benchmark-model-name">
                    <i aria-hidden="true" />
                    {model.name}
                  </span>
                  <small>
                    {entry.status.evidence_revision
                      ? `${sourceText}evidence ${entry.status.evidence_revision}${mismatch}`
                      : 'Revision not verified'}
                  </small>
                </th>
                <MetricCell formatted={showValue(val?.macro_f1)} reason={val?.metric_reasons.macro_f1} />
                <MetricCell formatted={showPercent(val?.false_positive_rate)} reason={val?.metric_reasons.false_positive_rate} />
                <MetricCell formatted={showPercent(val?.attack_recall)} reason={val?.metric_reasons.attack_recall} />
                <MetricCell formatted={showValue(val?.inference_latency_ms, 2, ' ms')} reason={val?.metric_reasons.inference_latency_ms} />
                <MetricCell formatted={showPercent(test?.metrics.accuracy)} reason={test?.metric_reasons.accuracy} />
                <MetricCell formatted={showPercent(test?.metrics.precision)} reason={test?.metric_reasons.precision} />
                <MetricCell formatted={showPercent(test?.metrics.recall)} reason={test?.metric_reasons.recall} />
                <MetricCell formatted={showPercent(test?.metrics.f1)} reason={test?.metric_reasons.f1} />
                <MetricCell formatted={showValue(test?.metrics.macro_f1, 3)} reason={test?.metric_reasons.macro_f1} />
                <MetricCell formatted={showValue(test?.metrics.weighted_f1, 3)} reason={test?.metric_reasons.weighted_f1} />
                <MetricCell formatted={showPercent(test?.metrics.attack_false_positive_rate)} reason={test?.metric_reasons.attack_false_positive_rate} />
                <MetricCell formatted={showPercent(test?.metrics.attack_false_negative_rate)} reason={test?.metric_reasons.attack_false_negative_rate} />
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Provenance({ view }: { view: BenchmarkView }) {
  const valEntries = benchmarkModels.flatMap(({ id, name }) => {
    const val = view.models[id].validation
    return val ? [{ name, val }] : []
  })
  const compEntries = benchmarkModels.flatMap(({ id, name }) => {
    const comp = view.models[id].computational
    return comp.record ? [{ name, record: comp.record }] : []
  })

  const prep = view.datasetPreparation
  const prepRecord = prep.record
  const firstExperiment = view.experiments.records[0]?.record ?? null

  const validationSplits = [...new Set(valEntries.map(({ val }) => `${val.split_id ?? 'unverified'} (n=${val.sample_count.toLocaleString()})`))]
  const validationLabel = validationSplits.length === 1
    ? validationSplits[0]
    : validationSplits.length > 1
      ? valEntries.map(({ name, val }) => `${name}: ${val.split_id ?? 'N/A'} (n=${val.sample_count})`).join(' · ')
      : prep.status === 'current' && prepRecord
        ? `${prepRecord.splits.validation.split_id} · n=${prepRecord.splits.validation.size.toLocaleString()}`
        : null

  const testSampleCount = testSampleCountForView(view)
  const testLabel = `${view.raw.split_id}${testSampleCount != null ? ` · n=${testSampleCount.toLocaleString()}` : ''}`

  const valProtocols = [...new Set(valEntries.map(({ val }) => (
    val.protocol ? `${val.protocol.averaging} · undefined=${val.protocol.undefined_class}` : 'unverified'
  )))]
  const timingCounts = [...new Set(valEntries.map(({ val }) => val.measurement_conditions.timing_sample_count))]
  const validationHardware = [...new Set(valEntries.map(({ val }) => val.measurement_conditions.hardware))]
  const compHardware = [...new Set(compEntries.map(({ record }) => record.measurement_conditions.hardware))]
  const hardwareSummary = [...new Set([...validationHardware, ...compHardware])].join(' · ') || null

  const validationTiming = [...new Set(valEntries.map(({ val }) => val.measurement_conditions.timing_protocol))]
  const compTiming = [...new Set(compEntries.map(({ record }) => record.measurement_conditions.timing_protocol))]
  const timingSummary = [...new Set([...validationTiming, ...compTiming])].join(' · ') || null

  const softwareMaps = [
    ...valEntries.map(({ val }) => val.measurement_conditions.software_versions),
    ...compEntries.map(({ record }) => record.measurement_conditions.software_versions),
  ]
  const softwareStrings = [...new Set(softwareMaps.map((m) => Object.entries(m).map(([k, v]) => `${k} ${v}`).join(', ')))]

  const metadata: Array<[string, string | number | null]> = [
    ['Dataset revision', view.raw.dataset_revision],
    ['Bundle ID', view.raw.bundle_id],
    ['Validation split · n', validationLabel],
    ['Validation protocol', valProtocols.length > 0 ? valProtocols.join(' · ') : null],
    ['Validation timed samples', timingCounts.length > 0 ? timingCounts.map((c) => c.toLocaleString()).join(' / ') : null],
    ['Held-out test split · n', testLabel],
    ['Feature schema', `v${view.raw.feature_schema_version} · ${view.raw.feature_names.length} features`],
    ['Label schema', `v${view.raw.label_schema_version} · ${view.classes.length} classes`],
    ['Seed', firstExperiment ? firstExperiment.seed : null],
    ['Timing protocol', timingSummary],
    ['Hardware', hardwareSummary],
    ['Software versions', softwareStrings.length > 0 ? softwareStrings.join(' · ') : null],
    ['Training cohort', prep.status === 'current' && prepRecord?.splits.train ? `${prepRecord.splits.train.split_id} · n=${prepRecord.splits.train.size.toLocaleString()}` : null],
    ['Cleaning summary', prepRecord?.cleaning ? `${prep.status === 'historical' ? '(Historical) ' : ''}${formatJsonSummary(prepRecord.cleaning)}` : null],
    ['Duplicate grouping', prepRecord?.duplicate_grouping ? `${prep.status === 'historical' ? '(Historical) ' : ''}${formatJsonSummary(prepRecord.duplicate_grouping)}` : null],
  ]

  return (
    <section className="benchmark-panel" aria-labelledby="provenance-title">
      <div className="benchmark-panel-heading">
        <div>
          <p className="eyebrow">DATASET & MEASUREMENT CONTEXT</p>
          <h2 id="provenance-title">Evidence provenance</h2>
        </div>
        <Database aria-hidden="true" />
      </div>
      <dl className="benchmark-provenance-grid">
        {metadata.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd><EvidenceValue value={value} /></dd>
          </div>
        ))}
      </dl>
      <p className="benchmark-footnote">
        Model selection uses validation macro F1. The held-out test set is reserved for final comparison; test outcomes do not determine the recommendation.
      </p>
    </section>
  )
}

function PerformancePanel({ view }: { view: BenchmarkView }) {
  const anyAvailable = benchmarkModels.some(({ id }) => view.models[id].computational.record !== null)

  return (
    <section className="benchmark-panel" aria-labelledby="performance-title">
      <div className="benchmark-panel-heading">
        <div>
          <p className="eyebrow">COMPUTATIONAL PERFORMANCE</p>
          <h2 id="performance-title">Measured cost & throughput</h2>
          <p>Training and inference measurements are exported with explicit units, cohorts, statuses, and scope.</p>
        </div>
        <Gauge aria-hidden="true" />
      </div>

      {!anyAvailable ? (
        <PanelState
          title="Computational measurements unavailable"
          detail={
            view.models.logistic_regression.computational.reason?.message ??
            'No computational performance records are installed in this benchmark artifact.'
          }
        />
      ) : (
        <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable computational performance table">
          <table className="benchmark-table benchmark-performance-table">
            <caption className="sr-only">Computational measurements by model</caption>
            <thead>
              <tr>
                <th scope="col">Measurement</th>
                {benchmarkModels.map((m) => {
                  const comp = view.models[m.id].computational
                  return (
                    <th key={m.id} scope="col" className="is-numeric">
                      {m.name}
                      {comp.status === 'historical' ? ' (Historical)' : comp.status === 'unavailable' ? ' (Unavailable)' : ''}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {computationalRows.map(({ key, label, digits }) => (
                <tr key={key}>
                  <th scope="row">{label}</th>
                  {benchmarkModels.map((m) => {
                    const comp = view.models[m.id].computational
                    const metric = comp.record?.metrics[key]
                    if (!metric || !metric.record) {
                      const reasonMsg = metric?.reason?.message ?? comp.reason?.message
                      return (
                        <td key={m.id} title={reasonMsg}>
                          <span className="benchmark-na-value">N/A</span>
                          {reasonMsg && <small className="benchmark-na-reason">{reasonMsg}</small>}
                        </td>
                      )
                    }
                    const rec = metric.record
                    const formatted = rec.value == null ? 'N/A' : `${showValue(rec.value, digits)} ${rec.unit}`
                    const aggregateNotes = Object.entries(rec.aggregates ?? {}).map(([aggName, obs]) => (
                      obs.value != null
                        ? `${aggName} ${showValue(obs.value, digits)} ${rec.unit}`
                        : `${aggName} N/A${obs.reason ? ` (${obs.reason.message})` : ''}`
                    ))
                    const contextNotes = [
                      metric.status !== 'current' ? `${metric.status}` : null,
                      rec.scope,
                      ...aggregateNotes,
                      rec.aggregates_reason?.message,
                      rec.cohort ? `${rec.cohort.split} n=${rec.cohort.sample_count}` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')

                    return (
                      <td key={m.id} title={rec.reason?.message ?? (contextNotes || undefined)}>
                        <span>{formatted}</span>
                        {rec.value == null && rec.reason?.message && (
                          <small className="benchmark-na-reason">{rec.reason.message}</small>
                        )}
                        {contextNotes && <small className="benchmark-na-reason">{contextNotes}</small>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="benchmark-footnote">
        Inference latency includes preprocessing and prediction where scoped, excluding HTTP transport and storage.
      </p>
    </section>
  )
}

function ConfusionMatrix({
  classes,
  matrix,
  attackFpr,
  attackFprReason,
  attackFnr,
  attackFnrReason,
}: {
  classes: BenchmarkClass[]
  matrix: BenchmarkConfusionMatrix
  attackFpr: number | null
  attackFprReason?: BenchmarkReason
  attackFnr: number | null
  attackFnrReason?: BenchmarkReason
}) {
  const zeroSupportReasons = Object.entries(matrix.row_share_reasons)
  return (
    <div className="benchmark-matrix-section">
      <div className="benchmark-subheading">
        <h3>Confusion matrix</h3>
        <p>Actual classes in rows · predicted classes in columns · cells show count and row share</p>
      </div>
      <div className="benchmark-matrix-scroll" tabIndex={0} aria-label="Scrollable confusion matrix">
        <table className="benchmark-matrix">
          <caption className="sr-only">Actual-by-predicted confusion matrix showing counts and actual-row percentages</caption>
          <thead>
            <tr>
              <th scope="col">Actual \ Predicted</th>
              {matrix.class_ids.map((classId) => (
                <th scope="col" key={classId}>{classLabel(classes, classId)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.class_ids.map((actualId, rowIndex) => {
              const rowCounts = matrix.counts[rowIndex] ?? []
              const rowShares = matrix.row_shares[rowIndex] ?? []
              return (
                <tr key={actualId}>
                  <th scope="row">{classLabel(classes, actualId)}</th>
                  {matrix.class_ids.map((predictedId, columnIndex) => {
                    const count = rowCounts[columnIndex] ?? 0
                    const share = rowShares[columnIndex] ?? null
                    const bucket =
                      share === null
                        ? 'na'
                        : share === 0
                          ? '0'
                          : share <= 0.25
                            ? '1'
                            : share <= 0.5
                              ? '2'
                              : share <= 0.75
                                ? '3'
                                : '4'
                    const label = classLabel(classes, actualId)
                    const predLabel = classLabel(classes, predictedId)
                    return (
                      <td
                        key={predictedId}
                        data-bucket={bucket}
                        aria-label={`${label} predicted ${predLabel}: ${count} (${share === null ? 'N/A' : `${(share * 100).toFixed(1)} percent`})`}
                      >
                        <strong>{count.toLocaleString()}</strong>
                        <span>{share === null ? 'N/A' : `${(share * 100).toFixed(1)}%`}</span>
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="benchmark-matrix-summary">
        <span>
          Attack FPR: <strong>{showPercent(attackFpr)}</strong>
          {attackFpr == null && attackFprReason ? ` (${attackFprReason.message})` : ''} · Attack FNR:{' '}
          <strong>{showPercent(attackFnr)}</strong>
          {attackFnr == null && attackFnrReason ? ` (${attackFnrReason.message})` : ''}
        </span>
        <span>
          {zeroSupportReasons.length > 0
            ? zeroSupportReasons.map(([cls, reason]) => `${classLabel(classes, cls)}: ${reason.message}`).join(' · ')
            : 'Attack classes are grouped against legitimate references in verified bundle label order.'}
        </span>
      </div>
    </div>
  )
}

function DetailPanel({
  view,
  modelId,
  onModelChange,
}: {
  view: BenchmarkView
  modelId: BenchmarkModelId
  onModelChange: (model: BenchmarkModelId) => void
}) {
  const entry = view.models[modelId]
  const heldOut = entry.heldOut
  const result = heldOut?.result ?? null
  const cue = statusCue(heldOut?.status ?? 'unavailable')

  return (
    <section id="model-details" className="benchmark-panel benchmark-anchor" aria-labelledby="details-title">
      <div className="benchmark-panel-heading">
        <div>
          <p className="eyebrow">PER-CLASS EVALUATION</p>
          <h2 id="details-title">Model details</h2>
          <p>Focused model evidence changes here only; it does not change the Testing Lab workspace model selection.</p>
        </div>
        <ShieldCheck aria-hidden="true" />
      </div>

      <div className="benchmark-detail-controls">
        <label htmlFor="benchmark-model-detail">Focused classifier</label>
        <select
          id="benchmark-model-detail"
          value={modelId}
          onChange={(event) => onModelChange(event.target.value as BenchmarkModelId)}
        >
          {benchmarkModels.map((item) => (
            <option key={item.id} value={item.id}>{item.name}</option>
          ))}
        </select>
        <span className={`benchmark-model-chip model-key-${modelId}`}>
          <i aria-hidden="true" />
          {entry.name}
        </span>
        <StatusIndicator status={cue.tone} label={cue.label} compact />
        {result && (
          <small className="benchmark-detail-provenance">
            Revision {result.model_version ?? 'N/A'} · split {result.split_id ?? 'N/A'} · n={result.sample_count?.toLocaleString() ?? 'N/A'} ·{' '}
            {formatProtocolSummary(result.protocol)}
          </small>
        )}
      </div>

      {!result ? (
        <PanelState
          title="Per-class results unavailable"
          detail={
            heldOut?.reason?.message ??
            'Verified label order, reference support, per-class metrics, and confusion counts require matching held-out evidence.'
          }
        />
      ) : (
        <>
          {heldOut?.status === 'historical' && heldOut.reason && (
            <div className="benchmark-inline-notice" role="note">
              <AlertTriangle aria-hidden="true" />
              <span>
                Historical held-out detail ({result.model_version ?? 'unverified revision'} vs. installed{' '}
                {entry.status.installed_revision ?? 'unavailable'}): {heldOut.reason.message}
              </span>
            </div>
          )}

          {result.detail_reasons.reference_support && (
            <div className="benchmark-inline-notice" role="note">
              <AlertTriangle aria-hidden="true" />
              <span>{result.detail_reasons.reference_support.message}</span>
            </div>
          )}

          {result.per_class ? (
            <>
              {result.detail_reasons.per_class && (
                <div className="benchmark-inline-notice" role="note">
                  <AlertTriangle aria-hidden="true" />
                  <span>{result.detail_reasons.per_class.message}</span>
                </div>
              )}
              <div className="benchmark-table-scroll" tabIndex={0} aria-label="Scrollable per-class metrics">
                <table className="benchmark-table">
                  <caption className="sr-only">Per-class precision, recall, F1 and support</caption>
                  <thead>
                    <tr>
                      <th scope="col">Reference class</th>
                      <th scope="col" className="is-numeric">Precision</th>
                      <th scope="col" className="is-numeric">Recall</th>
                      <th scope="col" className="is-numeric">F1</th>
                      <th scope="col" className="is-numeric">Support</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.per_class.map((row) => (
                      <tr key={row.class_id}>
                        <th scope="row">{classLabel(view.classes, row.class_id)}</th>
                        <MetricCell formatted={showValue(row.metrics.precision)} reason={row.metric_reasons.precision} />
                        <MetricCell formatted={showValue(row.metrics.recall)} reason={row.metric_reasons.recall} />
                        <MetricCell formatted={showValue(row.metrics.f1)} reason={row.metric_reasons.f1} />
                        <td>{row.support.toLocaleString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <PanelState
              title="Per-class scores unavailable"
              detail={
                result.detail_reasons.per_class?.message ??
                'Per-class scores are not available for this classifier in the installed artifact.'
              }
            />
          )}

          {result.confusion_matrix ? (
            <ConfusionMatrix
              classes={view.classes}
              matrix={result.confusion_matrix}
              attackFpr={result.metrics.attack_false_positive_rate}
              attackFprReason={result.metric_reasons.attack_false_positive_rate}
              attackFnr={result.metrics.attack_false_negative_rate}
              attackFnrReason={result.metric_reasons.attack_false_negative_rate}
            />
          ) : (
            <div className="benchmark-matrix-section">
              <PanelState
                title="Confusion matrix unavailable"
                detail={
                  result.detail_reasons.confusion_matrix?.message ??
                  'Actual-by-predicted confusion counts are not present or failed validation for this model.'
                }
              />
            </div>
          )}
        </>
      )}
    </section>
  )
}

function ExperimentCurveChart({ name, series }: { name: string; series: Array<Record<string, number>> }) {
  const metricKey = Object.keys(series[0]).find((key) => key !== 'epoch')
  if (!metricKey) return null
  return (
    <div className="benchmark-mini-chart" role="img" aria-label={`${name} over ${series.length} epochs`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={series} margin={{ top: 8, right: 10, bottom: 0, left: -18 }}>
          <CartesianGrid stroke="var(--prism-color-hairline)" vertical={false} />
          <XAxis dataKey="epoch" tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 10 }} />
          <YAxis tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 10 }} />
          <Tooltip
            contentStyle={{
              background: 'var(--prism-color-surface-raised)',
              border: '1px solid var(--prism-color-hairline-strong)',
              borderRadius: 8,
              color: 'var(--prism-color-ink)',
            }}
          />
          <Line {...prismChartAnimation} type="monotone" dataKey={metricKey} stroke="var(--prism-color-primary)" strokeWidth={2} dot={{ r: 2 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function ExperimentCard({
  id,
  status,
  reason,
  record,
  filesById,
  fileStates,
  onDownload,
}: {
  id: string
  status: EvidenceStatus
  reason: BenchmarkReason | null
  record: BenchmarkExperimentRecord | null
  filesById: Map<string, BenchmarkEvidenceFile>
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  const cue = statusCue(status)
  if (!record) {
    return (
      <article className="benchmark-experiment">
        <div className="benchmark-experiment-top">
          <div>
            <span className="benchmark-experiment-model">EXPERIMENT · {id}</span>
            <h3>Unavailable experiment record</h3>
          </div>
          <StatusIndicator status={cue.tone} label={cue.label} compact />
        </div>
        <PanelState title="Experiment record unavailable" detail={reason?.message ?? 'This experiment record is unavailable.'} />
      </article>
    )
  }

  const studyMeta = fourMathStudies.find((study) => study.protocol === record.protocol)
  const resultEntries = Object.entries(record.results)
  const softwareText = Object.entries(record.measurement_conditions.software_versions)
    .map(([k, v]) => `${k} ${v}`)
    .join(', ')

  return (
    <article className="benchmark-experiment">
      <div className="benchmark-experiment-top">
        <div>
          <span className="benchmark-experiment-model">
            {modelName(record.model_id)} · {record.model_version}
          </span>
          <h3>{studyMeta?.title ?? `${record.protocol} (${id})`}</h3>
        </div>
        <StatusIndicator status={cue.tone} label={cue.label} compact />
      </div>

      <dl>
        <div><dt>Variable changed</dt><dd>{record.changed_variable}</dd></div>
        <div><dt>Cohort</dt><dd>{record.cohort.split} ({record.cohort.split_id}) · n={record.cohort.sample_count.toLocaleString()}</dd></div>
        <div><dt>Protocol & seed</dt><dd>{record.protocol} · seed {record.seed}</dd></div>
        <div><dt>Configuration</dt><dd>{formatJsonSummary(record.configuration)}</dd></div>
        <div><dt>Conditions</dt><dd>{record.measurement_conditions.hardware} · {softwareText}</dd></div>
      </dl>

      {reason && status === 'historical' && (
        <p className="benchmark-experiment-note">{reason.message}</p>
      )}
      {record.results_reason && (
        <p className="benchmark-experiment-note">{record.results_reason.message}</p>
      )}

      <div className="benchmark-experiment-results">
        <h4>Recorded outcomes</h4>
        <ul>
          {resultEntries.map(([name, wrapper]) => {
            const rec = wrapper.record
            const cohortText = rec?.cohort ? ` (${rec.cohort.split} n=${rec.cohort.sample_count})` : ''
            const valText = rec
              ? rec.value === null
                ? `N/A${rec.reason ? ` (${rec.reason.message})` : ''}`
                : `${formatJsonSummary(rec.value)}${rec.unit ? ` ${rec.unit}` : ''}`
              : `Unavailable${wrapper.reason ? ` (${wrapper.reason.message})` : ''}`
            const curveSeries = rec && isEpochSeries(rec.value) ? rec.value : null
            return (
              <li key={name} className={curveSeries ? 'is-curve' : undefined}>
                <div className="benchmark-result-row">
                  <span>{name}{cohortText} · {wrapper.status}</span>
                  <strong>{valText}</strong>
                </div>
                {curveSeries && <ExperimentCurveChart name={name} series={curveSeries} />}
              </li>
            )
          })}
        </ul>
      </div>

      {record.evidence_file_ids_reason && (
        <p className="benchmark-experiment-note">{record.evidence_file_ids_reason.message}</p>
      )}

      {record.evidence_file_ids && record.evidence_file_ids.length > 0 && (
        <div className="benchmark-experiment-links">
          <span>Linked attachments:</span>
          {record.evidence_file_ids.map((fileId) => (
            <EvidenceDownloadControl
              key={fileId}
              file={filesById.get(fileId)}
              fileState={fileStates[fileId]}
              onDownload={onDownload}
              compact
            />
          ))}
        </div>
      )}
    </article>
  )
}

function DatasetPreparationSection({ view }: { view: BenchmarkView }) {
  const prep = view.datasetPreparation
  const cue = statusCue(prep.status)
  const record = prep.record

  return (
    <div className="benchmark-dataset-section">
      <div className="benchmark-file-heading benchmark-dataset-head">
        <div>
          <h3>Dataset preparation & split provenance</h3>
          <p>Source cleaning, duplicate grouping, label support, and fitted runtime preprocessing.</p>
        </div>
        <StatusIndicator status={cue.tone} label={cue.label} compact />
      </div>

      {!record ? (
        <PanelState
          title="Dataset preparation record unavailable"
          detail={prep.reason?.message ?? 'Dataset cleaning and split provenance are not installed in this benchmark artifact.'}
        />
      ) : (
        <div className="benchmark-dataset-grid">
          <div className="benchmark-table-scroll" tabIndex={0} aria-label="Split and label support table">
            <table className="benchmark-table benchmark-performance-table">
              <caption className="sr-only">Train, validation, and held-out test split sizes and class support</caption>
              <thead>
                <tr>
                  <th scope="col">Split</th>
                  <th scope="col">Split ID</th>
                  <th scope="col" className="is-numeric">Samples</th>
                  {record.class_ids.map((classId) => (
                    <th key={classId} scope="col" className="is-numeric">{classLabel(view.classes, classId)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(['train', 'validation', 'test'] as const).map((splitName) => {
                  const split = record.splits[splitName]
                  return (
                    <tr key={splitName}>
                      <th scope="row">{splitName}</th>
                      <td className="is-text">{split.split_id}</td>
                      <td>{split.size.toLocaleString()}</td>
                      {record.class_ids.map((classId) => (
                        <td key={classId}>
                          {split.label_support[classId] != null ? split.label_support[classId].toLocaleString() : 'N/A'}
                        </td>
                      ))}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          <dl className="benchmark-provenance-grid">
            <div>
              <dt>Fitted preprocessing</dt>
              <dd>Schema v{record.preprocessing.feature_schema_version} · {record.preprocessing.feature_names.length} features · fit on {record.preprocessing.fit_split_id}</dd>
            </div>
            <div>
              <dt>Preprocessor SHA-256</dt>
              <dd>{record.preprocessing.preprocessor_sha256}</dd>
            </div>
            <div>
              <dt>Label verification</dt>
              <dd><EvidenceValue value={record.label_verification ? formatJsonSummary(record.label_verification) : record.context_reasons?.label_verification?.message ?? null} /></dd>
            </div>
            <div>
              <dt>Training subset</dt>
              <dd><EvidenceValue value={record.training_subset ? formatJsonSummary(record.training_subset) : record.context_reasons?.training_subset?.message ?? null} /></dd>
            </div>
            <div>
              <dt>Cleaning</dt>
              <dd><EvidenceValue value={record.cleaning ? formatJsonSummary(record.cleaning) : record.context_reasons?.cleaning?.message ?? null} /></dd>
            </div>
            <div>
              <dt>Duplicate grouping</dt>
              <dd><EvidenceValue value={record.duplicate_grouping ? formatJsonSummary(record.duplicate_grouping) : record.context_reasons?.duplicate_grouping?.message ?? null} /></dd>
            </div>
          </dl>
        </div>
      )}
    </div>
  )
}

function ExperimentsPanel({
  view,
  fileStates,
  onDownload,
}: {
  view: BenchmarkView
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  const filesById = useMemo(
    () => new Map(view.files.map((file) => [file.file_id, file])),
    [view.files],
  )
  const indexedProtocols = new Set(
    view.experiments.records.map((entry) => entry.record?.protocol).filter(Boolean),
  )
  const missingStudies = fourMathStudies.filter((study) => !indexedProtocols.has(study.protocol))

  return (
    <section id="experiments" className="benchmark-panel benchmark-anchor" aria-labelledby="experiments-title">
      <div className="benchmark-panel-heading">
        <div>
          <p className="eyebrow">REPRODUCIBLE METHODS</p>
          <h2 id="experiments-title">Experiments, mathematical studies & local evidence</h2>
          <p>Controlled studies, dataset preparation, and indexed local attachments are read from the verified bundle.</p>
        </div>
        <FlaskConical aria-hidden="true" />
      </div>

      {view.experiments.records.length > 0 ? (
        <div className="benchmark-experiment-list">
          {view.experiments.records.map((entry) => (
            <ExperimentCard
              key={entry.id}
              id={entry.id}
              status={entry.status}
              reason={entry.reason}
              record={entry.record}
              filesById={filesById}
              fileStates={fileStates}
              onDownload={onDownload}
            />
          ))}
        </div>
      ) : (
        <PanelState
          title="Experiment records unavailable"
          detail={view.experiments.reason?.message ?? 'No controlled mathematical study records are indexed in this benchmark artifact.'}
        />
      )}

      {missingStudies.length > 0 && (
        <div className="benchmark-study-coverage">
          <h3>Unindexed mathematical study slots</h3>
          {view.experiments.records.length === 0 ? (
            <div className="benchmark-experiment-list">
              {missingStudies.map((study) => (
                <article className="benchmark-experiment" key={study.protocol}>
                  <div className="benchmark-experiment-top">
                    <div>
                      <span className="benchmark-experiment-model">{study.modelLabel}</span>
                      <h4>{study.title}</h4>
                    </div>
                    <StatusIndicator status="unknown" label="Unavailable" compact />
                  </div>
                  <dl>
                    <div><dt>Variable changed</dt><dd>{study.variable}</dd></div>
                    <div><dt>Study protocol</dt><dd>{study.protocol}</dd></div>
                  </dl>
                  <p className="benchmark-experiment-note">Not indexed in this bundle artifact.</p>
                </article>
              ))}
            </div>
          ) : (
            <p className="benchmark-footnote">
              Not separately indexed in this artifact: {missingStudies.map((study) => `${study.title} (${study.protocol})`).join(' · ')}.
            </p>
          )}
        </div>
      )}

      <DatasetPreparationSection view={view} />

      <div className="benchmark-file-heading">
        <div>
          <h3>Local evidence library</h3>
          <p>Downloads resolve strictly by indexed relative file ID through the local application origin.</p>
        </div>
      </div>

      {view.files.length === 0 ? (
        <PanelState
          title="No indexed attachments"
          detail="Install a complete benchmark bundle with an evidence index to download local notebooks, scripts, and exported results."
        />
      ) : (
        <ul className="benchmark-file-list">
          {view.files.map((file) => {
            const state = fileStates[file.file_id] ?? { status: 'idle' }
            const isUnavailable =
              file.availability !== 'available' ||
              !file.url ||
              (state.status === 'failed' && state.unavailable)

            return (
              <li key={file.file_id}>
                <ArrowDownToLine aria-hidden="true" />
                <span>
                  <strong>{file.title}</strong>
                  <small>
                    ID: {file.file_id} · {file.url ?? 'File unavailable on disk'}
                  </small>
                  {state.status === 'downloaded' && (
                    <small className="benchmark-file-feedback is-ok">
                      <CheckCircle2 aria-hidden="true" /> Downloaded {state.filename} ({state.contentLength.toLocaleString()} bytes)
                    </small>
                  )}
                  {state.status === 'failed' && (
                    <small className="benchmark-file-feedback is-error" role="alert">
                      <CircleX aria-hidden="true" /> {state.message}
                    </small>
                  )}
                </span>
                <EvidenceDownloadControl file={file} fileState={state} onDownload={onDownload} />
                <span id={`file-${file.file_id}-status`} className="sr-only">
                  {isUnavailable
                    ? 'This file is unavailable in the installed evidence index.'
                    : `Download ${file.title} from ${file.url}`}
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

export function BenchmarkDashboardView({
  view,
  focusedModel,
  onModelChange,
  loading,
  readError,
  onRecheck,
  fileStates,
  onDownload,
}: {
  view: BenchmarkView
  focusedModel: BenchmarkModelId
  onModelChange: (model: BenchmarkModelId) => void
  loading: boolean
  readError: BenchmarkReason | null
  onRecheck: () => void
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  const mismatchedModels = benchmarkModels.filter(({ id }) => !view.models[id].status.evidence_is_current)
  const validationRows = benchmarkModels
    .map(({ id }) => view.models[id].validation)
    .filter((row): row is NonNullable<typeof row> => Boolean(row))
  const validationSplitIds = [...new Set(validationRows.map((row) => row.split_id).filter(Boolean))]
  const validationCounts = [...new Set(validationRows.map((row) => row.sample_count))]
  const validationHeader =
    validationRows.length === 0
      ? 'Validation cohort unavailable'
      : validationSplitIds.length === 1
        ? `${validationSplitIds[0]}${validationCounts.length === 1 ? ` · n=${validationCounts[0].toLocaleString()}` : ''}`
        : 'Mixed or unverified validation splits'

  const testCount = testSampleCountForView(view)
  const bestValidationScore =
    view.recommendation.available && view.recommendation.recommendedModelIds.length > 0
      ? view.models[view.recommendation.recommendedModelIds[0]].validation?.macro_f1 ?? null
      : null

  const firstHeldOutProtocol = benchmarkModels
    .map(({ id }) => view.models[id].heldOut?.result?.protocol)
    .find(Boolean)

  return (
    <>
      {readError && (
        <ErrorState
          title={readError.code === 'BACKEND_UNREACHABLE' ? 'Local service unavailable' : 'Benchmark refresh failed'}
          detail={`${readError.message} Showing the last loaded snapshot below.`}
          action={
            <button className="benchmark-action-button" type="button" onClick={onRecheck}>
              <RefreshCw aria-hidden="true" />
              Retry evidence check
            </button>
          }
        />
      )}

      <div
        className={
          view.evidenceStatus === 'historical'
            ? 'benchmark-source-banner'
            : 'benchmark-source-banner is-verified'
        }
        role="note"
      >
        {view.evidenceStatus === 'historical' ? <AlertTriangle aria-hidden="true" /> : <Info aria-hidden="true" />}
        <p>
          {view.evidenceStatus === 'historical' ? (
            <>
              <strong>Historical evidence · revision mismatch.</strong>{' '}
              {mismatchedModels
                .map(({ id, name }) => {
                  const s = view.models[id].status
                  return `${name} (installed ${s.installed_revision ?? 'unavailable'} vs. evidence ${s.evidence_revision ?? 'missing'})`
                })
                .join('; ') || 'Installed bundle revisions differ from benchmark provenance.'}{' '}
              Current-bundle recommendation is withheld while readable records retain their original provenance.
            </>
          ) : (
            <>
              <strong>Bundle {view.raw.bundle_id}</strong> · dataset <code>{view.raw.dataset_revision}</code> ·{' '}
              {view.heldOutComparison.status === 'current' && view.recommendation.available
                ? 'All three installed trained models match verified evidence.'
                : 'Bundle identity verified; missing or partial sections are marked independently below.'}
            </>
          )}
        </p>
        <button type="button" onClick={onRecheck} disabled={loading}>
          <RefreshCw aria-hidden="true" />
          {loading ? 'Checking…' : 'Check evidence again'}
        </button>
      </div>

      <nav className="benchmark-section-nav" aria-label="On this page">
        {sections.map((section) => (
          <a key={section.id} href={`#${section.id}`}>{section.label}</a>
        ))}
      </nav>

      <section className="benchmark-recommendation" aria-labelledby="recommendation-title">
        <div className="benchmark-recommendation-icon">
          <Info aria-hidden="true" />
        </div>
        <div>
          <p className="eyebrow">VALIDATION-ONLY SELECTION</p>
          <h2 id="recommendation-title">
            {view.recommendation.available
              ? view.recommendation.isTie
                ? `Validation recommendation (tie) · ${view.recommendation.recommendedModelIds.map(modelName).join(' · tied with ')}`
                : `Validation recommendation · ${modelName(view.recommendation.recommendedModelIds[0])}`
              : 'Recommendation withheld'}
          </h2>
          <p>
            {view.recommendation.available
              ? `Ranked by matching validation macro F1 on ${validationHeader}. The held-out test results remain separate and do not select the model.`
              : view.recommendation.reason?.message ??
                'Comparable matching validation macro F1, split membership, protocol, and all installed trained-model revisions cannot be verified. No model is ranked.'}
          </p>
        </div>
        <span className="benchmark-recommendation-value">
          {view.recommendation.available
            ? `${view.recommendation.isTie ? 'Tied' : 'Macro F1'} · ${showValue(bestValidationScore)}`
            : 'No ranking'}
        </span>
      </section>

      <section className="benchmark-panel benchmark-anchor" id="comparison" aria-labelledby="comparison-title">
        <div className="benchmark-panel-heading">
          <div>
            <p className="eyebrow">COMPARISON · VALIDATION ≠ TEST</p>
            <h2 id="comparison-title">Three models, separate evaluation splits</h2>
            <p>Validation supports model selection. Held-out results are reported independently and are never used to choose the recommendation.</p>
          </div>
          <ArrowRight aria-hidden="true" />
        </div>

        <ModelKey />

        <div className="benchmark-split-labels">
          <div>
            <span>VALIDATION · MODEL SELECTION</span>
            <small>{validationHeader}</small>
          </div>
          <div>
            <span>HELD-OUT TEST · FINAL EVALUATION</span>
            <small>
              {view.raw.split_id}
              {testCount != null ? ` · n=${testCount.toLocaleString()}` : ''} · comparison {view.heldOutComparison.status}
            </small>
          </div>
        </div>

        <DataTable view={view} />
        <HeldOutPerformanceCards view={view} />
        <ComparisonCharts view={view} />

        <div className="benchmark-definitions">
          <p>
            <strong>Protocol & definitions.</strong> {formatProtocolSummary(firstHeldOutProtocol)}. Attack FPR = legitimate references predicted malicious / all legitimate references. Attack FNR = malicious references predicted legitimate / all malicious references.
          </p>
          <p>
            Undefined or missing measurements appear as <strong>N/A</strong> alongside their exported reason. No values are estimated from live traffic or mock fixtures.
          </p>
        </div>
      </section>

      <div className="benchmark-two-column">
        <Provenance view={view} />
        <PerformancePanel view={view} />
      </div>

      <DetailPanel view={view} modelId={focusedModel} onModelChange={onModelChange} />
      <ExperimentsPanel view={view} fileStates={fileStates} onDownload={onDownload} />
    </>
  )
}

export function BenchmarkDashboard() {
  const [focusedModel, setFocusedModel] = useState<BenchmarkModelId>('logistic_regression')
  const [view, setView] = useState<BenchmarkView | null>(null)
  const [loading, setLoading] = useState(true)
  const [readError, setReadError] = useState<BenchmarkReason | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const [fileStates, setFileStates] = useState<Record<string, FileDownloadState>>({})
  const controllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    try {
      const paramModel = new URLSearchParams(window.location.search).get('model')
      if (isBenchmarkModelId(paramModel)) {
        setFocusedModel(paramModel)
        window.sessionStorage.setItem(FOCUSED_MODEL_STORAGE_KEY, paramModel)
        return
      }
      const saved = window.sessionStorage.getItem(FOCUSED_MODEL_STORAGE_KEY)
      if (isBenchmarkModelId(saved)) {
        setFocusedModel(saved)
      }
    } catch {
      // Ignore storage failures in restricted contexts.
    }
  }, [])

  const handleModelChange = useCallback((model: BenchmarkModelId) => {
    setFocusedModel(model)
    try {
      window.sessionStorage.setItem(FOCUSED_MODEL_STORAGE_KEY, model)
    } catch {
      // Ignore storage failures.
    }
  }, [])

  const loadBenchmark = useCallback(async () => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setLoading(true)
    setReadError(null)
    try {
      const response = await fetchBenchmarkSnapshot(controller.signal)
      if (controller.signal.aborted) return
      setView(deriveBenchmarkView(response))
      setFileStates({})
      setAnnouncement('Benchmark evidence loaded.')
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof BenchmarkApiError) {
        if (error.code === 'EVIDENCE_UNAVAILABLE') setView(null)
        setReadError({ code: error.code, message: error.message })
        setAnnouncement(error.message)
      } else {
        setReadError({ code: 'BENCHMARK_READ_FAILED', message: 'Benchmark evidence could not be read.' })
        setAnnouncement('Benchmark evidence could not be read.')
      }
    } finally {
      if (!controller.signal.aborted) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    void loadBenchmark()
    return () => controllerRef.current?.abort()
  }, [loadBenchmark])

  const handleDownload = useCallback(async (file: BenchmarkEvidenceFile) => {
    if (!file.url) return
    setFileStates((prev) => ({ ...prev, [file.file_id]: { status: 'downloading' } }))
    const result = await downloadEvidenceFile(file.url)
    if (!result.ok) {
      setFileStates((prev) => ({
        ...prev,
        [file.file_id]: {
          status: 'failed',
          code: result.code,
          message: result.message,
          unavailable: result.status === 404 || result.code === 'EVIDENCE_FILE_UNAVAILABLE',
        },
      }))
      setAnnouncement(`${file.title} could not be downloaded: ${result.message}`)
      return
    }

    const blob = new Blob([Uint8Array.from(result.bytes)], { type: result.contentType })
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = result.filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)

    setFileStates((prev) => ({
      ...prev,
      [file.file_id]: { status: 'downloaded', filename: result.filename, contentLength: result.contentLength },
    }))
    setAnnouncement(`Downloaded ${result.filename}.`)
  }, [])

  const pageStatus = !view
    ? readError?.code === 'EVIDENCE_UNAVAILABLE'
      ? { tone: 'unknown' as const, label: 'Evidence unavailable' }
      : readError
        ? { tone: 'error' as const, label: 'Benchmark read failed' }
        : { tone: 'processing' as const, label: 'Loading benchmark' }
    : view.evidenceStatus === 'historical'
      ? { tone: 'warning' as const, label: 'Historical evidence' }
      : view.recommendation.available && view.heldOutComparison.status === 'current'
        ? { tone: 'success' as const, label: 'Current bundle evidence' }
        : { tone: 'information' as const, label: 'Partial bundle evidence' }

  return (
    <div className="page-stack benchmark-page">
      <div className="sr-only" role="status" aria-live="polite">{announcement}</div>

      <header className="page-heading benchmark-heading">
        <div>
          <p className="eyebrow">MODEL EVALUATION · LOCAL EVIDENCE</p>
          <h1 tabIndex={-1}>Model Benchmark</h1>
          <p>Compare validation selection evidence, held-out outcomes, computational cost, and reproducible experiments.</p>
        </div>
        <StatusIndicator status={pageStatus.tone} label={pageStatus.label} />
      </header>

      {loading && !view && (
        <div className="benchmark-read-state">
          <LoadingState label="Loading benchmark evidence" detail="Checking verified bundle evidence and indexed local files." />
        </div>
      )}

      {!loading && !view && readError && (
        readError.code === 'EVIDENCE_UNAVAILABLE' ? (
          <EmptyState
            title="Benchmark results unavailable"
            detail={readError.message}
            action={
              <button className="benchmark-action-button" type="button" onClick={() => void loadBenchmark()}>
                <RefreshCw aria-hidden="true" />
                Check evidence again
              </button>
            }
          />
        ) : (
          <ErrorState
            title={readError.code === 'BACKEND_UNREACHABLE' ? 'Local service unavailable' : 'Benchmark evidence could not be read'}
            detail={readError.message}
            action={
              <button className="benchmark-action-button" type="button" onClick={() => void loadBenchmark()}>
                <RefreshCw aria-hidden="true" />
                Retry evidence check
              </button>
            }
          />
        )
      )}

      {view && (
        <BenchmarkDashboardView
          view={view}
          focusedModel={focusedModel}
          onModelChange={handleModelChange}
          loading={loading}
          readError={readError}
          onRecheck={() => void loadBenchmark()}
          fileStates={fileStates}
          onDownload={(file) => void handleDownload(file)}
        />
      )}
    </div>
  )
}
