'use client'

import { useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import Link from 'next/link'
import {
  ArrowRight,
  ArrowUpRight,
  CircleCheck,
  CircleHelp,
  Database,
  FileCheck2,
  FlaskConical,
  Server,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  Waves,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as ChartTooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { useSimulationSession } from '@/components/prism/simulation-session'
import { prismChartAnimation } from '@/components/prism/chart-config'
import { ErrorState, LoadingState, StatusIndicator, type PrismStatus } from '@/components/prism/status-indicator'
import { PrismCard, PrismFigureCaption, PrismReveal, PrismTab, PrismTabs } from '@/components/prism/shared-ui'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { AnimatedList } from '@/components/magicui/animated-list'
import { ModelBandSwitch } from '@/components/prism/model-band-switch'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Meter } from '@/components/ui/meter'
import { Select, SelectPopup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tooltip, TooltipPopup, TooltipTrigger } from '@/components/ui/tooltip'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'
import {
  OverviewApiError,
  buildAlertDetailHref,
  buildOverviewRangeBounds,
  buildThreatsHref,
  buildTrafficHref,
  deriveOverviewViewState,
  fetchOverviewSnapshot,
  type OverviewActivityData,
  type OverviewAlertRow,
  type OverviewBenchmarkView,
  type OverviewModelId,
  type OverviewProvider,
  type OverviewRange,
  type OverviewSnapshot,
  type OverviewTimelineBin,
  type OverviewViewState,
} from '@/lib/prism/overview-service'
import { simulationControlsHref, simulationStates } from '@/lib/prism/simulation'

export type ProviderSelection = 'auto' | OverviewProvider

const ranges: Array<{ value: OverviewRange; label: string; short: string }> = [
  { value: '24h', label: 'Last 24 hours', short: '24h' },
  { value: '7d', label: 'Last 7 days', short: '7d' },
  { value: '30d', label: 'Last 30 days', short: '30d' },
  { value: 'all', label: 'All recorded dates', short: 'All' },
]

const providerOptions: Array<{ value: ProviderSelection; label: string }> = [
  { value: 'auto', label: 'Default (trained first)' },
  { value: 'trained', label: 'Trained only' },
  { value: 'mock', label: 'Mock only' },
  { value: 'all', label: 'All sources' },
]

const modelNames: Record<OverviewModelId, string> = {
  logistic_regression: 'Logistic Regression',
  decision_tree: 'Decision Tree',
  ann: 'Artificial Neural Network',
}

const modeLabels: Record<OverviewAlertRow['mode'], string> = {
  manual: 'Manual',
  simulation: 'Simulation',
  bulk: 'Bulk',
}

const categoryColors = [
  'var(--prism-color-chart-category-1)',
  'var(--prism-color-chart-category-2)',
  'var(--prism-color-chart-category-3)',
  'var(--prism-color-chart-category-4)',
  'var(--prism-color-chart-category-5)',
]

const canonicalCategoryColors: Record<string, string> = {
  sql_injection: categoryColors[0],
  command_injection: categoryColors[1],
  xss: categoryColors[2],
  cross_site_scripting: categoryColors[2],
  path_traversal: categoryColors[3],
  ssrf: categoryColors[4],
}

/** Category slots follow canonical category IDs, so a category keeps its colour across ranges and pages. */
function assignCategoryColors(categories: OverviewActivityData['categories']): Map<string, string> {
  const assigned = new Map<string, string>()
  const usedColors = new Set<string>()
  const unmapped: string[] = []

  const sortedIds = [...new Set(categories.map((entry) => entry.category))].sort((a, b) => a.localeCompare(b))
  for (const id of sortedIds) {
    const fixed = canonicalCategoryColors[id.toLowerCase()]
    if (fixed) {
      assigned.set(id, fixed)
      usedColors.add(fixed)
    } else {
      unmapped.push(id)
    }
  }

  const freeSlots = categoryColors.filter((token) => !usedColors.has(token))
  unmapped.forEach((id, idx) => {
    assigned.set(id, freeSlots[idx] ?? 'var(--prism-color-chart-other)')
  })
  return assigned
}

function providerScopeLabel(provider: OverviewProvider | undefined) {
  if (provider === 'mock') return 'Mock predictions'
  if (provider === 'all') return 'Trained & mock predictions'
  return 'Trained predictions'
}

function formatTime(value: string, timeZone: string, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(undefined, { timeZone, ...options }).format(new Date(value))
}

function formatBinLabel(bin: OverviewTimelineBin, intervalMinutes: number | null, timeZone: string) {
  if (intervalMinutes !== null && intervalMinutes < 1440) {
    return formatTime(bin.from_ts, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  }
  return formatTime(bin.from_ts, timeZone, { month: 'short', day: 'numeric' })
}

function formatInterval(minutes: number | null) {
  if (minutes === null) return null
  if (minutes % 1440 === 0) return `${minutes / 1440}-day`
  if (minutes % 60 === 0) return `${minutes / 60}-hour`
  return `${minutes}-minute`
}

/** A shortened identifier with the full value kept for hover and screen readers. */
function Identifier({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="ov-mono">Unknown</span>
  const short = shortRevision(value)
  if (short === value) return <code className="ov-mono">{value}</code>
  return <code className="ov-mono" title={value}><span aria-hidden="true">{short}</span><span className="sr-only">{value}</span></code>
}

/* ── Readiness strip ──────────────────────────────────────────────────────────────────────── */

type CheckState = 'ready' | 'mock' | 'unavailable'

type ReadinessCheck = {
  key: string
  code: string
  name: string
  state: CheckState
  stateLabel: string
  detail: string
  band?: string
  icon?: LucideIcon
  issueHref?: string
  issueLabel?: string
}

const checkStatus: Record<CheckState, PrismStatus> = { ready: 'success', mock: 'warning', unavailable: 'unknown' }
const checkIcon: Record<CheckState, LucideIcon> = { ready: CircleCheck, mock: TriangleAlert, unavailable: CircleHelp }

function buildReadinessChecks(readiness: OverviewViewState['readiness']): ReadinessCheck[] {
  const models: ReadinessCheck[] = readiness.models.map((model) => {
    const identity = modelIdentity[model.model_id]
    const state: CheckState = model.status !== 'ready' ? 'unavailable' : model.source === 'mock' ? 'mock' : 'ready'
    return {
      key: model.model_id,
      code: identity.code,
      name: modelNames[model.model_id],
      band: identity.band,
      state,
      stateLabel: state === 'ready' ? 'Trained' : state === 'mock' ? 'Mock' : 'Unavailable',
      detail: model.status === 'ready'
        ? `${model.model_version ?? 'Unknown revision'} · ${model.source === 'mock' ? 'Development mock' : 'Trained model'}`
        : model.reason?.message ?? 'Model unavailable',
      issueHref: '/testing',
      issueLabel: 'Check models in Testing Lab',
    }
  })
  const system = (
    key: string,
    code: string,
    name: string,
    icon: LucideIcon,
    card: { state: 'ready' | 'unavailable'; detail: string },
    issueHref?: string,
    issueLabel?: string,
  ): ReadinessCheck => ({
    key, code, name, icon,
    state: card.state,
    stateLabel: card.state === 'ready' ? 'Ready' : 'Unavailable',
    detail: card.detail,
    issueHref,
    issueLabel,
  })
  return [
    ...models,
    system('service', 'Service', 'Local service', Server, readiness.service),
    system('storage', 'History', 'Prediction history', Database, readiness.storage, '/traffic', 'Open Request History'),
    system('samples', 'Samples', 'Sample traffic', Waves, readiness.sampleTraffic, simulationControlsHref, 'Check sample pack'),
    system('evidence', 'Evidence', 'Benchmark evidence', FileCheck2, readiness.benchmarkEvidence, '/benchmark', 'Open Model Benchmark'),
  ]
}

function ReadinessCell({ check }: { check: ReadinessCheck }) {
  const StateIcon = checkIcon[check.state]
  return (
    <li className="ov-check" data-state={check.state}>
      <Tooltip>
        <TooltipTrigger render={<button type="button" className="ov-check-trigger" />}>
          <span className="ov-check-tick" aria-hidden="true" />
          <span className="ov-check-name">
            {check.band
              ? <span className="ov-check-band" style={{ background: check.band }} aria-hidden="true" />
              : check.icon && <check.icon aria-hidden="true" />}
            <span>{check.code}</span>
          </span>
          <span className="ov-check-state"><StateIcon aria-hidden="true" />{check.stateLabel}</span>
          <span className="sr-only"> — {check.name}: {check.detail}</span>
        </TooltipTrigger>
        <TooltipPopup side="bottom" className="ov-check-tooltip">
          <strong>{check.name}</strong>
          <span>{check.detail}</span>
        </TooltipPopup>
      </Tooltip>
    </li>
  )
}

function ReadinessStrip({
  view,
  snapshot,
  activeModelId,
  status,
  timeZone,
  onRefresh,
}: {
  view: OverviewViewState
  snapshot: OverviewSnapshot
  activeModelId: OverviewModelId | null
  status: { status: PrismStatus; label: string }
  timeZone: string
  onRefresh: () => void
}) {
  const checkedAt = formatTime(snapshot.read_at, timeZone, { hour: 'numeric', minute: '2-digit', second: '2-digit' })

  if (!view.readiness.available) {
    return (
      <section className="ov-readiness is-unavailable" aria-labelledby="readiness-heading">
        <h2 id="readiness-heading" className="sr-only">System readiness</h2>
        <ErrorState
          title="System readiness could not be read"
          detail={view.readiness.reason?.message ?? 'Component readiness is unavailable; saved sections remain readable.'}
          action={<Button variant="secondary" onClick={onRefresh}>Retry readiness</Button>}
        />
      </section>
    )
  }

  const checks = buildReadinessChecks(view.readiness)
  const issues = checks.filter((check) => check.state !== 'ready')
  const selected = activeModelId ? view.readiness.models.find((model) => model.model_id === activeModelId) : undefined
  const VerdictIcon = status.status === 'success' ? CircleCheck : status.status === 'error' ? ShieldAlert : TriangleAlert
  const simulation = view.readiness.activeSimulation

  return (
    <section className="ov-readiness" data-status={status.status} aria-labelledby="readiness-heading">
      <div className="ov-verdict">
        <span className="ov-verdict-icon" aria-hidden="true"><VerdictIcon /></span>
        <div className="ov-verdict-copy">
          <h2 id="readiness-heading" role="status">{status.label}</h2>
          <p className="ov-verdict-model">
            {selected && activeModelId ? (
              <>
                <span className="ov-check-band" style={{ background: modelIdentity[activeModelId].band }} aria-hidden="true" />
                <span>Selected: <strong>{modelNames[activeModelId]}</strong></span>
                {selected.status === 'ready' && <Identifier value={selected.model_version} />}
                <span>{selected.status !== 'ready' ? 'Unavailable' : selected.source === 'mock' ? 'Development mock' : 'Trained'}</span>
              </>
            ) : (
              <span>No model selected. Choose one in Testing Lab.</span>
            )}
          </p>
          <p className="ov-verdict-time">Last checked <time dateTime={snapshot.read_at}>{checkedAt}</time></p>
        </div>
      </div>

      <ul className="ov-checks" aria-label="Readiness checks">
        {checks.map((check) => <ReadinessCell key={check.key} check={check} />)}
      </ul>

      {(issues.length > 0 || simulation) && (
        <div className="ov-readiness-foot">
          {issues.length > 0 && (
            <ul className="ov-issues" aria-label="Readiness issues">
              {issues.map((issue) => (
                <li key={issue.key}>
                  <StatusIndicator status={checkStatus[issue.state]} label={issue.stateLabel} compact />
                  <strong>{issue.name}</strong>
                  <span>{issue.detail}</span>
                  {issue.issueHref && issue.issueLabel && (
                    <Button variant="link" size="sm" render={<Link href={issue.issueHref} />}>{issue.issueLabel}</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {simulation && (
            <div className="ov-simulation" role="status">
              <StatusIndicator status="processing" label={`Simulation · ${simulationStates[simulation.state]}`} compact />
              <span>
                {modelNames[simulation.model_id]} <Identifier value={simulation.model_version} /> ·{' '}
                <span className="ov-mono">{simulation.saved_count.toLocaleString()} / {simulation.sample_count.toLocaleString()}</span> saved
              </span>
              <Button variant="link" size="sm" render={<Link href={simulationControlsHref} />}>
                Open simulation controls <ArrowRight aria-hidden="true" />
              </Button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

/* ── Observed activity ────────────────────────────────────────────────────────────────────── */

function ActivityReadouts({ activity, providerCaption }: { activity: OverviewActivityData; providerCaption: string }) {
  const total = activity.total_predictions.toLocaleString()
  return (
    <dl className="ov-readouts" aria-live="polite" aria-atomic="true">
      <div className="ov-readout">
        <dt>Total analyzed</dt>
        <dd className="ov-readout-value"><NumberTicker value={activity.total_predictions} /></dd>
        <dd className="ov-readout-meta">{providerCaption}</dd>
      </div>
      <div className="ov-readout" data-tone="legitimate">
        <dt><ShieldCheck aria-hidden="true" />Predicted legitimate</dt>
        <dd className="ov-readout-value"><NumberTicker value={activity.normal_predictions} /></dd>
        <dd className="ov-readout-meta">Of {total} successfully classified</dd>
      </div>
      <div className="ov-readout" data-tone="malicious">
        <dt><ShieldAlert aria-hidden="true" />Predicted malicious</dt>
        <dd className="ov-readout-value"><NumberTicker value={activity.malicious_predictions} /></dd>
        <dd className="ov-readout-meta">Of {total} successfully classified</dd>
      </div>
      <div className="ov-readout">
        <dt>Predicted malicious share</dt>
        <dd className="ov-readout-value">
          {activity.malicious_share === null
            ? 'N/A'
            : <NumberTicker value={activity.malicious_share * 100} decimalPlaces={1} suffix="%" />}
        </dd>
        <dd className="ov-readout-meta">
          {activity.malicious_share !== null && <Meter className="ov-readout-meter" value={activity.malicious_share} label="Predicted malicious share" />}
          Denominator: {total} predictions
        </dd>
      </div>
      <div className="ov-readout">
        <dt>Mean inference time</dt>
        <dd className="ov-readout-value">
          {activity.mean_inference_time_ms === null
            ? 'N/A'
            : <><NumberTicker value={activity.mean_inference_time_ms} decimalPlaces={1} /><span className="ov-readout-unit">ms</span></>}
        </dd>
        <dd className="ov-readout-meta">n = {activity.mean_inference_sample_count.toLocaleString()} recorded predictions</dd>
      </div>
    </dl>
  )
}

function PanelHead({ titleId, title, description, action }: { titleId: string; title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <header className="ov-panel-head">
      <div>
        <h2 id={titleId} className="prism-card-title">{title}</h2>
        {description && <p className="ov-panel-description">{description}</p>}
      </div>
      {action}
    </header>
  )
}

/** The empty chart keeps its frame: gridlines and a dashed zero line, so "nothing yet" reads as intentional. */
function ChartEmptyFrame({ title, detail, actions }: { title: string; detail: string; actions: ReactNode }) {
  return (
    <div className="ov-chart-empty">
      <svg className="ov-chart-empty-grid" viewBox="0 0 400 200" preserveAspectRatio="none" aria-hidden="true">
        {[40, 80, 120, 160].map((y) => <line key={y} x1="0" x2="400" y1={y} y2={y} />)}
        <line className="ov-chart-empty-zero" x1="0" x2="400" y1="199" y2="199" />
      </svg>
      <Empty className="ov-chart-empty-message" role="status">
        <EmptyHeader>
          <EmptyTitle>{title}</EmptyTitle>
          <EmptyDescription>{detail}</EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="ov-chart-empty-actions">{actions}</EmptyContent>
      </Empty>
    </div>
  )
}

const chartTooltipStyle: CSSProperties = {
  background: 'var(--prism-color-surface-raised)',
  border: '1px solid var(--prism-color-hairline-strong)',
  borderRadius: 8,
  boxShadow: 'var(--prism-shadow-popover)',
  color: 'var(--prism-color-ink)',
  fontSize: 13,
}

function RequestVolumePanel({
  activity,
  activityState,
  range,
  provider,
  providerLabel,
  timeZone,
  onClearRange,
  onResetProvider,
}: {
  activity: OverviewActivityData
  activityState: 'loaded' | 'empty' | 'filtered-empty'
  range: OverviewRange
  provider: ProviderSelection
  providerLabel: string
  timeZone: string
  onClearRange: () => void
  onResetProvider: () => void
}) {
  const intervalMinutes = activity.timeline.interval_minutes
  const data = useMemo(() => activity.timeline.bins.map((bin) => ({
    ...bin,
    label: formatBinLabel(bin, intervalMinutes, timeZone),
  })), [activity.timeline.bins, intervalMinutes, timeZone])

  const rangeLabel = ranges.find((item) => item.value === range)?.label ?? 'All recorded dates'
  const interval = formatInterval(intervalMinutes)

  return (
    <PrismCard className="ov-panel ov-volume" aria-labelledby="volume-title">
      <PanelHead
        titleId="volume-title"
        title="Request volume"
        description="Total requests the models classified, per time bin"
        action={
          <Button variant="ghost" size="sm" render={<Link href={buildTrafficHref(activity.history_filter, range)} />}>
            View traffic <ArrowRight aria-hidden="true" />
          </Button>
        }
      />

      {activityState === 'empty' && (
        <ChartEmptyFrame
          title="No requests analyzed yet"
          detail="Analyze a request in Testing Lab and its prediction appears here."
          actions={<>
            <Button render={<Link href="/testing" />}><FlaskConical aria-hidden="true" />Open Testing Lab</Button>
            {range !== 'all' && <Button variant="secondary" onClick={onClearRange}>Clear date range</Button>}
          </>}
        />
      )}

      {activityState === 'filtered-empty' && (
        <ChartEmptyFrame
          title={range !== 'all' ? 'No requests in this range' : 'No predictions for this model source'}
          detail={range !== 'all'
            ? 'No saved predictions fall within the selected period.'
            : 'Saved predictions exist under another source filter.'}
          actions={range !== 'all'
            ? <Button variant="secondary" onClick={onClearRange}>Clear date range</Button>
            : provider !== 'auto'
              ? <Button variant="secondary" onClick={onResetProvider}>Use default source</Button>
              : <Button render={<Link href="/testing" />}>Open Testing Lab</Button>}
        />
      )}

      {activityState === 'loaded' && (
        <>
          <div
            className="ov-chart"
            role="img"
            aria-label={`Request volume area chart with ${data.length} time bins. Exact counts are in the data table below.`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }} accessibilityLayer>
                <CartesianGrid stroke="var(--prism-color-chart-grid)" vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: 'var(--prism-color-hairline-strong)' }} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12 }} minTickGap={24} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={44} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 12, fontFamily: 'var(--prism-font-mono)' }} />
                <ChartTooltip cursor={{ stroke: 'var(--prism-color-hairline-bright)' }} contentStyle={chartTooltipStyle} labelStyle={{ color: 'var(--prism-color-muted)' }} />
                <Area
                  {...prismChartAnimation}
                  type="monotone"
                  dataKey="count"
                  name="Total requests"
                  stroke="var(--prism-color-chart-total)"
                  strokeWidth={2}
                  fill="var(--prism-color-chart-total)"
                  fillOpacity={0.09}
                  dot={data.length <= 24 ? { r: 2.5, fill: 'var(--prism-color-chart-total)', strokeWidth: 0 } : false}
                  activeDot={{ r: 4, strokeWidth: 0 }}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
          <PrismFigureCaption figure="1" className="ov-caption">
            <span>Total requests{interval ? ` per ${interval} UTC bin` : ''} · {providerLabel} · {rangeLabel.toLowerCase()} · times in {timeZone} · n = {activity.total_predictions.toLocaleString()}</span>
          </PrismFigureCaption>
          <details className="ov-chart-data">
            <summary>View chart data table</summary>
            <div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable request volume data">
              <table className="prism-table">
                <caption className="sr-only">Request volume by time bin</caption>
                <thead>
                  <tr>
                    <th scope="col">Time ({timeZone})</th>
                    <th scope="col" className="numeric">Total</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((point) => (
                    <tr key={point.from_ts}>
                      <th scope="row">{point.label}</th>
                      <td className="numeric">{point.count.toLocaleString()}</td>
                      <td>
                        <Button variant="link" size="sm" render={<Link href={buildTrafficHref(point.history_filter, range)} />}>View bin</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </PrismCard>
  )
}

function AttackDistributionPanel({
  activity,
  fallbackAlertFilter,
  range,
}: {
  activity: OverviewActivityData
  fallbackAlertFilter: OverviewActivityData['history_filter']
  range: OverviewRange
}) {
  const data = useMemo(() => {
    const colorMap = assignCategoryColors(activity.categories)
    const max = Math.max(1, ...activity.categories.map((entry) => entry.count))
    return [...activity.categories]
      .sort((a, b) => b.count - a.count)
      .map((entry) => ({
        ...entry,
        displayLabel: entry.category_label ?? entry.category,
        color: colorMap.get(entry.category) ?? 'var(--prism-color-chart-other)',
        share: entry.count / max,
        href: buildThreatsHref(entry.alert_filter, range),
      }))
  }, [activity.categories, range])
  const rangeLabel = ranges.find((item) => item.value === range)?.label ?? 'All recorded dates'

  return (
    <PrismCard className="ov-panel ov-distribution" aria-labelledby="distribution-title">
      <PanelHead
        titleId="distribution-title"
        title="Attack distribution"
        description="Predicted categories by count · choose one to filter Threat Analysis"
        action={
          <Button variant="ghost" size="sm" render={<Link href={buildThreatsHref(fallbackAlertFilter, range)} />}>
            Threat analysis <ArrowRight aria-hidden="true" />
          </Button>
        }
      />

      {data.length === 0 ? (
        <div className="ov-quiet-state" role="status">
          <StatusIndicator status="success" label="No alerts in this range" compact />
          <span>No malicious predictions were recorded in the selected scope.</span>
        </div>
      ) : (
        <>
          <ol className="ov-barlist" aria-label="Predicted attack categories with exact counts">
            {data.map((entry) => (
              <li key={entry.category}>
                <Link className="ov-bar-row" href={entry.href}>
                  <span className="ov-bar-track">
                    <span className="ov-bar-fill" style={{ '--ov-bar-share': entry.share, '--ov-bar-color': entry.color } as CSSProperties} aria-hidden="true" />
                    <span className="ov-bar-label">
                      <span className="ov-bar-swatch" style={{ background: entry.color }} aria-hidden="true" />
                      {entry.displayLabel}
                    </span>
                  </span>
                  <span className="ov-bar-count">{entry.count.toLocaleString()}</span>
                  <span className="sr-only">Open Threat Analysis filtered to {entry.displayLabel}</span>
                </Link>
              </li>
            ))}
          </ol>
          <PrismFigureCaption figure="2" className="ov-caption">
            <span>Predicted malicious requests by category · count · {rangeLabel.toLowerCase()}</span>
          </PrismFigureCaption>
          <details className="ov-chart-data">
            <summary>View chart data table</summary>
            <div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable attack category data">
              <table className="prism-table">
                <caption className="sr-only">Predicted attack categories and counts</caption>
                <thead>
                  <tr>
                    <th scope="col">Category</th>
                    <th scope="col" className="numeric">Count</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((entry) => (
                    <tr key={entry.category}>
                      <th scope="row">{entry.displayLabel}</th>
                      <td className="numeric">{entry.count.toLocaleString()}</td>
                      <td>
                        <Button variant="link" size="sm" render={<Link href={entry.href} />}>View category</Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </PrismCard>
  )
}

/* ── Recent alerts ────────────────────────────────────────────────────────────────────────── */

function AlertRow({ alert, timeZone }: { alert: OverviewAlertRow; timeZone: string }) {
  const category = alert.category_label ?? alert.category
  const confidence = `${(alert.confidence * 100).toFixed(1)}%`
  const endpointText = alert.endpoint ?? 'Endpoint unknown'
  const timeLabel = formatTime(alert.analyzed_at, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  const fullTimeLabel = new Intl.DateTimeFormat(undefined, { timeZone, dateStyle: 'full', timeStyle: 'long' }).format(new Date(alert.analyzed_at))

  return (
    <Link
      className="ov-alert"
      href={buildAlertDetailHref(alert.alert_id)}
      aria-label={`${alert.source === 'mock' ? 'Mock alert: ' : ''}${category} at ${endpointText}, ${fullTimeLabel}, model confidence estimate ${confidence}, alert ${alert.alert_id}`}
    >
      <time className="ov-alert-time ov-mono" dateTime={alert.analyzed_at} title={fullTimeLabel}>{timeLabel}</time>
      <span className="ov-alert-main">
        <span className="ov-alert-category"><ShieldAlert aria-hidden="true" />{category}</span>
        <span className="ov-alert-meta">
          <code className="ov-mono">{endpointText}</code>
          <span>{modeLabels[alert.mode]}</span>
          <span className="ov-mono" title={alert.model_version}>{modelIdentity[alert.model_id]?.code ?? alert.model_id} {shortRevision(alert.model_version)}</span>
          {alert.source === 'mock' && <Badge variant="mock" size="sm">MOCK</Badge>}
        </span>
      </span>
      <span className="ov-alert-confidence">
        <Meter value={alert.confidence} label="Model confidence estimate" />
        <span className="ov-mono">{confidence}</span>
      </span>
      <ArrowUpRight className="ov-alert-open" aria-hidden="true" />
    </Link>
  )
}

function RecentAlertsPanel({
  view,
  snapshot,
  rangeLabel,
  providerCaption,
  viewAllHref,
  timeZone,
  onRefresh,
}: {
  view: OverviewViewState
  snapshot: OverviewSnapshot
  rangeLabel: string
  providerCaption: string
  viewAllHref: string
  timeZone: string
  onRefresh: () => void
}) {
  return (
    <PrismCard className="ov-panel ov-alerts" aria-labelledby="alerts-title">
      <PanelHead
        titleId="alerts-title"
        title="Recent alerts"
        description={`Up to 5 newest malicious predictions · ${rangeLabel.toLowerCase()} · ${providerCaption.toLowerCase()}`}
        action={
          <Button variant="ghost" size="sm" render={<Link href={viewAllHref} />}>
            View all alerts <ArrowRight aria-hidden="true" />
          </Button>
        }
      />

      {view.alertsState === 'unavailable' ? (
        <ErrorState
          title="Alerts could not be read"
          detail={snapshot.recent_alerts.reason?.message ?? 'Other Overview panels are unaffected.'}
          action={<Button variant="secondary" onClick={onRefresh}>Retry alerts</Button>}
        />
      ) : view.recentAlerts.length === 0 ? (
        <div className="ov-quiet-state" role="status">
          <StatusIndicator status="success" label="No alerts in this range" compact />
          <span>0 predicted malicious requests</span>
        </div>
      ) : (
        <div className="ov-alert-log">
          <div className="ov-alert-columns" aria-hidden="true">
            <span>Time</span><span>Predicted category · endpoint</span><span>Confidence estimate</span>
          </div>
          <AnimatedList className="ov-alert-list">
            {view.recentAlerts.map((alert) => (
              <AlertRow key={alert.alert_id} alert={alert} timeZone={timeZone} />
            ))}
          </AnimatedList>
        </div>
      )}
    </PrismCard>
  )
}

/* ── Measured benchmark ───────────────────────────────────────────────────────────────────── */

function formatMetric(value: number | null | undefined, kind: 'decimal' | 'percent') {
  if (value == null || !Number.isFinite(value)) return 'N/A'
  return kind === 'percent'
    ? <NumberTicker value={value * 100} decimalPlaces={1} suffix="%" />
    : <NumberTicker value={value} decimalPlaces={3} />
}

function MeasuredBenchmark({
  activeModelId,
  benchmark,
  onRefresh,
  modelSwitch,
}: {
  activeModelId: OverviewModelId | null
  benchmark: OverviewBenchmarkView
  onRefresh: () => void
  modelSwitch?: ReactNode
}) {
  const effectiveModelId = benchmark.selectedModelId ?? activeModelId
  const modelName = effectiveModelId ? modelNames[effectiveModelId] : 'No model selected'
  const benchmarkHref = effectiveModelId ? `/benchmark?model=${encodeURIComponent(effectiveModelId)}` : '/benchmark'
  const { heldOutSummary, reason } = benchmark
  const modelUnavailable = reason?.code === 'MODEL_NOT_SELECTED' || reason?.code === 'MODEL_UNAVAILABLE'

  return (
    <section className="ov-measured" aria-labelledby="benchmark-title">
      <header className="ov-measured-head">
        <div>
          <div className="ov-zone-title">
            <h2 id="benchmark-title">Measured benchmark</h2>
            <Badge variant="outline">Held-out test</Badge>
          </div>
          <p className="ov-panel-description">
            {modelName}
            {benchmark.modelRevision && <> · revision <Identifier value={benchmark.modelRevision} /></>}
          </p>
        </div>
        <Button variant="ghost" size="sm" render={<Link href={benchmarkHref} />}>
          View benchmark <ArrowRight aria-hidden="true" />
        </Button>
      </header>
      {modelSwitch && <div className="ov-measured-switch">{modelSwitch}</div>}

      {heldOutSummary ? (
        <div className="ov-measured-body">
          <StatusIndicator status="success" label="Matching held-out evidence" />
          <dl className="ov-measured-metrics">
            <div>
              <dt>Macro F1</dt>
              <dd className="ov-measured-value">{formatMetric(heldOutSummary.metrics.macro_f1, 'decimal')}</dd>
              <dd className="ov-measured-unit">Held-out test macro F1 · 0–1</dd>
              {heldOutSummary.metrics.macro_f1 == null && heldOutSummary.metric_reasons.macro_f1 && (
                <dd className="ov-measured-unit">{heldOutSummary.metric_reasons.macro_f1.message}</dd>
              )}
            </div>
            <div>
              <dt>Accuracy</dt>
              <dd className="ov-measured-value">{formatMetric(heldOutSummary.metrics.accuracy, 'percent')}</dd>
              <dd className="ov-measured-unit">Held-out test accuracy</dd>
              {heldOutSummary.metrics.accuracy == null && heldOutSummary.metric_reasons.accuracy && (
                <dd className="ov-measured-unit">{heldOutSummary.metric_reasons.accuracy.message}</dd>
              )}
            </div>
          </dl>
          <dl className="ov-provenance">
            <div><dt>Frozen split</dt><dd><Identifier value={heldOutSummary.split_id} /></dd></div>
            <div><dt>Dataset</dt><dd><Identifier value={heldOutSummary.dataset_revision} /></dd></div>
            <div><dt>Samples</dt><dd className="ov-mono">{heldOutSummary.sample_count !== null ? `n = ${heldOutSummary.sample_count.toLocaleString()}` : 'Unknown'}</dd></div>
            {heldOutSummary.protocol?.id && <div><dt>Protocol</dt><dd><Identifier value={heldOutSummary.protocol.id} /></dd></div>}
          </dl>
          <p className="ov-measured-note">
            Measured once on the frozen held-out test split. The activity range and source above do not change these values.
            {benchmark.otherEvidenceUnavailable && ' Bundle-wide evidence for another model is currently unavailable.'}
          </p>
        </div>
      ) : reason?.code === 'BENCHMARK_UNAVAILABLE' ? (
        <ErrorState
          title="Benchmark evidence could not be read"
          detail={reason.message}
          action={<Button variant="secondary" onClick={onRefresh}>Retry</Button>}
        />
      ) : (
        <div className="ov-measured-body is-unavailable">
          <StatusIndicator status="unknown" label="Unavailable" />
          <p className="ov-measured-reason">{reason?.message ?? 'Matching held-out benchmark evidence is unavailable.'}</p>
          <dl className="ov-measured-metrics">
            <div><dt>Macro F1</dt><dd className="ov-measured-value">N/A</dd><dd className="ov-measured-unit">Held-out test macro F1</dd></div>
            <div><dt>Accuracy</dt><dd className="ov-measured-value">N/A</dd><dd className="ov-measured-unit">Held-out test accuracy</dd></div>
          </dl>
          <p className="ov-measured-note">
            No trained-model measurements are shown without matching installed evidence.{' '}
            <Button variant="link" size="sm" render={<Link href={modelUnavailable ? '/testing' : benchmarkHref} />}>
              {modelUnavailable ? 'Open Testing Lab' : 'Open Model Benchmark'}
            </Button>
          </p>
        </div>
      )}
    </section>
  )
}

/* ── Page ─────────────────────────────────────────────────────────────────────────────────── */

export function OverviewView({
  snapshot,
  loading,
  error,
  range,
  provider,
  activeModelId,
  modelSwitch,
  timeZone,
  onRangeChange,
  onProviderChange,
  onRefresh,
  onClearRange,
  onResetProvider,
}: {
  snapshot: OverviewSnapshot | null
  loading: boolean
  error: string | null
  range: OverviewRange
  provider: ProviderSelection
  activeModelId: OverviewModelId | null
  /** The compact model switch for the benchmark snapshot (the header no longer holds a picker). */
  modelSwitch?: ReactNode
  timeZone: string
  onRangeChange: (value: OverviewRange) => void
  onProviderChange: (value: ProviderSelection) => void
  onRefresh: () => void
  onClearRange: () => void
  onResetProvider: () => void
}) {
  const view = useMemo(
    () => (snapshot ? deriveOverviewViewState(snapshot) : null),
    [snapshot],
  )

  const rangeLabel = ranges.find((item) => item.value === range)?.label ?? 'All recorded dates'
  const effectiveProvider = snapshot?.scope?.provider
  const providerCaption = providerScopeLabel(effectiveProvider)
  const isMockScope = effectiveProvider === 'mock' || effectiveProvider === 'all'
  const activityData = snapshot?.activity.status === 'available' ? snapshot.activity.data : null
  const recentAlertsData = snapshot?.recent_alerts.status === 'available' ? snapshot.recent_alerts.data : null

  const readinessStatus = (() => {
    if (error && !snapshot) return { status: 'error' as const, label: 'Local service unavailable' }
    if (loading && !snapshot) return { status: 'processing' as const, label: 'Checking readiness…' }
    if (!view?.readiness.available) return { status: 'warning' as const, label: 'Readiness unavailable' }
    const allTrainedReady =
      view.readiness.service.state === 'ready' &&
      view.readiness.storage.state === 'ready' &&
      view.readiness.sampleTraffic.state === 'ready' &&
      view.readiness.benchmarkEvidence.state === 'ready' &&
      view.readiness.models.every((model) => model.status === 'ready' && model.source === 'trained')
    if (allTrainedReady) return { status: 'success' as const, label: 'Ready for demonstration' }
    if (view.readiness.service.state === 'ready') return { status: 'warning' as const, label: 'Partial readiness' }
    return { status: 'error' as const, label: 'Service unavailable' }
  })()

  return (
    <div className="page-stack ov-page" aria-busy={loading}>
      <header className="page-heading ov-heading">
        <h1 tabIndex={-1}>Overview</h1>
        <p className="ov-lede">Is Prism ready, what have the models predicted, and how did they measure on the held-out test.</p>
        <div className="ov-heading-actions">
          <Button variant="secondary" onClick={onRefresh} loading={loading}>Refresh</Button>
          <Button render={<Link href="/testing" />}><FlaskConical aria-hidden="true" />Open Testing Lab</Button>
        </div>
      </header>

      {error && snapshot && (
        <div className="ov-stale" role="alert">
          <TriangleAlert aria-hidden="true" />
          <span>
            {error} Showing the last confirmed snapshot from{' '}
            <span className="ov-mono">{formatTime(snapshot.read_at, timeZone, { hour: 'numeric', minute: '2-digit', second: '2-digit' })}</span>.
          </span>
          <Button variant="secondary" size="sm" onClick={onRefresh}>Retry</Button>
        </div>
      )}

      {!snapshot && loading ? (
        <LoadingState label="Checking local readiness and activity" detail="Reading service, storage, models, sample traffic, activity, alerts, and benchmark evidence…" skeletonRows={4} />
      ) : !snapshot && error ? (
        <ErrorState
          title="Local service unavailable"
          detail={error}
          action={<Button variant="secondary" onClick={onRefresh}>Retry</Button>}
        />
      ) : view && snapshot ? (
        <>
          <ReadinessStrip
            view={view}
            snapshot={snapshot}
            activeModelId={activeModelId}
            status={readinessStatus}
            timeZone={timeZone}
            onRefresh={onRefresh}
          />

          <section className="ov-observed" aria-labelledby="activity-heading">
            <div className="ov-zone-head">
              <div>
                <div className="ov-zone-title">
                  <h2 id="activity-heading">Observed activity</h2>
                  <Badge variant="outline">Model predictions</Badge>
                  {isMockScope && <Badge variant="mock">MOCK</Badge>}
                </div>
                <p className="ov-zone-caption">
                  {providerCaption} · {rangeLabel} · times in {timeZone}. These are what the models predicted, not ground truth.
                </p>
              </div>
              <div className="ov-controls">
                <PrismTabs label="Time range" className="ov-range">
                  {ranges.map((item) => (
                    <PrismTab
                      key={item.value}
                      selected={range === item.value}
                      aria-label={item.label}
                      title={item.label}
                      onClick={() => onRangeChange(item.value)}
                    >
                      {item.short}
                    </PrismTab>
                  ))}
                </PrismTabs>
                <div className="ov-source">
                  <span id="overview-provider-label" className="ov-control-label">Model source</span>
                  <Select
                    value={provider}
                    items={providerOptions}
                    onValueChange={(next) => { if (next) onProviderChange(next as ProviderSelection) }}
                  >
                    <SelectTrigger aria-labelledby="overview-provider-label" className="ov-source-trigger"><SelectValue /></SelectTrigger>
                    <SelectPopup>
                      {providerOptions.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
                    </SelectPopup>
                  </Select>
                </div>
                {range !== 'all' && <Button variant="ghost" size="sm" onClick={onClearRange}>Clear date range</Button>}
              </div>
            </div>

            {view.activityState === 'unavailable' || !activityData ? (
              <ErrorState
                title="Activity could not be read"
                detail={snapshot.activity.reason?.message ?? 'The activity panel is independent; the rest of Overview remains available.'}
                action={<Button variant="secondary" onClick={onRefresh}>Retry activity</Button>}
              />
            ) : (
              <>
                <ActivityReadouts activity={activityData} providerCaption={providerCaption} />

                <div className="ov-charts">
                  <RequestVolumePanel
                    activity={activityData}
                    activityState={view.activityState}
                    range={range}
                    provider={provider}
                    providerLabel={providerCaption}
                    timeZone={timeZone}
                    onClearRange={onClearRange}
                    onResetProvider={onResetProvider}
                  />
                  <AttackDistributionPanel
                    activity={activityData}
                    fallbackAlertFilter={recentAlertsData?.alert_filter ?? activityData.history_filter}
                    range={range}
                  />
                </div>

                {snapshot.as_of_commit_seq !== null && snapshot.as_of_commit_seq !== undefined && (
                  <p className="ov-scope-note">
                    Read at commit <span className="ov-mono">#{snapshot.as_of_commit_seq}</span> · {providerCaption.toLowerCase()} · saved predictions, not ground truth
                  </p>
                )}
              </>
            )}
          </section>

          <div className="ov-final-row">
            <PrismReveal index={0} className="ov-final-cell">
              <RecentAlertsPanel
                view={view}
                snapshot={snapshot}
                rangeLabel={rangeLabel}
                providerCaption={providerCaption}
                viewAllHref={buildThreatsHref(recentAlertsData?.alert_filter ?? activityData?.history_filter, range)}
                timeZone={timeZone}
                onRefresh={onRefresh}
              />
            </PrismReveal>
            <PrismReveal index={1} className="ov-final-cell">
              <MeasuredBenchmark
                activeModelId={activeModelId}
                benchmark={view.benchmark}
                onRefresh={onRefresh}
                modelSwitch={modelSwitch}
              />
            </PrismReveal>
          </div>
        </>
      ) : null}
    </div>
  )
}

export function OverviewDashboard() {
  const { selectedModel, availableModels, selectModel } = useContext(ModelSelectionContext)
  const { run: simulationRun } = useSimulationSession()
  const [range, setRange] = useState<OverviewRange>('all')
  const [provider, setProvider] = useState<ProviderSelection>('auto')
  const [snapshot, setSnapshot] = useState<OverviewSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  const timeZone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', [])
  const activeModelId = selectedModel?.id ?? null
  const selectedStatus = selectedModel?.status ?? 'none'
  const selectedRevision = selectedModel?.status === 'ready' ? selectedModel.revision : null
  const prevSimulationState = useRef<string | null>(null)

  const loadSnapshot = useCallback(async (signal?: AbortSignal) => {
    setLoading(true)
    try {
      const bounds = buildOverviewRangeBounds(range)
      const data = await fetchOverviewSnapshot(
        {
          ...bounds,
          provider: provider === 'auto' ? undefined : provider,
          selected_model_id: activeModelId ?? undefined,
        },
        signal,
      )
      if (signal?.aborted) return
      setSnapshot(data)
      setError(null)
    } catch (caught) {
      if (signal?.aborted || (caught instanceof DOMException && caught.name === 'AbortError')) return
      const message = caught instanceof OverviewApiError
        ? caught.message
        : 'Overview data could not be loaded. Check the local Prism API and retry.'
      setError(message)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
    // selectedStatus, selectedRevision, availableModels and refreshTick re-read the snapshot when they change.
  }, [range, provider, activeModelId, selectedStatus, selectedRevision, availableModels, refreshTick])

  useEffect(() => {
    const controller = new AbortController()
    void loadSnapshot(controller.signal)
    return () => controller.abort()
  }, [loadSnapshot])

  useEffect(() => {
    const nextState = simulationRun ? `${simulationRun.run_id}:${simulationRun.state}` : null
    if (prevSimulationState.current !== null && prevSimulationState.current !== nextState) {
      setRefreshTick((tick) => tick + 1)
    }
    prevSimulationState.current = nextState
  }, [simulationRun])

  return (
    <OverviewView
      snapshot={snapshot}
      loading={loading}
      error={error}
      range={range}
      provider={provider}
      activeModelId={activeModelId}
      modelSwitch={activeModelId && availableModels.length > 0 ? (
        <ModelBandSwitch
          label="Benchmark snapshot model"
          value={activeModelId}
          onValueChange={selectModel}
          models={modelFamilies.map((family) => ({
            id: family.id,
            name: family.label,
            disabled: availableModels.find((model) => model.id === family.id)?.status !== 'ready',
          }))}
        />
      ) : undefined}
      timeZone={timeZone}
      onRangeChange={setRange}
      onProviderChange={setProvider}
      onRefresh={() => setRefreshTick((tick) => tick + 1)}
      onClearRange={() => setRange('all')}
      onResetProvider={() => setProvider('auto')}
    />
  )
}
