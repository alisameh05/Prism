'use client'

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { ArrowDownToLine, CheckCircle2, ChevronRight, CircleX, Info, RefreshCw, TriangleAlert } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { LayoutGroup, motion, useInView } from 'motion/react'
import {
  BenchmarkApiError,
  benchmarkModels,
  deriveBenchmarkView,
  downloadEvidenceFile,
  fetchBenchmarkSnapshot,
  type BenchmarkClass,
  type BenchmarkComputationalMetricKey,
  type BenchmarkConfusionMatrix,
  type BenchmarkDatasetPreparationRecord,
  type BenchmarkEvidenceFile,
  type BenchmarkExperimentRecord,
  type BenchmarkHeldOutProtocol,
  type BenchmarkModelId,
  type BenchmarkReason,
  type BenchmarkView,
  type DerivedExperimentItem,
  type EvidenceStatus,
} from '@/lib/prism/benchmark-service'
import { modelIdentity } from '@/lib/prism/model-identity'
import { prismSpring } from '@/lib/prism/motion'
import { prismChartAnimation } from '@/components/prism/chart-config'
import { ModelBandSwitch } from '@/components/prism/model-band-switch'
import { PrismFigureCaption, PrismReveal, PrismTab, PrismTabs } from '@/components/prism/shared-ui'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { Accordion, AccordionItem, AccordionPanel, AccordionTrigger } from '@/components/ui/accordion'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@/components/ui/collapsible'
import { cn } from '@/lib/utils'

const FOCUSED_MODEL_STORAGE_KEY = 'prism.benchmark.focusedModel'
const FOCUSED_STUDY_STORAGE_KEY = 'prism.benchmark.focusedStudy'

/** Short study names for the experiment tabs; the full title heads each study. */
const studyShortNames: Record<string, string> = {
  'l2-regularization': 'L2 regularization',
  'tree-complexity': 'Tree depth',
  'ann-optimizers': 'Optimizers',
  'ann-widths': 'Hidden width',
}

const axisTick = { fill: 'var(--prism-color-chart-axis)', fontSize: 12, fontFamily: 'var(--prism-font-mono)' }

const sections = [
  { id: 'comparison', label: 'Comparison' },
  { id: 'model-details', label: 'Model details' },
  { id: 'experiments', label: 'Experiments & evidence' },
] as const

type SectionId = (typeof sections)[number]['id']

const fourMathStudies = [
  {
    protocol: 'l2-regularization',
    models: ['logistic_regression', 'ann'],
    title: 'Cross-entropy, gradients & L2 regularization',
    variable: 'L2 regularization strength (λ)',
  },
  {
    protocol: 'tree-complexity',
    models: ['decision_tree'],
    title: 'Entropy, information gain & complexity',
    variable: 'Maximum tree depth & split criteria',
  },
  {
    protocol: 'ann-optimizers',
    models: ['ann'],
    title: 'Forward pass, backpropagation & optimizer convergence',
    variable: 'Gradient descent vs. Adam optimizer',
  },
  {
    protocol: 'ann-widths',
    models: ['ann'],
    title: 'Hidden-layer width & convergence',
    variable: 'Hidden-layer width',
  },
] as const satisfies ReadonlyArray<{ protocol: string; models: readonly BenchmarkModelId[]; title: string; variable: string }>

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

/** Short column labels for the 9×9 matrix; full names stay in row headers and screen-reader text. */
const shortClassLabels: Record<string, string> = {
  normal: 'Normal',
  code_injection: 'Code inj.',
  command_injection: 'Cmd inj.',
  cross_site_scripting: 'XSS',
  os_command_injection: 'OS cmd',
  path_traversal: 'Path trav.',
  server_side_request_forgery: 'SSRF',
  server_side_template_injection: 'SSTI',
  sql_injection: 'SQLi',
}

export type FileDownloadState =
  | { status: 'idle' }
  | { status: 'downloading' }
  | { status: 'downloaded'; filename: string; contentLength: number }
  | { status: 'failed'; code: string; message: string; unavailable: boolean }

function isBenchmarkModelId(value: string | null): value is BenchmarkModelId {
  return value === 'logistic_regression' || value === 'decision_tree' || value === 'ann'
}

function isFiniteNumber(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value)
}

function showValue(value: number | null | undefined, digits = 3, suffix = '') {
  return isFiniteNumber(value) ? `${value.toFixed(digits)}${suffix}` : 'N/A'
}

function showPercent(value: number | null | undefined) {
  return isFiniteNumber(value) ? `${(value * 100).toFixed(1)}%` : 'N/A'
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
  return `${averaging.charAt(0).toUpperCase()}${averaging.slice(1)} ${metric.toLowerCase().replace(/\bf1\b/, 'F1')}`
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

function formatJsonSummary(value: unknown, depth = 0): string {
  if (value === null || value === undefined) return 'N/A'
  if (typeof value === 'number') {
    return Number.isFinite(value) ? (Number.isInteger(value) ? value.toLocaleString() : value.toFixed(4)) : 'N/A'
  }
  if (typeof value === 'string' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return `${value.length} recorded entries`
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    // Long tallies (for example a group-size histogram) read as a count, not a wall of numbers.
    if (depth > 0 && entries.length > 8) return `${entries.length} recorded entries`
    const shown = entries
      .slice(0, 8)
      .map(([k, v]) => `${k}: ${formatJsonSummary(v, depth + 1)}`)
    if (entries.length > 8) shown.push(`+${entries.length - 8} more`)
    return shown.join(' · ')
  }
  return String(value)
}

/** An object whose entries are themselves objects, such as a sweep keyed by setting. */
function isNestedRecord(value: unknown): value is Record<string, Record<string, unknown>> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const entries = Object.values(value)
  return entries.length > 1 && entries.every((entry) => entry !== null && typeof entry === 'object' && !Array.isArray(entry))
}

/** "validation_macro_f1" → "Validation macro F1". */
function humanizeKey(key: string) {
  const text = key.replace(/_/g, ' ').replace(/\bf1\b/gi, 'F1').replace(/\bram\b/gi, 'RAM')
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`
}

/** A measured value with its unit; bytes are shown in MiB with the exact byte count kept in the title. */
function formatMeasured(value: unknown, unit: string | null | undefined): { text: string; title?: string } {
  if (typeof value === 'number' && Number.isFinite(value) && unit === 'bytes') {
    return { text: `${(value / 1048576).toFixed(1)} MiB`, title: `${value.toLocaleString()} bytes` }
  }
  if (typeof value === 'number' && Number.isFinite(value) && unit === 'seconds') {
    return { text: `${value.toFixed(2)} s`, title: `${value} seconds` }
  }
  return { text: `${formatJsonSummary(value)}${unit ? ` ${unit}` : ''}` }
}

/** sha256:3fa1c9e2b7d0… — 12 hex characters after the prefix, as DESIGN.md specifies. */
function shortRevision(revision: string) {
  const match = /^(sha256:)?([0-9a-f]+)$/i.exec(revision)
  if (!match) return revision
  const [, prefix = '', hex] = match
  return hex.length > 12 ? `${prefix}${hex.slice(0, 12)}…` : revision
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

function validationSplitSummary(view: BenchmarkView) {
  const rows = benchmarkModels.map(({ id }) => view.models[id].validation).filter((row): row is NonNullable<typeof row> => Boolean(row))
  const splitIds = [...new Set(rows.map((row) => row.split_id).filter((id): id is string => Boolean(id)))]
  const counts = [...new Set(rows.map((row) => row.sample_count))]
  const averaging = [...new Set(rows.map((row) => row.protocol?.averaging).filter(Boolean))]
  return {
    available: rows.length > 0,
    splitId: splitIds.length === 1 ? splitIds[0] : null,
    mixed: splitIds.length > 1,
    sampleCount: counts.length === 1 ? counts[0] : null,
    averaging: averaging.length === 1 ? (averaging[0] as string) : null,
  }
}

/** Full revision in the title and for screen readers; the short form on screen. */
function Revision({ value, className }: { value: string | null | undefined; className?: string }) {
  if (!value) return <span className={cn('benchmark-rev is-missing', className)}>not recorded</span>
  const short = shortRevision(value)
  if (short === value) return <span className={cn('benchmark-rev', className)}>{value}</span>
  return (
    <span className={cn('benchmark-rev', className)} title={value}>
      <span aria-hidden="true">{short}</span>
      <span className="sr-only">{value}</span>
    </span>
  )
}

function BandSwatch({ modelId }: { modelId: BenchmarkModelId }) {
  return <span className={`benchmark-band benchmark-band-${modelId}`} style={{ background: modelIdentity[modelId].band }} aria-hidden="true" />
}

function NotAvailable({ reason }: { reason?: BenchmarkReason | null }) {
  return (
    <span className="benchmark-na" title={reason?.message}>
      N/A{reason?.message && <small className="benchmark-na-reason">{reason.message}</small>}
    </span>
  )
}

/** A measured value that counts up once to exactly what was stored; N/A never animates. */
function Measured({ value, kind, reason }: { value: number | null | undefined; kind: 'percent' | 'ratio' | 'ms'; reason?: BenchmarkReason | null }) {
  if (!isFiniteNumber(value)) return <NotAvailable reason={reason} />
  if (kind === 'percent') return <NumberTicker value={value * 100} decimalPlaces={1} suffix="%" />
  if (kind === 'ms') return <NumberTicker value={value} decimalPlaces={2} suffix=" ms" />
  return <NumberTicker value={value} decimalPlaces={3} />
}

function MetricCell({ formatted, reason }: { formatted: string; reason?: BenchmarkReason }) {
  if (formatted !== 'N/A') return <td className="numeric">{formatted}</td>
  return <td className="numeric"><NotAvailable reason={reason} /></td>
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
      return <span className="benchmark-file-chip is-unavailable">{file?.title ?? 'Attachment'} · Unavailable</span>
    }
    return (
      <Button variant="secondary" size="sm" disabled aria-describedby={`file-${file?.file_id ?? 'missing'}-status`}>
        Unavailable
      </Button>
    )
  }

  const downloading = fileState?.status === 'downloading'
  return (
    <a
      className={cn(buttonVariants({ variant: compact ? 'outline' : 'secondary', size: 'sm' }), 'benchmark-file-action')}
      href={file.url!}
      download
      aria-describedby={compact ? undefined : `file-${file.file_id}-status`}
      aria-disabled={downloading || undefined}
      onClick={(event) => {
        event.preventDefault()
        if (!downloading) onDownload(file)
      }}
    >
      <ArrowDownToLine aria-hidden="true" />
      {compact ? file.title : downloading ? 'Downloading…' : 'Download'}
    </a>
  )
}

/* ------------------------------------------------------------------------------------------
   Evidence strip + provenance fold (bundle status above the recommendation)
   ------------------------------------------------------------------------------------------ */

function provenanceRows(view: BenchmarkView): Array<[string, ReactNode]> {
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

  const firstHeldOutProtocol = benchmarkModels.map(({ id }) => view.models[id].heldOut?.result?.protocol).find(Boolean)

  const rows: Array<[string, string | number | null]> = [
    ['Dataset revision', view.raw.dataset_revision],
    ['Bundle ID', view.raw.bundle_id],
    ['Validation split · n', validationLabel],
    ['Validation protocol', valProtocols.length > 0 ? valProtocols.join(' · ') : null],
    ['Validation timed samples', timingCounts.length > 0 ? timingCounts.map((c) => c.toLocaleString()).join(' / ') : null],
    ['Held-out test split · n', testLabel],
    ['Held-out protocol', formatProtocolSummary(firstHeldOutProtocol)],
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
  return rows.map(([label, value]) => [
    label,
    value == null ? <span className="benchmark-missing">Not recorded</span> : value,
  ])
}

function EvidenceStrip({ view, loading, onRecheck }: { view: BenchmarkView; loading: boolean; onRecheck: () => void }) {
  const historical = view.evidenceStatus === 'historical'
  const mismatchedModels = benchmarkModels.filter(({ id }) => !view.models[id].status.evidence_is_current)
  const rows = provenanceRows(view)

  return (
    <Collapsible className={cn('benchmark-evidence', historical && 'is-historical')}>
      <div className="benchmark-evidence-bar" role="note">
        {historical ? <TriangleAlert className="benchmark-evidence-icon" aria-hidden="true" /> : <Info className="benchmark-evidence-icon" aria-hidden="true" />}
        <p className="benchmark-evidence-text">
          {historical ? (
            <>
              <strong>Historical evidence · revision mismatch.</strong>{' '}
              {mismatchedModels.length > 0
                ? mismatchedModels.map(({ id, name }) => {
                  const s = view.models[id].status
                  return (
                    <span key={id} className="benchmark-evidence-mismatch">
                      {name} installed <Revision value={s.installed_revision ?? 'unavailable'} /> vs. evidence <Revision value={s.evidence_revision ?? 'missing'} />.{' '}
                    </span>
                  )
                })
                : 'Installed bundle revisions differ from benchmark provenance. '}
              Current-bundle recommendation is withheld while readable records keep their own provenance.
            </>
          ) : (
            <>
              <strong>Bundle {view.raw.bundle_id}</strong>
              <span className="benchmark-evidence-sep" aria-hidden="true">·</span>
              dataset <Revision value={view.raw.dataset_revision} />
              <span className="benchmark-evidence-sep" aria-hidden="true">·</span>
              {view.heldOutComparison.status === 'current' && view.recommendation.available
                ? 'All three installed trained models match verified evidence.'
                : 'Bundle identity verified; missing or partial sections are marked below.'}
            </>
          )}
        </p>
        <div className="benchmark-evidence-actions">
          <CollapsibleTrigger className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }), 'benchmark-provenance-toggle')}>
            <ChevronRight className="benchmark-provenance-chevron" aria-hidden="true" />
            Provenance
          </CollapsibleTrigger>
          <Button variant="secondary" size="sm" onClick={onRecheck} loading={loading}>
            <RefreshCw aria-hidden="true" />
            Check evidence again
          </Button>
        </div>
      </div>
      <CollapsiblePanel>
        <div className="benchmark-provenance">
          <dl className="benchmark-provenance-grid">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="benchmark-footnote">
            Model selection uses validation macro F1. The held-out test set is reserved for the final comparison; its outcomes never choose the recommendation.
          </p>
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

/* ------------------------------------------------------------------------------------------
   Sticky section links with a sliding underline that follows the section in view
   ------------------------------------------------------------------------------------------ */

function SectionNav() {
  const [active, setActive] = useState<SectionId>('comparison')

  useEffect(() => {
    const targets = sections.map(({ id }) => document.getElementById(id)).filter((el): el is HTMLElement => Boolean(el))
    if (targets.length === 0 || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((entry) => entry.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
        if (visible[0]) setActive(visible[0].target.id as SectionId)
      },
      { rootMargin: '-30% 0px -60% 0px' },
    )
    targets.forEach((target) => observer.observe(target))
    return () => observer.disconnect()
  }, [])

  return (
    <LayoutGroup id="benchmark-sections">
      <nav className="benchmark-section-nav" aria-label="On this page">
        {sections.map((section) => {
          const selected = section.id === active
          return (
            <a
              key={section.id}
              href={`#${section.id}`}
              className={cn('prism-tab benchmark-section-link', selected && 'is-selected')}
              aria-current={selected ? 'location' : undefined}
              onClick={() => setActive(section.id)}
            >
              {section.label}
              {selected && <motion.span layoutId="benchmark-section-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}
            </a>
          )
        })}
      </nav>
    </LayoutGroup>
  )
}

/* ------------------------------------------------------------------------------------------
   Comparison · validation recommendation (Fig. 1)
   ------------------------------------------------------------------------------------------ */

function ValidationRecommendation({ view }: { view: BenchmarkView }) {
  const split = validationSplitSummary(view)
  const { available, recommendedModelIds, isTie, reason } = view.recommendation
  const ranked = available
    ? [...benchmarkModels].sort((a, b) => (view.models[b.id].validation?.macro_f1 ?? -1) - (view.models[a.id].validation?.macro_f1 ?? -1))
    : [...benchmarkModels]
  const winnerId = available ? recommendedModelIds[0] : null
  const winnerScore = winnerId ? view.models[winnerId].validation?.macro_f1 ?? null : null
  const runnerUp = available && !isTie ? ranked[1] : null
  const runnerScore = runnerUp ? view.models[runnerUp.id].validation?.macro_f1 : null
  const margin = isFiniteNumber(winnerScore) && isFiniteNumber(runnerScore) ? winnerScore - runnerScore : null
  const averagingText = `${split.averaging ?? 'macro'} average over ${view.classes.length} classes`

  const headline = !available
    ? 'Recommendation withheld'
    : isTie
      ? `Tie: ${recommendedModelIds.map(modelName).join(' and ')}`
      : `${modelName(recommendedModelIds[0])} is recommended`
  const explanation = !available
    ? reason?.message ?? 'Comparable validation macro F1, split membership, protocol and installed trained-model revisions cannot all be verified, so no model is ranked.'
    : `${isTie ? 'Tied highest' : 'Highest'} validation macro F1 of the three models${margin != null && runnerUp ? `, ${margin.toFixed(3)} ahead of ${runnerUp.name}` : ''}. Validation picks the model; the held-out test below reports results but never chooses it.`

  return (
    <article className="benchmark-block" aria-labelledby="validation-title">
      <header className="benchmark-block-head">
        <div>
          <h3 id="validation-title" className="benchmark-block-title">Validation · model selection</h3>
          <p className="benchmark-block-split">
            Split <Revision value={split.splitId ?? (split.mixed ? 'mixed or unverified' : 'unavailable')} />
            {split.sampleCount != null && <> · n={split.sampleCount.toLocaleString()}</>}
          </p>
        </div>
        <Badge variant="outline">Validation split</Badge>
      </header>

      <div className={cn('bm-race', !available && 'is-withheld')}>
        <div className="bm-verdict">
          <p className="bm-verdict-title">
            {winnerId && !isTie && <BandSwatch modelId={winnerId} />}
            {headline}
          </p>
          {available && (
            <p className="bm-verdict-score">
              <span className="bm-verdict-value"><Measured value={winnerScore} kind="ratio" /></span>
              <span className="bm-verdict-unit">Validation macro F1 · {averagingText} · 0–1</span>
            </p>
          )}
          <p className="bm-verdict-detail">{explanation}</p>
        </div>
        {available && <ValidationBars view={view} ranked={ranked} recommendedIds={recommendedModelIds} averagingText={averagingText} />}
      </div>

      <div className="prism-table-wrap benchmark-rank-wrap" tabIndex={0} role="region" aria-label="Validation ranking table">
        <table className="prism-table benchmark-rank">
          <caption className="sr-only">
            {available ? 'Models ranked by validation macro F1, highest first.' : 'Validation measurements in fixed model order; no ranking because the recommendation is withheld.'} Inference latency in milliseconds; rates in percent.
          </caption>
          <thead>
            <tr>
              <th scope="col" className="benchmark-rank-pos">{available ? 'Rank' : <span className="sr-only">Order</span>}</th>
              <th scope="col">Model</th>
              <th scope="col" className="numeric">Macro F1 <span className="benchmark-unit">0–1</span></th>
              <th scope="col" className="numeric">False-positive rate <span className="benchmark-unit">%</span></th>
              <th scope="col" className="numeric">Attack recall <span className="benchmark-unit">%</span></th>
              <th scope="col" className="numeric">Inference latency <span className="benchmark-unit">ms</span></th>
            </tr>
          </thead>
          <tbody>
            {ranked.map((model, index) => {
              const val = view.models[model.id].validation
              const recommended = recommendedModelIds.includes(model.id)
              const score = val?.macro_f1
              return (
                <tr key={model.id} className={cn(recommended && 'is-recommended')} style={{ '--row-index': index } as CSSProperties}>
                  <td className="benchmark-rank-pos">{available ? index + 1 : ''}</td>
                  <th scope="row">
                    <span className="benchmark-model-label">
                      <BandSwatch modelId={model.id} />
                      <span>{model.name}</span>
                      {recommended && <Badge variant="success" size="sm">{isTie ? 'Tied' : 'Recommended'}</Badge>}
                    </span>
                  </th>
                  <td className="numeric benchmark-rank-score">{isFiniteNumber(score) ? showValue(score) : <NotAvailable reason={val?.metric_reasons.macro_f1} />}</td>
                  <td className="numeric">{isFiniteNumber(val?.false_positive_rate) ? showPercent(val?.false_positive_rate) : <NotAvailable reason={val?.metric_reasons.false_positive_rate} />}</td>
                  <td className="numeric">{isFiniteNumber(val?.attack_recall) ? showPercent(val?.attack_recall) : <NotAvailable reason={val?.metric_reasons.attack_recall} />}</td>
                  <td className="numeric">{isFiniteNumber(val?.inference_latency_ms) ? showValue(val?.inference_latency_ms, 2) : <NotAvailable reason={val?.metric_reasons.inference_latency_ms} />}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <PrismFigureCaption figure="1">
        <span>— Validation macro F1 ({averagingText}, 0–1){available ? ', ranked high to low' : ''}; validation split{split.sampleCount != null ? `, n=${split.sampleCount.toLocaleString()}` : ''}.</span>
        <span>FPR = legitimate predicted malicious; attack recall = malicious predicted malicious.</span>
      </PrismFigureCaption>
    </article>
  )
}

/** Fig. 1 — the ranked validation race: one bar per model in its band, the recommended one at full strength. */
function ValidationBars({
  view,
  ranked,
  recommendedIds,
  averagingText,
}: {
  view: BenchmarkView
  ranked: Array<(typeof benchmarkModels)[number]>
  recommendedIds: BenchmarkModelId[]
  averagingText: string
}) {
  const data = ranked.flatMap((model) => {
    const value = view.models[model.id].validation?.macro_f1
    return isFiniteNumber(value) ? [{ id: model.id, name: model.name, value, label: value.toFixed(3) }] : []
  })
  if (data.length === 0) return null

  const ModelTick = (props: { x?: number | string; y?: number | string; payload?: { value?: string } }) => {
    const entry = data.find((item) => item.name === props.payload?.value)
    const recommended = entry ? recommendedIds.includes(entry.id) : false
    return (
      <text x={Number(props.x) - 10} y={Number(props.y)} dy={4} textAnchor="end" fontSize={13.5} fontWeight={recommended ? 650 : 500} fill={recommended ? 'var(--prism-color-ink)' : 'var(--prism-color-body)'}>
        {props.payload?.value}
      </text>
    )
  }

  return (
    <figure className="bm-bars-figure">
      <div
        className="bm-bars"
        style={{ height: data.length * 52 + 36 }}
        role="img"
        aria-label={`Validation macro F1, ${averagingText}, on a 0 to 1 scale, ranked: ${data.map((item) => `${item.name} ${item.label}`).join(', ')}. Exact values are in the table below.`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 60, bottom: 4, left: 4 }} barCategoryGap="30%">
            <CartesianGrid stroke="var(--prism-color-chart-grid)" horizontal={false} />
            <XAxis
              type="number"
              domain={[0, 1]}
              ticks={[0, 0.25, 0.5, 0.75, 1]}
              tickFormatter={(value) => Number(value).toFixed(2)}
              tickLine={false}
              axisLine={{ stroke: 'var(--prism-color-hairline-strong)' }}
              tick={axisTick}
            />
            <YAxis type="category" dataKey="name" width={196} tickLine={false} axisLine={false} interval={0} tick={ModelTick} />
            <Bar dataKey="value" {...prismChartAnimation} radius={[0, 4, 4, 0]}>
              {data.map((item) => (
                <Cell key={item.id} fill={modelIdentity[item.id].band} fillOpacity={recommendedIds.includes(item.id) ? 1 : 0.55} />
              ))}
              <LabelList dataKey="label" position="right" offset={10} fill="var(--prism-color-ink)" fontSize={13} fontWeight={600} fontFamily="var(--prism-font-mono)" />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}

/* ------------------------------------------------------------------------------------------
   Comparison · held-out test (Fig. 2 dot plot, per-model cards, exact values)
   ------------------------------------------------------------------------------------------ */

/** Every held-out metric in one figure; the two error rates sit below a divider because lower is better. */
const testMetricRows = [
  { key: 'accuracy', label: 'Accuracy', averagingKey: null, lowerIsBetter: false },
  { key: 'precision', label: 'Precision', averagingKey: 'precision', lowerIsBetter: false },
  { key: 'recall', label: 'Recall', averagingKey: 'recall', lowerIsBetter: false },
  { key: 'f1', label: 'F1', averagingKey: 'f1', lowerIsBetter: false },
  { key: 'weighted_f1', label: 'Weighted F1', averagingKey: null, lowerIsBetter: false },
  { key: 'attack_false_positive_rate', label: 'Attack FPR', averagingKey: null, lowerIsBetter: true },
  { key: 'attack_false_negative_rate', label: 'Attack FNR', averagingKey: null, lowerIsBetter: true },
] as const
const firstLowerRow = testMetricRows.findIndex((row) => row.lowerIsBetter)

const laneOffset: Record<BenchmarkModelId, number> = { logistic_regression: -0.24, decision_tree: 0, ann: 0.24 }

type DotPoint = { x: number; y: number; label: string }

function DotMark({ cx, cy, fill, shape }: { cx?: number; cy?: number; fill?: string; shape: 'circle' | 'square' | 'triangle' }) {
  if (cx == null || cy == null) return null
  const stroke = 'var(--prism-color-surface-panel)'
  if (shape === 'square') return <rect x={cx - 5.5} y={cy - 5.5} width={11} height={11} fill={fill} stroke={stroke} strokeWidth={1.5} />
  if (shape === 'triangle') return <path d={`M${cx} ${cy - 7} L${cx + 6.5} ${cy + 5} L${cx - 6.5} ${cy + 5} Z`} fill={fill} stroke={stroke} strokeWidth={1.5} />
  return <circle cx={cx} cy={cy} r={6} fill={fill} stroke={stroke} strokeWidth={1.5} />
}

const modelShapes: Record<BenchmarkModelId, 'circle' | 'square' | 'triangle'> = {
  logistic_regression: 'circle',
  decision_tree: 'square',
  ann: 'triangle',
}

function heldOutAveraging(view: BenchmarkView) {
  return benchmarkModels.map(({ id }) => view.models[id].heldOut?.result?.protocol?.averaging).find(Boolean) ?? null
}

function HeldOutDotPlot({ view }: { view: BenchmarkView }) {
  const averaging = heldOutAveraging(view)
  const rowLabels = testMetricRows.map((row) => {
    const label = row.averagingKey ? formatAveragingLabel(row.label, averaging?.[row.averagingKey]) : row.label
    return row.lowerIsBetter ? `${label} (lower is better)` : label
  })

  const series = benchmarkModels.map(({ id, name }) => {
    const metrics = view.models[id].heldOut?.result?.metrics
    const points: DotPoint[] = testMetricRows.flatMap((row, rowIndex) => {
      const value = metrics?.[row.key]
      return isFiniteNumber(value) ? [{ x: value, y: rowIndex + laneOffset[id], label: showPercent(value) }] : []
    })
    return { id, name, points }
  })

  const height = testMetricRows.length * 56 + 44

  return (
    <figure className="benchmark-figure">
      <div
        className="benchmark-dotplot"
        style={{ height }}
        role="img"
        aria-label={`Held-out test metrics on a 0 to 100 percent scale. ${benchmarkModels
          .map(({ id, name }) => `${name}: ${testMetricRows.map((row, index) => `${rowLabels[index]} ${showPercent(view.models[id].heldOut?.result?.metrics[row.key])}`).join(', ')}`)
          .join('. ')}. Exact values are in the table below.`}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 12, right: 56, bottom: 8, left: 4 }}>
            <CartesianGrid stroke="var(--prism-color-chart-grid)" horizontal={false} />
            <XAxis
              type="number"
              dataKey="x"
              domain={[0, 1]}
              ticks={[0, 0.25, 0.5, 0.75, 1]}
              tickFormatter={(value) => `${Math.round(Number(value) * 100)}%`}
              tickLine={false}
              axisLine={{ stroke: 'var(--prism-color-hairline-strong)' }}
              tick={axisTick}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[-0.5, testMetricRows.length - 0.5]}
              ticks={testMetricRows.map((_, index) => index)}
              reversed
              interval={0}
              width={208}
              tickLine={false}
              axisLine={false}
              tickFormatter={(value) => rowLabels[Number(value)] ?? ''}
              tick={{ fill: 'var(--prism-color-body)', fontSize: 13 }}
            />
            {firstLowerRow > 0 && (
              <ReferenceLine y={firstLowerRow - 0.5} stroke="var(--prism-color-hairline-strong)" strokeDasharray="4 4" ifOverflow="extendDomain" />
            )}
            {series.map((s) => (
              <Scatter
                key={s.id}
                {...prismChartAnimation}
                name={s.name}
                data={s.points}
                fill={modelIdentity[s.id].band}
                shape={(props: { cx?: number; cy?: number }) => <DotMark cx={props.cx} cy={props.cy} fill={modelIdentity[s.id].band} shape={modelShapes[s.id]} />}
              >
                <LabelList
                  dataKey="label"
                  position="right"
                  offset={10}
                  fill="var(--prism-color-body)"
                  fontSize={12}
                  fontFamily="var(--prism-font-mono)"
                />
              </Scatter>
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <ul className="benchmark-key" aria-label="Model marker key">
        {benchmarkModels.map(({ id, name }) => (
          <li key={id}>
            <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
              <DotMark cx={8} cy={8.5} fill={modelIdentity[id].band} shape={modelShapes[id]} />
            </svg>
            {name}
          </li>
        ))}
      </ul>
      <PrismFigureCaption figure="2">
        <span>— Held-out test metrics, percent (full 0–100% scale); precision, recall and F1 use {averaging?.f1 ?? 'macro'} averaging; same frozen test split for all three. Error rates below the dashed line: lower is better.</span>
      </PrismFigureCaption>
    </figure>
  )
}

function HeldOutTable({ view }: { view: BenchmarkView }) {
  const averaging = heldOutAveraging(view)
  return (
    <div className="prism-table-wrap" tabIndex={0} role="region" aria-label="Held-out test exact values">
      <table className="prism-table benchmark-exact">
        <caption className="sr-only">Exact held-out test values for each model. Unavailable metrics are N/A with their reason.</caption>
        <thead>
          <tr>
            <th scope="col">Model · evidence</th>
            <th scope="col" className="numeric">Accuracy <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">{formatAveragingLabel('Precision', averaging?.precision)} <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">{formatAveragingLabel('Recall', averaging?.recall)} <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">{formatAveragingLabel('F1', averaging?.f1)} <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">Weighted F1 <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">Attack FPR <span className="benchmark-unit">%</span></th>
            <th scope="col" className="numeric">Attack FNR <span className="benchmark-unit">%</span></th>
          </tr>
        </thead>
        <tbody>
          {benchmarkModels.map((model) => {
            const entry = view.models[model.id]
            const test = entry.heldOut?.result
            const cue = statusCue(entry.heldOut?.status ?? 'unavailable')
            const revisionMismatch =
              entry.status.installed_revision && entry.status.evidence_revision && entry.status.installed_revision !== entry.status.evidence_revision
            return (
              <tr key={model.id}>
                <th scope="row">
                  <span className="benchmark-model-label"><BandSwatch modelId={model.id} />{model.name}</span>
                  <span className="bm-row-rev">
                    <StatusIndicator status={cue.tone} label={cue.label} compact />
                    <small>
                      {entry.status.source === 'trained' ? 'Trained' : 'Unverified source'} · <Revision value={entry.status.evidence_revision} />
                      {revisionMismatch && <> · installed <Revision value={entry.status.installed_revision} /></>}
                    </small>
                  </span>
                  {!test && entry.heldOut?.reason && <small className="benchmark-cell-note is-start">{entry.heldOut.reason.message}</small>}
                </th>
                <MetricCell formatted={showPercent(test?.metrics.accuracy)} reason={test?.metric_reasons.accuracy} />
                <MetricCell formatted={showPercent(test?.metrics.precision)} reason={test?.metric_reasons.precision} />
                <MetricCell formatted={showPercent(test?.metrics.recall)} reason={test?.metric_reasons.recall} />
                <MetricCell formatted={showPercent(test?.metrics.f1)} reason={test?.metric_reasons.f1} />
                <MetricCell formatted={showPercent(test?.metrics.weighted_f1)} reason={test?.metric_reasons.weighted_f1} />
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

function HeldOutComparison({ view }: { view: BenchmarkView }) {
  const testCount = testSampleCountForView(view)
  return (
    <article className="benchmark-block" aria-labelledby="heldout-title">
      <header className="benchmark-block-head">
        <div>
          <h3 id="heldout-title" className="benchmark-block-title">Held-out test · final evaluation</h3>
          <p className="benchmark-block-split">
            Split <Revision value={view.raw.split_id} />
            {testCount != null && <> · n={testCount.toLocaleString()}</>}
            {view.heldOutComparison.status !== 'current' && <> · comparison {view.heldOutComparison.status}</>}
          </p>
        </div>
        <Badge variant="outline">Held-out test</Badge>
      </header>

      {view.heldOutComparison.chartComparable ? (
        <HeldOutDotPlot view={view} />
      ) : (
        <UnavailableState
          title="Comparison chart withheld"
          detail={
            view.heldOutComparison.reason?.message ??
            'The common held-out split and matching model revisions are not verified. Combined charts are withheld until comparable current evidence is installed.'
          }
        />
      )}

      <HeldOutTable view={view} />

      <dl className="benchmark-definitions">
        <div>
          <dt>Attack FPR</dt>
          <dd>Legitimate references predicted malicious ÷ all legitimate references.</dd>
        </div>
        <div>
          <dt>Attack FNR</dt>
          <dd>Malicious references predicted legitimate ÷ all malicious references.</dd>
        </div>
        <div>
          <dt>N/A</dt>
          <dd>Undefined or missing, shown with its exported reason. Nothing is estimated from live traffic or mock fixtures.</dd>
        </div>
      </dl>
    </article>
  )
}

function ComputePanel({ view }: { view: BenchmarkView }) {
  const anyAvailable = benchmarkModels.some(({ id }) => view.models[id].computational.record !== null)

  return (
    <article className="benchmark-block" aria-labelledby="performance-title">
      <header className="benchmark-block-head">
        <div>
          <h3 id="performance-title" className="benchmark-block-title">Computational cost</h3>
          <p className="benchmark-block-split">Measured on the demo laptop; what each number covers is noted under its name</p>
        </div>
      </header>

      {!anyAvailable ? (
        <UnavailableState
          title="Computational measurements unavailable"
          detail={
            view.models.logistic_regression.computational.reason?.message ??
            'No computational performance records are installed in this benchmark artifact.'
          }
        />
      ) : (
        <div className="prism-table-wrap" tabIndex={0} role="region" aria-label="Computational performance table">
          <table className="prism-table benchmark-exact">
            <caption className="sr-only">Computational measurements by model</caption>
            <thead>
              <tr>
                <th scope="col">Measurement</th>
                {benchmarkModels.map((m) => {
                  const comp = view.models[m.id].computational
                  return (
                    <th key={m.id} scope="col" className="numeric">
                      <span className="benchmark-model-label is-end"><BandSwatch modelId={m.id} />{m.name}</span>
                      {comp.status !== 'current' && <span className="benchmark-unit"> ({comp.status === 'historical' ? 'Historical' : 'Unavailable'})</span>}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {computationalRows.map(({ key, label, digits }) => {
                const metrics = benchmarkModels.map((m) => view.models[m.id].computational.record?.metrics[key] ?? null)
                const present = metrics.flatMap((metric) => (metric?.record ? [metric.record] : []))
                const cohortOf = (rec: (typeof present)[number]) => (rec.cohort ? `${rec.cohort.split} n=${rec.cohort.sample_count.toLocaleString()}` : null)
                const sharedScope = present.length > 0 && present.every((rec) => rec.scope === present[0].scope) ? present[0].scope : null
                const sharedCohort = present.length > 0 && present.every((rec) => cohortOf(rec) === cohortOf(present[0])) ? cohortOf(present[0]) : null
                const rowNote = [sharedScope ? humanizeScope(sharedScope) : null, sharedCohort].filter(Boolean).join(' · ')
                return (
                  <tr key={key}>
                    <th scope="row">
                      {label}
                      {rowNote && <small className="benchmark-row-note">{rowNote}</small>}
                    </th>
                    {benchmarkModels.map((m, index) => {
                      const comp = view.models[m.id].computational
                      const metric = metrics[index]
                      if (!metric || !metric.record) {
                        return <td key={m.id} className="numeric"><NotAvailable reason={metric?.reason ?? comp.reason} /></td>
                      }
                      const rec = metric.record
                      const value = rec.value == null ? null : formatCompute(rec.value, rec.unit, digits)
                      const aggregateNotes = Object.entries(rec.aggregates ?? {})
                        .filter(([, obs]) => obs.value == null || obs.value !== rec.value)
                        .map(([aggName, obs]) => (
                          obs.value != null
                            ? `${aggName} ${formatCompute(obs.value, rec.unit, digits).text}`
                            : `${aggName} N/A${obs.reason ? ` (${obs.reason.message})` : ''}`
                        ))
                      const cellNotes = [
                        metric.status !== 'current' ? humanizeKey(metric.status) : null,
                        sharedScope ? null : humanizeScope(rec.scope),
                        aggregateNotes.join(' · ') || null,
                        rec.aggregates_reason?.message,
                        sharedCohort ? null : cohortOf(rec),
                      ]
                        .filter(Boolean)
                        .join(' · ')

                      return (
                        <td key={m.id} className="numeric" title={rec.reason?.message ?? value?.title}>
                          {value == null ? <NotAvailable reason={rec.reason} /> : <span>{value.text}</span>}
                          {cellNotes && <small className="benchmark-cell-note">{cellNotes}</small>}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </article>
  )
}

/* ------------------------------------------------------------------------------------------
   Model details · per-class metrics and the confusion matrix (Fig. 3)
   ------------------------------------------------------------------------------------------ */

function matrixBucket(share: number | null) {
  if (share === null) return 'na'
  if (share === 0) return '0'
  if (share <= 0.25) return '1'
  if (share <= 0.5) return '2'
  if (share <= 0.75) return '3'
  return '4'
}

/** Rank every cell by its row share (largest first) so cells can fade in by value. */
function cellDelays(matrix: BenchmarkConfusionMatrix) {
  const cells = matrix.class_ids.flatMap((_, r) => matrix.class_ids.map((__, c) => ({ r, c, share: matrix.row_shares[r]?.[c] ?? null })))
  const order = [...cells].sort((a, b) => (b.share ?? -1) - (a.share ?? -1))
  const delays = new Map<string, number>()
  const span = Math.max(1, order.length - 1)
  order.forEach((cell, rank) => delays.set(`${cell.r}:${cell.c}`, Math.round((rank / span) * 480)))
  return delays
}

function ConfusionMatrix({
  modelId,
  classes,
  matrix,
  sampleCount,
  attackFpr,
  attackFprReason,
  attackFnr,
  attackFnrReason,
}: {
  modelId: BenchmarkModelId
  classes: BenchmarkClass[]
  matrix: BenchmarkConfusionMatrix
  sampleCount: number | null
  attackFpr: number | null
  attackFprReason?: BenchmarkReason
  attackFnr: number | null
  attackFnrReason?: BenchmarkReason
}) {
  const ref = useRef<HTMLDivElement>(null)
  const tableRef = useRef<HTMLTableElement>(null)
  const revealed = useInView(ref, { once: true, margin: '0px 0px -15% 0px' })
  const delays = useMemo(() => cellDelays(matrix), [matrix])
  const zeroSupportReasons = Object.entries(matrix.row_share_reasons)
  const size = matrix.class_ids.length
  // One cell is in the tab order (roving focus); arrow keys move between cells.
  const [rovingCell, setRovingCell] = useState({ r: 0, c: 0 })
  // The cell being pointed at or focused: its row and column stay lit, the rest of the grid steps back.
  const [activeCell, setActiveCell] = useState<{ r: number; c: number } | null>(null)

  const focusCell = (r: number, c: number) => {
    const next = { r: Math.max(0, Math.min(size - 1, r)), c: Math.max(0, Math.min(size - 1, c)) }
    setRovingCell(next)
    tableRef.current?.querySelector<HTMLElement>(`[data-cell="${next.r}:${next.c}"]`)?.focus()
  }

  const onCellKeyDown = (event: KeyboardEvent<HTMLTableCellElement>, r: number, c: number) => {
    const moves: Record<string, [number, number]> = {
      ArrowRight: [r, c + 1],
      ArrowLeft: [r, c - 1],
      ArrowDown: [r + 1, c],
      ArrowUp: [r - 1, c],
      Home: [r, 0],
      End: [r, size - 1],
    }
    const target = moves[event.key]
    if (!target) return
    event.preventDefault()
    focusCell(target[0], target[1])
  }

  const readout = (() => {
    if (!activeCell) return null
    const actual = classLabel(classes, matrix.class_ids[activeCell.r])
    const predicted = classLabel(classes, matrix.class_ids[activeCell.c])
    const count = matrix.counts[activeCell.r]?.[activeCell.c] ?? 0
    const share = matrix.row_shares[activeCell.r]?.[activeCell.c] ?? null
    const shareText = share === null ? 'row share N/A' : `${(share * 100).toFixed(1)}% of actual ${actual}`
    return activeCell.r === activeCell.c
      ? { lead: `Actual ${actual}, predicted correctly:`, value: `${count.toLocaleString()} rows`, share: shareText }
      : { lead: `Actual ${actual}, predicted as ${predicted}:`, value: `${count.toLocaleString()} rows`, share: shareText }
  })()

  return (
    <figure className="benchmark-figure benchmark-matrix-figure">
      <div className="benchmark-subhead">
        <h3 className="benchmark-block-title">Confusion matrix</h3>
        <p className="benchmark-block-split">Actual class in rows · predicted class in columns · each cell shows count and row share</p>
      </div>
      <div ref={ref} className="prism-table-wrap benchmark-matrix-wrap" tabIndex={0} role="region" aria-label={`Confusion matrix for ${modelName(modelId)}`}>
        <table
          key={modelId}
          ref={tableRef}
          className={cn('benchmark-matrix', revealed && 'is-revealed')}
          data-active={activeCell ? '' : undefined}
          onPointerLeave={() => setActiveCell(null)}
        >
          <caption className="sr-only">
            {modelName(modelId)} held-out confusion matrix. Rows are actual classes, columns are predicted classes. Each cell gives the count and the percentage of its actual row.
          </caption>
          <thead>
            <tr>
              <th scope="col" className="benchmark-matrix-corner">
                <span>Actual</span>
                <span aria-hidden="true">↓ / Predicted →</span>
              </th>
              {matrix.class_ids.map((classId, columnIndex) => {
                const full = classLabel(classes, classId)
                const short = shortClassLabels[classId] ?? full
                return (
                  <th scope="col" key={classId} title={full} data-cross={activeCell?.c === columnIndex ? '' : undefined}>
                    {short === full ? full : <><span aria-hidden="true">{short}</span><span className="sr-only">Predicted {full}</span></>}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {matrix.class_ids.map((actualId, rowIndex) => {
              const rowCounts = matrix.counts[rowIndex] ?? []
              const rowShares = matrix.row_shares[rowIndex] ?? []
              return (
                <tr key={actualId}>
                  <th scope="row" data-cross={activeCell?.r === rowIndex ? '' : undefined}>{classLabel(classes, actualId)}</th>
                  {matrix.class_ids.map((predictedId, columnIndex) => {
                    const count = rowCounts[columnIndex] ?? 0
                    const share = rowShares[columnIndex] ?? null
                    const inCross = activeCell !== null && (activeCell.r === rowIndex || activeCell.c === columnIndex)
                    return (
                      <td
                        key={predictedId}
                        data-cell={`${rowIndex}:${columnIndex}`}
                        data-bucket={matrixBucket(share)}
                        data-cross={inCross ? '' : undefined}
                        className={rowIndex === columnIndex ? 'is-diagonal' : undefined}
                        style={{ '--cell-delay': `${delays.get(`${rowIndex}:${columnIndex}`) ?? 0}ms` } as CSSProperties}
                        tabIndex={rovingCell.r === rowIndex && rovingCell.c === columnIndex ? 0 : -1}
                        onPointerEnter={() => setActiveCell({ r: rowIndex, c: columnIndex })}
                        onFocus={() => {
                          setRovingCell({ r: rowIndex, c: columnIndex })
                          setActiveCell({ r: rowIndex, c: columnIndex })
                        }}
                        onBlur={() => setActiveCell(null)}
                        onKeyDown={(event) => onCellKeyDown(event, rowIndex, columnIndex)}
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
      <p className="bm-matrix-readout" aria-hidden="true">
        {readout ? (
          <>
            <span>{readout.lead}</span> <strong>{readout.value}</strong> <span className="bm-matrix-readout-share">· {readout.share}</span>
          </>
        ) : (
          <span className="is-hint">Point at or focus a cell to read it in words. Correct predictions are outlined on the diagonal.</span>
        )}
      </p>
      <div className="benchmark-matrix-foot">
        <ul className="benchmark-matrix-scale" aria-label="Cell shade key: share of the actual row">
          {[['0', '0%'], ['1', '≤25%'], ['2', '≤50%'], ['3', '≤75%'], ['4', '≤100%'], ['na', 'N/A']].map(([bucket, label]) => (
            <li key={bucket}><span data-bucket={bucket} aria-hidden="true" />{label}</li>
          ))}
        </ul>
        <p className="benchmark-matrix-rates">
          Attack FPR <strong>{showPercent(attackFpr)}</strong>
          {attackFpr == null && attackFprReason ? ` (${attackFprReason.message})` : ''}
          <span aria-hidden="true"> · </span>
          Attack FNR <strong>{showPercent(attackFnr)}</strong>
          {attackFnr == null && attackFnrReason ? ` (${attackFnrReason.message})` : ''}
        </p>
      </div>
      {zeroSupportReasons.length > 0 && (
        <p className="benchmark-footnote">
          {zeroSupportReasons.map(([cls, reason]) => `${classLabel(classes, cls)}: ${reason.message}`).join(' · ')}
        </p>
      )}
      <PrismFigureCaption figure="3">
        <span>— {modelName(modelId)}, held-out test{sampleCount != null ? `, n=${sampleCount.toLocaleString()}` : ''}. Counts with row share (%); correct predictions run down the diagonal; verified bundle label order.</span>
      </PrismFigureCaption>
    </figure>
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
    <section id="model-details" className="benchmark-section benchmark-anchor" aria-labelledby="details-title">
      <header className="benchmark-section-head">
        <div>
          <h2 id="details-title" className="benchmark-section-title">Model details</h2>
          <p className="benchmark-section-description">Pick a model to read its per-class scores and confusion matrix. This choice only affects this section.</p>
        </div>
      </header>

      <div className="benchmark-detail-bar">
        <ModelBandSwitch models={benchmarkModels} value={modelId} onValueChange={onModelChange} label="Focused model" />
        <div className="benchmark-detail-meta">
          <StatusIndicator status={cue.tone} label={cue.label} compact />
          {result && (
            <p className="benchmark-block-split">
              Held-out test · n={result.sample_count?.toLocaleString() ?? 'N/A'} · model <Revision value={result.model_version} />
            </p>
          )}
        </div>
      </div>

      <div className="benchmark-panel">
        {!result ? (
          <UnavailableState
            title="Per-class results unavailable"
            detail={
              heldOut?.reason?.message ??
              'Verified label order, reference support, per-class metrics, and confusion counts require matching held-out evidence.'
            }
          />
        ) : (
          <>
            {heldOut?.status === 'historical' && heldOut.reason && (
              <p className="benchmark-notice" role="note">
                <TriangleAlert aria-hidden="true" />
                <span>
                  Historical held-out detail (<Revision value={result.model_version ?? 'unverified revision'} /> vs. installed{' '}
                  <Revision value={entry.status.installed_revision ?? 'unavailable'} />): {heldOut.reason.message}
                </span>
              </p>
            )}

            {result.detail_reasons.reference_support && (
              <p className="benchmark-notice" role="note">
                <TriangleAlert aria-hidden="true" />
                <span>{result.detail_reasons.reference_support.message}</span>
              </p>
            )}

            <div className="benchmark-subhead">
              <h3 className="benchmark-block-title">Per-class scores</h3>
              <p className="benchmark-block-split">Precision, recall and F1 per reference class (0–1) · support = reference rows in the held-out test</p>
            </div>
            {result.per_class ? (
              <>
                {result.detail_reasons.per_class && (
                  <p className="benchmark-notice" role="note">
                    <TriangleAlert aria-hidden="true" />
                    <span>{result.detail_reasons.per_class.message}</span>
                  </p>
                )}
                <div className="prism-table-wrap" tabIndex={0} role="region" aria-label="Per-class metrics">
                  <table className="prism-table benchmark-exact benchmark-per-class">
                    <caption className="sr-only">{entry.name} per-class precision, recall, F1 and support on the held-out test</caption>
                    <thead>
                      <tr>
                        <th scope="col">Reference class</th>
                        <th scope="col" className="numeric">Precision <span className="benchmark-unit">0–1</span></th>
                        <th scope="col" className="numeric">Recall <span className="benchmark-unit">0–1</span></th>
                        <th scope="col" className="numeric">F1 <span className="benchmark-unit">0–1</span></th>
                        <th scope="col" className="numeric">Support <span className="benchmark-unit">rows</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.per_class.map((row) => (
                        <tr key={row.class_id}>
                          <th scope="row">{classLabel(view.classes, row.class_id)}</th>
                          <MetricCell formatted={showValue(row.metrics.precision)} reason={row.metric_reasons.precision} />
                          <MetricCell formatted={showValue(row.metrics.recall)} reason={row.metric_reasons.recall} />
                          <MetricCell formatted={showValue(row.metrics.f1)} reason={row.metric_reasons.f1} />
                          <td className="numeric">{row.support > 0 ? row.support.toLocaleString() : <span className="benchmark-na">0 · N/A</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <UnavailableState
                title="Per-class scores unavailable"
                detail={
                  result.detail_reasons.per_class?.message ??
                  'Per-class scores are not available for this classifier in the installed artifact.'
                }
              />
            )}

            {result.confusion_matrix ? (
              <ConfusionMatrix
                modelId={modelId}
                classes={view.classes}
                matrix={result.confusion_matrix}
                sampleCount={result.sample_count}
                attackFpr={result.metrics.attack_false_positive_rate}
                attackFprReason={result.metric_reasons.attack_false_positive_rate}
                attackFnr={result.metrics.attack_false_negative_rate}
                attackFnrReason={result.metric_reasons.attack_false_negative_rate}
              />
            ) : (
              <UnavailableState
                title="Confusion matrix unavailable"
                detail={
                  result.detail_reasons.confusion_matrix?.message ??
                  'Actual-by-predicted confusion counts are not present or failed validation for this model.'
                }
              />
            )}
          </>
        )}
      </div>
    </section>
  )
}

/* ------------------------------------------------------------------------------------------
   Experiments & evidence · per-model accordion with loss curves (Fig. 4+)
   ------------------------------------------------------------------------------------------ */

function LossChart({
  modelId,
  training,
  validation,
  figure,
  cohort,
}: {
  modelId: BenchmarkModelId
  training: Array<Record<string, number>> | null
  validation: Array<Record<string, number>> | null
  figure: string
  cohort: string
}) {
  const valueOf = (row: Record<string, number>) => {
    const key = Object.keys(row).find((k) => k !== 'epoch')
    return key ? row[key] : null
  }
  const epochs = [...new Set([...(training ?? []), ...(validation ?? [])].map((row) => row.epoch))].sort((a, b) => a - b)
  const data = epochs.map((epoch) => ({
    epoch,
    training: training ? valueOf(training.find((row) => row.epoch === epoch) ?? { epoch }) : null,
    validation: validation ? valueOf(validation.find((row) => row.epoch === epoch) ?? { epoch }) : null,
  }))
  const lastTraining = [...data].reverse().find((row) => row.training != null)
  const lastValidation = [...data].reverse().find((row) => row.validation != null)
  const band = modelIdentity[modelId].band

  const endLabel = (name: string, lastEpoch: number | undefined) =>
    function EndLabel(props: { x?: number | string; y?: number | string; index?: number; payload?: { epoch?: number } }) {
      const point = data[props.index ?? -1]
      if (!point || point.epoch !== lastEpoch || props.x == null || props.y == null) return null
      return <text x={Number(props.x) + 6} y={Number(props.y) + 4} fontSize={12} fill="var(--prism-color-body)">{name}</text>
    }

  return (
    <figure className="benchmark-figure benchmark-loss">
      <div className="benchmark-loss-chart" role="img" aria-label={`Training and validation loss per epoch over ${epochs.length} epochs. Final training loss ${showValue(lastTraining?.training, 4)}, final validation loss ${showValue(lastValidation?.validation, 4)}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 10, right: 78, bottom: 4, left: 0 }}>
            <CartesianGrid stroke="var(--prism-color-chart-grid)" vertical={false} />
            <XAxis dataKey="epoch" type="number" domain={["dataMin", "dataMax"]} allowDecimals={false} minTickGap={28} tickLine={false} axisLine={{ stroke: 'var(--prism-color-hairline-strong)' }} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12, fontFamily: 'var(--prism-font-mono)' }} />
            <YAxis width={44} tickLine={false} axisLine={false} tickFormatter={(v) => Number(v).toFixed(2)} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12, fontFamily: 'var(--prism-font-mono)' }} />
            <Tooltip
              contentStyle={{
                background: 'var(--prism-color-surface-raised)',
                border: '1px solid var(--prism-color-hairline-strong)',
                borderRadius: 8,
                color: 'var(--prism-color-ink)',
                fontSize: 12,
              }}
              labelFormatter={(epoch) => `Epoch ${epoch}`}
              formatter={(value, name) => [typeof value === 'number' ? value.toFixed(4) : 'N/A', name === 'training' ? 'Training loss' : 'Validation loss']}
            />
            {training && (
              <Line {...prismChartAnimation} type="monotone" dataKey="training" name="training" stroke={band} strokeWidth={2} dot={false} connectNulls label={endLabel('Training', lastTraining?.epoch)} />
            )}
            {validation && (
              <Line {...prismChartAnimation} type="monotone" dataKey="validation" name="validation" stroke={band} strokeWidth={2} strokeDasharray="6 4" dot={false} connectNulls label={endLabel('Validation', lastValidation?.epoch)} />
            )}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <dl className="benchmark-loss-finals">
        <div><dt>Final training loss</dt><dd>{showValue(lastTraining?.training, 4)}{lastTraining ? ` · epoch ${lastTraining.epoch}` : ''}</dd></div>
        <div><dt>Final validation loss</dt><dd>{showValue(lastValidation?.validation, 4)}{lastValidation ? ` · epoch ${lastValidation.epoch}` : ''}</dd></div>
      </dl>
      <table className="sr-only">
        <caption>Loss per epoch</caption>
        <thead><tr><th scope="col">Epoch</th><th scope="col">Training loss</th><th scope="col">Validation loss</th></tr></thead>
        <tbody>
          {data.map((row) => (
            <tr key={row.epoch}><th scope="row">{row.epoch}</th><td>{showValue(row.training, 4)}</td><td>{showValue(row.validation, 4)}</td></tr>
          ))}
        </tbody>
      </table>
      <PrismFigureCaption figure={figure}>
        <span>— Loss per epoch: training solid, validation dashed · {cohort}.</span>
      </PrismFigureCaption>
    </figure>
  )
}

function MiniCurve({ name, series }: { name: string; series: Array<Record<string, number>> }) {
  const metricKey = Object.keys(series[0]).find((key) => key !== 'epoch')
  if (!metricKey) return null
  return (
    <div className="benchmark-mini-chart" role="img" aria-label={`${humanizeKey(name)} over ${series.length} epochs`}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={series} margin={{ top: 8, right: 10, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--prism-color-chart-grid)" vertical={false} />
          <XAxis dataKey="epoch" type="number" domain={["dataMin", "dataMax"]} allowDecimals={false} minTickGap={28} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12 }} />
          <YAxis width={40} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12 }} />
          <Line {...prismChartAnimation} type="monotone" dataKey={metricKey} stroke="var(--prism-color-chart-total)" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function ExperimentCard({
  item,
  figure,
  filesById,
  fileStates,
  onDownload,
}: {
  item: DerivedExperimentItem
  figure: string | null
  filesById: Map<string, BenchmarkEvidenceFile>
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  const { id, status, reason, record } = item
  const cue = statusCue(status)
  if (!record) {
    return (
      <article className="benchmark-experiment">
        <header className="benchmark-experiment-head">
          <h4>Experiment {id}</h4>
          <StatusIndicator status={cue.tone} label={cue.label} compact />
        </header>
        <p className="benchmark-experiment-note">{reason?.message ?? 'This experiment record is unavailable.'}</p>
      </article>
    )
  }

  const studyMeta = fourMathStudies.find((study) => study.protocol === record.protocol)
  const curves = lossCurves(record)
  const softwareText = Object.entries(record.measurement_conditions.software_versions)
    .map(([k, v]) => `${k} ${v}`)
    .join(', ')
  const cohortText = `${record.cohort.split} n=${record.cohort.sample_count.toLocaleString()}`
  const resultEntries = Object.entries(record.results).filter(([name]) => name !== 'training_loss_curve' && name !== 'validation_loss_curve')

  return (
    <article className="benchmark-experiment">
      <header className="benchmark-experiment-head">
        <div>
          <h4>{studyMeta?.title ?? `${record.protocol} (${id})`}</h4>
          <p className="benchmark-block-split">
            Changed: <strong>{humanizeKey(record.changed_variable)}</strong> · {cohortText} · seed {record.seed} · <Revision value={record.model_version} />
          </p>
        </div>
        <StatusIndicator status={cue.tone} label={cue.label} compact />
      </header>

      {status === 'historical' && reason && <p className="benchmark-experiment-note">{reason.message}</p>}
      {record.results_reason && <p className="benchmark-experiment-note">{record.results_reason.message}</p>}

      {figure && (curves.training || curves.validation) && (
        <LossChart modelId={record.model_id} training={curves.training} validation={curves.validation} figure={figure} cohort={`${modelName(record.model_id)} · ${cohortText}`} />
      )}

      <dl className="benchmark-results">
        {resultEntries.map(([name, wrapper]) => {
          const rec = wrapper.record
          const curveSeries = rec && isEpochSeries(rec.value) ? rec.value : null
          const measured = rec && rec.value !== null ? formatMeasured(rec.value, rec.unit) : null
          return (
            <div key={name} className={curveSeries ? 'is-curve' : rec && isNestedRecord(rec.value) ? 'is-wide' : undefined}>
              <dt>
                {humanizeKey(name)}
                {rec?.cohort && <span className="benchmark-unit"> · {rec.cohort.split} n={rec.cohort.sample_count.toLocaleString()}</span>}
              </dt>
              <dd title={measured?.title}>
                {!rec
                  ? <NotAvailable reason={wrapper.reason ?? { code: 'UNAVAILABLE', message: 'Unavailable' }} />
                  : rec.value === null
                    ? <NotAvailable reason={rec.reason} />
                    : curveSeries
                      ? `${curveSeries.length} epochs`
                      : isNestedRecord(rec.value)
                        ? <SettingComparison value={rec.value} record={record} />
                        : measured?.text}
              </dd>
              {curveSeries && <MiniCurve name={name} series={curveSeries} />}
            </div>
          )
        })}
      </dl>

      <dl className="benchmark-experiment-context">
        <div><dt>Configuration</dt><dd><ConfigurationList record={record} /></dd></div>
        <div><dt>Conditions</dt><dd>{record.measurement_conditions.hardware} · {softwareText}</dd></div>
      </dl>

      {record.evidence_file_ids_reason && <p className="benchmark-experiment-note">{record.evidence_file_ids_reason.message}</p>}

      {record.evidence_file_ids && record.evidence_file_ids.length > 0 && (
        <div className="benchmark-experiment-files">
          {record.evidence_file_ids.map((fileId) => (
            <EvidenceDownloadControl key={fileId} file={filesById.get(fileId)} fileState={fileStates[fileId]} onDownload={onDownload} compact />
          ))}
        </div>
      )}
    </article>
  )
}

type ExperimentCardProps = {
  item: DerivedExperimentItem
  figure: string | null
  filesById: Map<string, BenchmarkEvidenceFile>
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}

type ExperimentOption = { key: string; label: string; f1: number; isThis: boolean }
type ExperimentComparison = { name: string; label: string; options: ExperimentOption[]; best: ExperimentOption; current: ExperimentOption | null }

/** The first result that compares several settings by validation macro F1 (sweeps, optimizer and width studies). */
function experimentComparison(record: BenchmarkExperimentRecord): ExperimentComparison | null {
  for (const [name, wrapper] of Object.entries(record.results)) {
    const value = wrapper.record?.value
    if (!isNestedRecord(value)) continue
    const options = Object.entries(value).flatMap(([key, entry]) => {
      const f1 = entry.validation_macro_f1
      if (typeof f1 !== 'number' || !Number.isFinite(f1)) return []
      const settings = entry.settings && typeof entry.settings === 'object' ? (entry.settings as Record<string, unknown>) : null
      const changed = settings?.[record.changed_variable]
      const label = changed !== undefined && changed !== null
        ? `${humanizeKey(record.changed_variable)} ${String(changed)}`
        : humanizeKey(key.replace(`${record.model_id}-`, '').replace(/-/g, ' '))
      return [{ key, label, f1, isThis: entry.model_version === record.model_version }]
    })
    if (options.length < 2) continue
    const best = options.reduce((top, option) => (option.f1 > top.f1 ? option : top))
    return { name, label: humanizeKey(name), options, best, current: options.find((option) => option.isThis) ?? null }
  }
  return null
}

function comparisonSentence(comparison: ExperimentComparison) {
  const { best, current, options } = comparison
  const tied = options.filter((option) => option.f1 === best.f1)
  if (current && current.f1 === best.f1) {
    return tied.length > 1
      ? `This run ties for the best of ${options.length} settings tried, at ${best.f1.toFixed(4)} validation macro F1.`
      : `This run is the best of ${options.length} settings tried, at ${best.f1.toFixed(4)} validation macro F1.`
  }
  if (current) return `This run scored ${current.f1.toFixed(4)}; the best of ${options.length} settings was ${best.label} at ${best.f1.toFixed(4)}.`
  return `Best of ${options.length} settings: ${best.label} at ${best.f1.toFixed(4)} validation macro F1.`
}

type ExperimentMetric = { name: string; label: string; cohort: string | null; text: string | null; title?: string; reason: BenchmarkReason | null }

/** Every recorded result except loss curves and the comparison, with units; nothing is dropped. */
function experimentMetrics(record: BenchmarkExperimentRecord, skip: string | null): ExperimentMetric[] {
  return Object.entries(record.results)
    .filter(([name]) => name !== 'training_loss_curve' && name !== 'validation_loss_curve' && name !== skip)
    .map(([name, wrapper]) => {
      const rec = wrapper.record
      const series = rec && isEpochSeries(rec.value) ? rec.value : null
      const measured = rec && rec.value !== null && !series ? formatMeasured(rec.value, rec.unit) : null
      return {
        name,
        label: humanizeKey(name),
        cohort: rec?.cohort ? `${rec.cohort.split} n=${rec.cohort.sample_count.toLocaleString()}` : null,
        text: series ? `${series.length} epochs` : measured ? measured.text.replace(/sha256:([0-9a-f]{12})[0-9a-f]{52}/g, 'sha256:$1…') : null,
        title: measured?.title,
        reason: !rec ? wrapper.reason ?? { code: 'UNAVAILABLE', message: 'Unavailable' } : rec.value === null ? rec.reason ?? null : null,
      }
    })
}

function experimentBasics(record: BenchmarkExperimentRecord, id: string) {
  const studyMeta = fourMathStudies.find((study) => study.protocol === record.protocol)
  const f1 = record.results.validation_macro_f1?.record?.value
  return {
    title: studyMeta?.title ?? `${record.protocol} (${id})`,
    cohortText: `${record.cohort.split} n=${record.cohort.sample_count.toLocaleString()}`,
    band: modelIdentity[record.model_id].band,
    curves: lossCurves(record),
    comparison: experimentComparison(record),
    f1: typeof f1 === 'number' && Number.isFinite(f1) ? f1 : null,
    f1Reason: record.results.validation_macro_f1?.reason ?? record.results.validation_macro_f1?.record?.reason ?? null,
    softwareText: Object.entries(record.measurement_conditions.software_versions).map(([k, v]) => `${k} ${v}`).join(', '),
  }
}

function ExperimentHead({ item, record, title, cohortText }: { item: DerivedExperimentItem; record: BenchmarkExperimentRecord; title: string; cohortText: string }) {
  const cue = statusCue(item.status)
  return (
    <header className="benchmark-experiment-head">
      <div>
        <h4>{title}</h4>
        <p className="benchmark-block-split">
          Changed: <strong>{humanizeKey(record.changed_variable)}</strong> · {cohortText} · seed {record.seed} · <Revision value={record.model_version} />
        </p>
      </div>
      <StatusIndicator status={cue.tone} label={cue.label} compact />
    </header>
  )
}

function ExperimentNotes({ item, record }: { item: DerivedExperimentItem; record: BenchmarkExperimentRecord }) {
  return (
    <>
      {item.status === 'historical' && item.reason && <p className="benchmark-experiment-note">{item.reason.message}</p>}
      {record.results_reason && <p className="benchmark-experiment-note">{record.results_reason.message}</p>}
      {record.evidence_file_ids_reason && <p className="benchmark-experiment-note">{record.evidence_file_ids_reason.message}</p>}
    </>
  )
}

function ExperimentFiles({ record, filesById, fileStates, onDownload }: { record: BenchmarkExperimentRecord } & Pick<ExperimentCardProps, 'filesById' | 'fileStates' | 'onDownload'>) {
  if (!record.evidence_file_ids || record.evidence_file_ids.length === 0) return null
  return (
    <div className="benchmark-experiment-files">
      {record.evidence_file_ids.map((fileId) => (
        <EvidenceDownloadControl key={fileId} file={filesById.get(fileId)} fileState={fileStates[fileId]} onDownload={onDownload} compact />
      ))}
    </div>
  )
}

function ExperimentContext({ record, softwareText }: { record: BenchmarkExperimentRecord; softwareText: string }) {
  return (
    <dl className="benchmark-experiment-context">
      <div><dt>Configuration</dt><dd><ConfigurationList record={record} /></dd></div>
      <div><dt>Conditions</dt><dd>{record.measurement_conditions.hardware} · {softwareText}</dd></div>
    </dl>
  )
}

function ExperimentMetricList({ metrics, className }: { metrics: ExperimentMetric[]; className?: string }) {
  return (
    <dl className={cn('xp-kpis', className)}>
      {metrics.map((metric) => (
        <div key={metric.name}>
          <dt>{metric.label}{metric.cohort && <span className="benchmark-unit"> · {metric.cohort}</span>}</dt>
          <dd title={metric.title}>{metric.text ?? <NotAvailable reason={metric.reason} />}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Validation macro F1 for each setting tried, on the full 0–1 scale; this run is drawn in the model's band. */
function ComparisonBars({ comparison }: { comparison: ExperimentComparison }) {
  return (
    <ol className="xp-bars" aria-label={`${comparison.label}: validation macro F1 (0–1) for each setting`}>
      {comparison.options.map((option, index) => (
        <li key={option.key} className={option.isThis ? 'is-this' : undefined} style={{ '--i': index, '--w': option.f1 } as CSSProperties}>
          <span className="xp-bar-label">
            {option.label}
            {option.isThis && <span className="xp-this">This run</span>}
          </span>
          <span className="xp-bar-track" aria-hidden="true"><span className="xp-bar-fill" /></span>
          <span className="xp-bar-value">{option.f1.toFixed(4)}</span>
        </li>
      ))}
    </ol>
  )
}

function ExperimentLoss({ record, figure, cohortText, curves }: { record: BenchmarkExperimentRecord; figure: string | null; cohortText: string; curves: ReturnType<typeof lossCurves> }) {
  if (!figure || !(curves.training || curves.validation)) return null
  return <LossChart modelId={record.model_id} training={curves.training} validation={curves.validation} figure={figure} cohort={`${modelName(record.model_id)} · ${cohortText}`} />
}

/** Experiment card: the headline score leads, then the setting comparison, the loss curve and the rest. */
function ExperimentScorecard(props: ExperimentCardProps) {
  const { item, figure } = props
  const record = item.record
  if (!record) return <ExperimentCard {...props} />
  const b = experimentBasics(record, item.id)
  const metrics = experimentMetrics(record, b.comparison?.name ?? null).filter((metric) => metric.name !== 'validation_macro_f1')
  return (
    <article className="benchmark-experiment xp-card" style={{ '--band': b.band } as CSSProperties}>
      <ExperimentHead item={item} record={record} title={b.title} cohortText={b.cohortText} />
      <ExperimentNotes item={item} record={record} />
      <div className="xp-score">
        <div className="xp-score-main">
          <span className="xp-score-label">Validation macro F1 <span className="benchmark-unit">macro average, 0–1 · {b.cohortText}</span></span>
          <span className="xp-score-value">{b.f1 !== null ? <NumberTicker value={b.f1} decimalPlaces={4} /> : <NotAvailable reason={b.f1Reason} />}</span>
          <span className="xp-score-track" aria-hidden="true"><span style={{ '--w': b.f1 ?? 0 } as CSSProperties} /></span>
        </div>
        <ExperimentMetricList metrics={metrics} />
      </div>
      {b.comparison && (
        <section className="xp-compare">
          <h5>{b.comparison.label}</h5>
          <p className="xp-lede">{comparisonSentence(b.comparison)}</p>
          <ComparisonBars comparison={b.comparison} />
        </section>
      )}
      <ExperimentLoss record={record} figure={figure} cohortText={b.cohortText} curves={b.curves} />
      <details className="xp-more">
        <summary><ChevronRight className="xp-more-chevron" aria-hidden="true" />Configuration and measurement conditions</summary>
        <ExperimentContext record={record} softwareText={b.softwareText} />
      </details>
      <ExperimentFiles record={record} filesById={props.filesById} fileStates={props.fileStates} onDownload={props.onDownload} />
    </article>
  )
}

function lossCurves(record: BenchmarkExperimentRecord) {
  const pick = (name: string) => {
    const value = record.results[name]?.record?.value
    return isEpochSeries(value) ? value : null
  }
  return { training: pick('training_loss_curve'), validation: pick('validation_loss_curve') }
}

function DatasetPreparationSection({ view }: { view: BenchmarkView }) {
  const prep = view.datasetPreparation
  const record = prep.record
  const prepFacts = record ? datasetPrepFacts(record) : null

  return (
    <div className="benchmark-prep">
      <p className="bm-fold-lede">Four questions about the data, answered from the recorded evidence. Open one to see why it matters.</p>
      {!record || !prepFacts ? (
        <UnavailableState
          title="Dataset preparation record unavailable"
          detail={prep.reason?.message ?? 'Dataset cleaning and split provenance are not installed in this benchmark artifact.'}
        />
      ) : (
        <>
          <ul className="prep-qa">
            {prepFacts.checks.map((check) => (
              <li key={check.id}>
                <details>
                  <summary>
                    <PrepCheckIcon ok={check.ok} />
                    <span className="prep-qa-q">{check.question}</span>
                    <span className={cn('prep-qa-a', check.ok === true ? 'is-ok' : check.ok === false ? 'is-check' : 'is-unknown')}>
                      {check.ok === true ? 'Yes' : check.ok === false ? 'Check' : 'Not recorded'}
                    </span>
                    <ChevronRight className="prep-qa-chevron" aria-hidden="true" />
                  </summary>
                  <div className="prep-qa-body">
                    <p>{check.why}</p>
                    <p className="prep-qa-evidence"><b>{check.value}</b> {check.detail}</p>
                  </div>
                </details>
              </li>
            ))}
          </ul>
          <PrepSplitRibbon facts={prepFacts} />
          <details className="prep-exact">
            <summary><ChevronRight className="prep-exact-chevron" aria-hidden="true" />Exact counts, class support and fingerprints</summary>
            <DatasetPrepEvidence view={view} record={record} />
          </details>
        </>
      )}
    </div>
  )
}

type PrepCheck = {
  id: 'labels' | 'copies' | 'mix' | 'fit'
  question: string
  value: string
  detail: string
  why: string
  /** true = passed, false = needs review, null = not recorded. */
  ok: boolean | null
}

const prepSplitRoles: Record<'train' | 'validation' | 'test', { label: string; role: string }> = {
  train: { label: 'Training', role: 'the models learn from this' },
  validation: { label: 'Validation', role: 'picks the best model' },
  test: { label: 'Held-out test', role: 'final score, kept apart until the end' },
}

/** Plain-language facts derived from the installed dataset preparation record; nothing here is estimated. */
function datasetPrepFacts(record: BenchmarkDatasetPreparationRecord) {
  const num = (source: Record<string, unknown> | null | undefined, key: string) => {
    const value = source?.[key]
    return typeof value === 'number' && Number.isFinite(value) ? value : null
  }
  const format = (value: number | null) => (value === null ? 'N/A' : value.toLocaleString())
  const cleaning = record.cleaning ?? null
  const labels = record.label_verification ?? null
  const grouping = record.duplicate_grouping ?? null

  const total = (['train', 'validation', 'test'] as const).reduce((sum, key) => sum + record.splits[key].size, 0)
  const splits = (['train', 'validation', 'test'] as const).map((key) => {
    const split = record.splits[key]
    const normal = split.label_support.normal
    return {
      key,
      ...prepSplitRoles[key],
      size: split.size,
      share: total > 0 ? split.size / total : 0,
      attackShare: typeof normal === 'number' && split.size > 0 ? 1 - normal / split.size : null,
    }
  })
  const shares = splits.map((split) => split.attackShare).filter((value): value is number => value !== null)
  const mixSpread = shares.length === splits.length ? Math.max(...shares) - Math.min(...shares) : null

  const inputRows = num(cleaning, 'input_rows')
  const retainedRows = num(cleaning, 'retained_rows')
  const rejectedRows = num(cleaning, 'rejected_rows')
  const missingLabels = num(labels, 'missing_label_observations') ?? num(cleaning, 'missing_label_observations')
  const unverifiedLabels = num(labels, 'unverified_label_observations') ?? num(cleaning, 'unverified_label_observations')
  const groups = num(grouping, 'groups')
  const groupedRows = num(grouping, 'grouped_rows')
  const mixedClassGroups = num(grouping, 'mixed_class_groups')
  const featureCount = record.preprocessing.feature_names.length
  const fitOnTraining = record.preprocessing.fit_split_id === record.splits.train.split_id

  const checks: PrepCheck[] = [
    {
      id: 'labels',
      question: 'Are the labels trustworthy?',
      value: retainedRows !== null && inputRows !== null ? `${format(retainedRows)} of ${format(inputRows)}` : 'Not recorded',
      detail: `rows kept · ${format(rejectedRows)} rejected · ${format(missingLabels)} missing labels`,
      why: 'Every request the models learned from carries a checked answer, so they were not taught from wrong examples.',
      ok: rejectedRows === null || missingLabels === null ? null : rejectedRows === 0 && missingLabels === 0 && (unverifiedLabels ?? 0) === 0,
    },
    {
      id: 'copies',
      question: 'Is the test free of copies from training?',
      value: groups !== null ? `${format(groups)} groups` : 'Not recorded',
      detail: groupedRows !== null
        ? `${format(groupedRows)} rows grouped before splitting${mixedClassGroups ? ` · ${format(mixedClassGroups)} groups mix classes` : ''}`
        : 'grouping not recorded',
      why: 'Repeated and near-identical requests were kept together in one split, so no test request is a copy of one the models already saw.',
      ok: groups === null ? null : true,
    },
    {
      id: 'mix',
      question: 'Is the test a fair sample?',
      value: shares.length === splits.length ? shares.map((share) => `${(share * 100).toFixed(1)}%`).join(' · ') : 'Not recorded',
      detail: 'attack share in training · validation · held-out test',
      why: 'Each split holds the same share of attack traffic, so the test looks like what the models trained on.',
      ok: mixSpread === null ? null : mixSpread < 0.01,
    },
    {
      id: 'fit',
      question: 'Was the test kept out of training?',
      value: `${featureCount} features`,
      detail: fitOnTraining ? 'text-to-number rules fitted on the training split only' : 'rules fitted on a different split',
      why: 'The steps that turn request text into numbers were fitted on training data alone, so validation and test scores are not inflated.',
      ok: fitOnTraining,
    },
  ]

  return { total, splits, checks }
}

type PrepFacts = ReturnType<typeof datasetPrepFacts>

function PrepCheckIcon({ ok }: { ok: boolean | null }) {
  const Icon = ok === true ? CheckCircle2 : ok === false ? TriangleAlert : Info
  return (
    <Icon
      role="img"
      aria-label={ok === true ? 'Passed' : ok === false ? 'Needs review' : 'Not recorded'}
      className={cn('prep-icon', ok === true ? 'is-ok' : ok === false ? 'is-check' : 'is-unknown')}
    />
  )
}

function PrepSplitRibbon({ facts }: { facts: PrepFacts }) {
  return (
    <div className="prep-ribbon">
      <div
        className="prep-ribbon-bar"
        role="img"
        aria-label={facts.splits.map((split) => `${split.label} ${split.size.toLocaleString()} requests, ${(split.share * 100).toFixed(1)}%`).join('; ')}
      >
        {facts.splits.map((split) => (
          <span key={split.key} className={`is-${split.key}`} style={{ flex: `${split.size} 1 0` }} />
        ))}
      </div>
      <ul className="prep-ribbon-legend" aria-hidden="true">
        {facts.splits.map((split) => (
          <li key={split.key}>
            <i className={`is-${split.key}`} />
            <strong>{split.label}</strong> <b>{split.size.toLocaleString()}</b> {split.role}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The exact split table and provenance fingerprints, unchanged, for the fold under each summary. */
function DatasetPrepEvidence({ view, record }: { view: BenchmarkView; record: BenchmarkDatasetPreparationRecord }) {
  return (
    <>
      <div className="prism-table-wrap" tabIndex={0} role="region" aria-label="Split and label support table">
        <table className="prism-table benchmark-exact benchmark-split-table">
          <caption className="sr-only">Train, validation, and held-out test split sizes and class support (rows)</caption>
          <thead>
            <tr>
              <th scope="col">Split</th>
              <th scope="col">Split ID</th>
              <th scope="col" className="numeric">Samples</th>
              {record.class_ids.map((classId) => {
                const full = classLabel(view.classes, classId)
                const short = shortClassLabels[classId] ?? full
                return (
                  <th key={classId} scope="col" className="numeric" title={full}>
                    {short === full ? full : <><span aria-hidden="true">{short}</span><span className="sr-only">{full}</span></>}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {(['train', 'validation', 'test'] as const).map((splitName) => {
              const split = record.splits[splitName]
              return (
                <tr key={splitName}>
                  <th scope="row">{splitName === 'test' ? 'held-out test' : splitName}</th>
                  <td><Revision value={split.split_id} /></td>
                  <td className="numeric">{split.size.toLocaleString()}</td>
                  {record.class_ids.map((classId) => (
                    <td key={classId} className="numeric">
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
          <dd>Schema v{record.preprocessing.feature_schema_version} · {record.preprocessing.feature_names.length} features · fit on <Revision value={record.preprocessing.fit_split_id} /></dd>
        </div>
        <div>
          <dt>Preprocessor SHA-256</dt>
          <dd><Revision value={record.preprocessing.preprocessor_sha256} /></dd>
        </div>
        <div>
          <dt>Label verification</dt>
          <dd>{record.label_verification ? formatJsonSummary(record.label_verification) : record.context_reasons?.label_verification?.message ?? <span className="benchmark-missing">Not recorded</span>}</dd>
        </div>
        <div>
          <dt>Training subset</dt>
          <dd>{record.training_subset ? formatJsonSummary(record.training_subset) : record.context_reasons?.training_subset?.message ?? <span className="benchmark-missing">Not recorded</span>}</dd>
        </div>
        <div>
          <dt>Cleaning</dt>
          <dd>{record.cleaning ? formatJsonSummary(record.cleaning) : record.context_reasons?.cleaning?.message ?? <span className="benchmark-missing">Not recorded</span>}</dd>
        </div>
        <div>
          <dt>Duplicate grouping</dt>
          <dd>{record.duplicate_grouping ? formatJsonSummary(record.duplicate_grouping) : record.context_reasons?.duplicate_grouping?.message ?? <span className="benchmark-missing">Not recorded</span>}</dd>
        </div>
      </dl>
    </>
  )
}

/** "fresh_process_per_candidate…" → "Fresh process per candidate…"; sentences pass through. */
function humanizeScope(scope: string | null | undefined) {
  if (!scope) return null
  const text = scope.includes(' ') ? scope : scope.replace(/_/g, ' ')
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}`.replace(/\.$/, '')
}

/** Computational values with readable units; byte counts keep their exact value in the title. */
function formatCompute(value: number, unit: string, digits: number): { text: string; title?: string } {
  if (unit === 'bytes') {
    const kib = value / 1024
    const text = kib < 1024 ? `${kib.toFixed(1)} KiB` : `${(kib / 1024).toFixed(1)} MiB`
    return { text, title: `${value.toLocaleString()} bytes` }
  }
  return { text: `${value.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })} ${unit}` }
}

/** A study result keyed by setting: one row per setting with its validation macro F1; this run is marked. */
function SettingComparison({ value, record }: { value: Record<string, Record<string, unknown>>; record: BenchmarkExperimentRecord }) {
  const rows = Object.entries(value).map(([key, entry]) => {
    const settings = entry.settings && typeof entry.settings === 'object' ? (entry.settings as Record<string, unknown>) : null
    const changed = settings?.[record.changed_variable]
    const label = changed !== undefined && changed !== null
      ? `${humanizeKey(record.changed_variable)} ${String(changed)}`
      : humanizeKey(key.replace(`${record.model_id}-`, '').replace(/-/g, ' '))
    const f1 = typeof entry.validation_macro_f1 === 'number' && Number.isFinite(entry.validation_macro_f1) ? entry.validation_macro_f1 : null
    return { key, label, f1, isThis: entry.model_version === record.model_version, title: JSON.stringify(entry) }
  })
  return (
    <table className="benchmark-setting-table">
      <thead>
        <tr><th scope="col">Setting</th><th scope="col" className="numeric">Validation macro F1 <span className="benchmark-unit">0–1</span></th></tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key} className={row.isThis ? 'is-this' : undefined} title={row.title}>
            <th scope="row">{row.label}{row.isThis && <span className="benchmark-this-run">This run</span>}</th>
            <td className="numeric">{row.f1 === null ? 'N/A' : row.f1.toFixed(4)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Every configuration value, named in plain words; empty settings groups are left out. */
function ConfigurationList({ record }: { record: BenchmarkExperimentRecord }) {
  const entries = Object.entries(record.configuration).filter(([, value]) => !(value && typeof value === 'object' && Object.keys(value).length === 0))
  return (
    <ul className="benchmark-config-list">
      {entries.map(([key, value]) => (
        <li key={key} className={key === record.changed_variable ? 'is-changed' : undefined}>
          <span>{humanizeKey(key)}</span>{' '}
          <b>{value && typeof value === 'object' ? formatJsonSummary(value, 1) : typeof value === 'string' ? value.replace(/_/g, ' ') : String(value)}</b>
        </li>
      ))}
    </ul>
  )
}

/** Evidence files grouped by the study that produced them; anything else is a training or selection record. */
function groupEvidenceFiles(files: BenchmarkEvidenceFile[]) {
  const groups: Array<{ id: string; title: string; files: BenchmarkEvidenceFile[] }> = fourMathStudies.map((study) => ({ id: study.protocol, title: study.title, files: [] }))
  const other = { id: 'records', title: 'Study code, training and model-selection records', files: [] as BenchmarkEvidenceFile[] }
  for (const file of files) {
    const group = groups.find((entry) => file.file_id.startsWith(`${entry.id}-`))
    ;(group ?? other).files.push(file)
  }
  return [...groups, other].filter((group) => group.files.length > 0)
}

function EvidenceLibrary({
  files,
  fileStates,
  onDownload,
}: {
  files: BenchmarkEvidenceFile[]
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  return (
    <div className="bm-library">
      <p className="bm-fold-lede">Notebooks, scripts and exported results behind every number on this page, grouped by study.</p>

      {files.length === 0 ? (
        <UnavailableState
          title="No indexed attachments"
          detail="Install a complete benchmark bundle with an evidence index to download local notebooks, scripts, and exported results."
        />
      ) : (
        <div className="benchmark-file-groups">
          {groupEvidenceFiles(files).map((group) => (
            <section key={group.id} className="benchmark-file-group" aria-labelledby={`files-${group.id}`}>
              <h4 id={`files-${group.id}`}>{group.title}</h4>
              <ul className="benchmark-file-list">
                {group.files.map((file) => {
                  const state = fileStates[file.file_id] ?? { status: 'idle' }
                  const isUnavailable =
                    file.availability !== 'available' ||
                    !file.url ||
                    (state.status === 'failed' && state.unavailable)

                  return (
                    <li key={file.file_id}>
                      <span className="benchmark-file-text">
                        <strong>{file.title}</strong>
                        <small>{file.file_id}{isUnavailable ? ' · missing on disk; reinstall the benchmark bundle to restore it' : ''}</small>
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
            </section>
          ))}
        </div>
      )}
    </div>
  )
}

function ExperimentsPanel({
  view,
  focusedModel,
  fileStates,
  onDownload,
}: {
  view: BenchmarkView
  focusedModel: BenchmarkModelId
  fileStates: Record<string, FileDownloadState>
  onDownload: (file: BenchmarkEvidenceFile) => void
}) {
  const filesById = useMemo(() => new Map(view.files.map((file) => [file.file_id, file])), [view.files])

  // Studies in model order (LR, DT, ANN), then any record that could not be read.
  const ordered = benchmarkModels.flatMap((model) => view.experiments.records.filter((entry) => entry.record?.model_id === model.id))
  const unassigned = view.experiments.records.filter((entry) => !entry.record)
  const studies = [...ordered, ...unassigned]
  const missing = benchmarkModels.flatMap((model) => {
    const indexed = new Set(ordered.filter((entry) => entry.record?.model_id === model.id).map((entry) => entry.record?.protocol))
    return fourMathStudies
      .filter((study) => (study.models as readonly string[]).includes(model.id) && !indexed.has(study.protocol))
      .map((study) => ({ model, study }))
  })

  // Opens on the study saved for this tab, else the first study of the model focused when the page loaded.
  const [selectedId, setSelectedId] = useState<string | null>(() => {
    try {
      const saved = typeof window !== 'undefined' ? window.sessionStorage.getItem(FOCUSED_STUDY_STORAGE_KEY) : null
      if (saved && studies.some((entry) => entry.id === saved)) return saved
    } catch {
      // Ignore storage failures.
    }
    return (ordered.find((entry) => entry.record?.model_id === focusedModel) ?? studies[0])?.id ?? null
  })
  const selected = studies.find((entry) => entry.id === selectedId) ?? studies[0] ?? null

  const selectStudy = (id: string) => {
    setSelectedId(id)
    try {
      window.sessionStorage.setItem(FOCUSED_STUDY_STORAGE_KEY, id)
    } catch {
      // Ignore storage failures.
    }
  }

  // Figures continue the page numbering (Fig. 1–3 above) in tab order.
  const figureNumbers = new Map<string, string>()
  let next = 4
  for (const entry of ordered) {
    if (!entry.record) continue
    const curves = lossCurves(entry.record)
    if (curves.training || curves.validation) figureNumbers.set(entry.id, String(next++))
  }

  const prepFacts = view.datasetPreparation.record ? datasetPrepFacts(view.datasetPreparation.record) : null
  const prepCue = statusCue(view.datasetPreparation.status)
  const passed = prepFacts ? prepFacts.checks.filter((check) => check.ok === true).length : 0
  const prepSummary = prepFacts ? `${passed} of ${prepFacts.checks.length} checks pass` : 'Not recorded'
  const unavailableFiles = view.files.filter((file) => file.availability !== 'available' || !file.url).length
  const librarySummary = view.files.length === 0
    ? 'No indexed files'
    : `${view.files.length} files · ${unavailableFiles === 0 ? 'all available' : `${unavailableFiles} unavailable`}`

  return (
    <section id="experiments" className="benchmark-section benchmark-anchor" aria-labelledby="experiments-title">
      <header className="benchmark-section-head">
        <div>
          <h2 id="experiments-title" className="benchmark-section-title">Experiments & evidence</h2>
          <p className="benchmark-section-description">One controlled study at a time: what was changed, what it did to validation macro F1, and the loss curve behind it. The data checks and the files that reproduce every number are folded below.</p>
        </div>
      </header>

      {studies.length === 0 ? (
        <UnavailableState
          title="Experiment records unavailable"
          detail={view.experiments.reason?.message ?? 'No controlled mathematical study records are indexed in this benchmark artifact.'}
        />
      ) : (
        <div className="benchmark-panel bm-studies">
          <div className="bm-study-tabs">
            <PrismTabs label="Experiments">
              {studies.map((entry) => {
                const record = entry.record
                const name = record ? studyShortNames[record.protocol] ?? humanizeKey(record.protocol) : `Experiment ${entry.id}`
                return (
                  <PrismTab
                    key={entry.id}
                    id={`study-tab-${entry.id}`}
                    aria-controls="study-panel"
                    selected={entry.id === selected?.id}
                    onClick={() => selectStudy(entry.id)}
                  >
                    {record && <BandSwatch modelId={record.model_id} />}
                    <span>{name}</span>
                    {record && <span className="bm-study-code">{modelIdentity[record.model_id].code}</span>}
                    {record && <span className="sr-only">, {modelName(record.model_id)}</span>}
                  </PrismTab>
                )
              })}
            </PrismTabs>
          </div>
          {selected && (
            <div id="study-panel" role="tabpanel" aria-labelledby={`study-tab-${selected.id}`} className="bm-study-panel">
              <ExperimentScorecard
                key={selected.id}
                item={selected}
                figure={figureNumbers.get(selected.id) ?? null}
                filesById={filesById}
                fileStates={fileStates}
                onDownload={onDownload}
              />
            </div>
          )}
          {missing.length > 0 && (
            <ul className="benchmark-missing-studies">
              {missing.map(({ model, study }) => (
                <li key={`${model.id}-${study.protocol}`}>
                  <StatusIndicator status="unknown" label="Not indexed" compact />
                  <span><strong>{study.title}</strong> · {model.name} · {study.variable} · protocol {study.protocol}. Not indexed in this bundle; rerun its study script to restore it.</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <Accordion multiple className="bm-folds">
        <AccordionItem value="prep">
          <AccordionTrigger>
            <span className="bm-fold-title">Can these scores be trusted?</span>
            <span className="bm-fold-meta">
              <span className="benchmark-accordion-summary">{prepSummary}</span>
              <StatusIndicator status={prepCue.tone} label={prepCue.label} compact />
            </span>
          </AccordionTrigger>
          <AccordionPanel>
            <DatasetPreparationSection view={view} />
          </AccordionPanel>
        </AccordionItem>
        <AccordionItem value="files">
          <AccordionTrigger>
            <span className="bm-fold-title">Local evidence library</span>
            <span className="bm-fold-meta">
              <span className="benchmark-accordion-summary">{librarySummary}</span>
            </span>
          </AccordionTrigger>
          <AccordionPanel>
            <EvidenceLibrary files={view.files} fileStates={fileStates} onDownload={onDownload} />
          </AccordionPanel>
        </AccordionItem>
      </Accordion>
    </section>
  )
}

/* ------------------------------------------------------------------------------------------
   Page
   ------------------------------------------------------------------------------------------ */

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
  return (
    <>
      {readError && (
        <ErrorState
          title={readError.code === 'BACKEND_UNREACHABLE' ? 'Local service unavailable' : 'Benchmark refresh failed'}
          detail={`${readError.message} Showing the last loaded snapshot below.`}
          action={
            <Button variant="secondary" onClick={onRecheck}>
              <RefreshCw aria-hidden="true" />
              Retry evidence check
            </Button>
          }
        />
      )}

      <EvidenceStrip view={view} loading={loading} onRecheck={onRecheck} />

      <SectionNav />

      <section id="comparison" className="benchmark-section benchmark-anchor" aria-labelledby="comparison-title">
        <header className="benchmark-section-head">
          <div>
            <h2 id="comparison-title" className="benchmark-section-title">Comparison</h2>
            <p className="benchmark-section-description">Validation picks the model. The held-out test, kept apart until the end, reports how all three perform on the same frozen split.</p>
          </div>
        </header>
        <div className="benchmark-panel">
          <ValidationRecommendation view={view} />
        </div>
        <PrismReveal className="benchmark-panel bm-plate"><HeldOutComparison view={view} /></PrismReveal>
        <PrismReveal className="benchmark-panel"><ComputePanel view={view} /></PrismReveal>
      </section>

      <DetailPanel view={view} modelId={focusedModel} onModelChange={onModelChange} />
      <ExperimentsPanel view={view} focusedModel={focusedModel} fileStates={fileStates} onDownload={onDownload} />
    </>
  )
}

/** Keeps the sticky section links under the sticky workspace header (which unpins on phones). */
function useStickyOffset(rootRef: RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    const root = rootRef.current
    const header = document.querySelector<HTMLElement>('.prism-header')
    if (!root) return
    const update = () => {
      const pinned = header && getComputedStyle(header).position === 'sticky'
      root.style.setProperty('--benchmark-sticky-top', `${pinned ? Math.round(header.getBoundingClientRect().height) : 0}px`)
    }
    update()
    const observer = typeof ResizeObserver !== 'undefined' && header ? new ResizeObserver(update) : null
    if (observer && header) observer.observe(header)
    window.addEventListener('resize', update)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', update)
    }
  }, [rootRef])
}

export function BenchmarkDashboard() {
  const [focusedModel, setFocusedModel] = useState<BenchmarkModelId>('logistic_regression')
  const [view, setView] = useState<BenchmarkView | null>(null)
  const [loading, setLoading] = useState(true)
  const [readError, setReadError] = useState<BenchmarkReason | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const [fileStates, setFileStates] = useState<Record<string, FileDownloadState>>({})
  const controllerRef = useRef<AbortController | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  useStickyOffset(rootRef)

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
    setAnnouncement(`Model details now show ${modelName(model)}.`)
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
    <div ref={rootRef} className="page-stack benchmark-page">
      <div className="sr-only" role="status" aria-live="polite">{announcement}</div>

      <header className="page-heading ov-heading benchmark-heading">
        <h1 tabIndex={-1}>Benchmark evidence</h1>
        <p className="ov-lede">Three models trained from scratch, chosen on validation and reported on one frozen held-out test.</p>
        <div className="ov-heading-actions">
          <StatusIndicator status={pageStatus.tone} label={pageStatus.label} />
        </div>
      </header>

      {loading && !view && (
        <LoadingState label="Loading benchmark evidence" detail="Checking verified bundle evidence and indexed local files." skeletonRows={4} />
      )}

      {!loading && !view && readError && (
        readError.code === 'EVIDENCE_UNAVAILABLE' ? (
          <EmptyState
            title="Benchmark results unavailable"
            detail={readError.message}
            action={
              <Button variant="secondary" onClick={() => void loadBenchmark()}>
                <RefreshCw aria-hidden="true" />
                Check evidence again
              </Button>
            }
          />
        ) : (
          <ErrorState
            title={readError.code === 'BACKEND_UNREACHABLE' ? 'Local service unavailable' : 'Benchmark evidence could not be read'}
            detail={readError.message}
            action={
              <Button variant="secondary" onClick={() => void loadBenchmark()}>
                <RefreshCw aria-hidden="true" />
                Retry evidence check
              </Button>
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
