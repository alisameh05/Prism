'use client'

import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import {
  Activity,
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  CircleAlert,
  Clock3,
  Database,
  FileCheck2,
  FlaskConical,
  RefreshCw,
  ShieldCheck,
  ShieldX,
  TriangleAlert,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { useSimulationSession } from '@/components/prism/simulation-session'
import { prismChartAnimation } from '@/components/prism/chart-config'
import { ErrorState, LoadingState, StatusIndicator } from '@/components/prism/status-indicator'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { ModelBandSwitch } from '@/components/prism/model-band-switch'
import { modelFamilies } from '@/lib/prism/model-discovery'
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
} from '@/lib/prism/overview-service'
import { simulationControlsHref, simulationStates } from '@/lib/prism/simulation'

export type ProviderSelection = 'auto' | OverviewProvider

const ranges: Array<{ value: OverviewRange; label: string }> = [
  { value: '24h', label: 'Last 24 hours' },
  { value: '7d', label: 'Last 7 days' },
  { value: '30d', label: 'Last 30 days' },
  { value: 'all', label: 'All recorded dates' },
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

function PanelHeader({ eyebrow, title, titleId, description, action }: {
  eyebrow?: string
  title: string
  titleId: string
  description?: string
  action?: React.ReactNode
}) {
  return (
    <header className="overview-panel-header">
      <div>
        {eyebrow && <p className="eyebrow">{eyebrow}</p>}
        <h2 id={titleId}>{title}</h2>
        {description && <p className="overview-description">{description}</p>}
      </div>
      {action}
    </header>
  )
}

function ReadinessCard({ icon: Icon, label, detail, state, actionHref, actionLabel }: {
  icon: LucideIcon
  label: string
  detail: string
  state: 'ready' | 'unavailable'
  actionHref?: string
  actionLabel?: string
}) {
  return (
    <article className="overview-readiness-card">
      <span className="overview-readiness-icon"><Icon aria-hidden="true" /></span>
      <span className="overview-readiness-copy">
        <strong>{label}</strong>
        <span title={detail}>{detail}</span>
        {state === 'unavailable' && actionHref && actionLabel && (
          <Link className="overview-readiness-link" href={actionHref}>{actionLabel}</Link>
        )}
      </span>
      <StatusIndicator
        status={state === 'ready' ? 'success' : 'unknown'}
        label={state === 'ready' ? 'Available' : 'Unavailable'}
      />
    </article>
  )
}

function RequestVolumeChart({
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

  const rangeLabel = range === 'all' ? 'all dates' : (ranges.find((item) => item.value === range)?.label.toLowerCase() ?? range)
  const intervalNote = intervalMinutes ? ` · ${intervalMinutes}-minute UTC bins` : ''

  return (
    <section className="overview-panel overview-chart-panel" aria-labelledby="volume-title">
      <PanelHeader
        titleId="volume-title"
        eyebrow="OBSERVED ACTIVITY"
        title="Request volume"
        description={`${providerLabel} · ${rangeLabel} · ${timeZone}${intervalNote}`}
        action={
          <Link className="overview-panel-link" href={buildTrafficHref(activity.history_filter, range)}>
            View traffic <ArrowRight aria-hidden="true" />
          </Link>
        }
      />

      {activityState === 'empty' && (
        <div className="overview-inline-state">
          <span>No requests analyzed yet</span>
          <span>Analyze a request in Testing Lab to see local activity here.</span>
          <div className="overview-inline-actions">
            <Link className="overview-text-button" href="/testing">Open Testing Lab</Link>
            {range !== 'all' && (
              <button className="overview-text-button" type="button" onClick={onClearRange}>Clear date range</button>
            )}
          </div>
        </div>
      )}

      {activityState === 'filtered-empty' && (
        <div className="overview-inline-state">
          <span>{range !== 'all' ? 'No requests in this range' : 'No predictions for this model source'}</span>
          <span>
            {range !== 'all'
              ? 'No saved predictions fall within the selected period.'
              : 'Saved predictions exist under another source filter.'}
          </span>
          {range !== 'all' ? (
            <button className="overview-text-button" type="button" onClick={onClearRange}>Clear date range</button>
          ) : provider !== 'auto' ? (
            <button className="overview-text-button" type="button" onClick={onResetProvider}>Use default source</button>
          ) : (
            <Link className="overview-text-button" href="/testing">Open Testing Lab</Link>
          )}
        </div>
      )}

      {activityState === 'loaded' && (
        <>
          <div
            className="overview-chart"
            role="img"
            aria-label={`Request volume line chart with ${data.length} time buckets. Counts are shown in the accessible table below.`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data} margin={{ top: 12, right: 14, bottom: 0, left: -16 }} accessibilityLayer>
                <CartesianGrid stroke="var(--prism-color-hairline)" vertical={false} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} minTickGap={16} />
                <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} />
                <Tooltip contentStyle={{ background: 'var(--prism-color-surface-raised)', border: '1px solid var(--prism-color-hairline-strong)', borderRadius: 8, color: 'var(--prism-color-ink)' }} />
                <Line {...prismChartAnimation} type="monotone" dataKey="count" name="Total requests" stroke="var(--prism-color-chart-total)" strokeWidth={2} dot={{ r: 3, fill: 'var(--prism-color-chart-total)' }} activeDot={{ r: 5 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="overview-chart-legend" aria-label="Chart series">
            <span><i className="legend-total" />Total requests ({activity.total_predictions.toLocaleString()})</span>
          </div>
          <details className="overview-chart-data">
            <summary>View chart data table</summary>
            <div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable request volume data">
              <table className="prism-table">
                <caption className="sr-only">Request volume by time bucket</caption>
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
                        <Link className="overview-text-button" href={buildTrafficHref(point.history_filter, range)}>
                          View bin
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  )
}

function AttackDistribution({
  activity,
  fallbackAlertFilter,
  range,
  onNavigate,
}: {
  activity: OverviewActivityData
  fallbackAlertFilter: OverviewActivityData['history_filter']
  range: OverviewRange
  onNavigate: (href: string) => void
}) {
  const data = useMemo(() => {
    const colorMap = assignCategoryColors(activity.categories)
    return activity.categories.map((entry) => ({
      ...entry,
      displayLabel: entry.category_label ?? entry.category,
      color: colorMap.get(entry.category) ?? 'var(--prism-color-chart-other)',
      href: buildThreatsHref(entry.alert_filter, range),
    }))
  }, [activity.categories, range])

  return (
    <section className="overview-panel overview-chart-panel" aria-labelledby="distribution-title">
      <PanelHeader
        titleId="distribution-title"
        eyebrow="PREDICTED ATTACKS"
        title="Attack distribution"
        description="Predicted categories · count"
        action={
          <Link className="overview-panel-link" href={buildThreatsHref(fallbackAlertFilter, range)}>
            Threat analysis <ArrowRight aria-hidden="true" />
          </Link>
        }
      />

      {data.length === 0 ? (
        <div className="overview-inline-state">
          <span>No alerts in this range</span>
          <span>No malicious predictions were recorded in the selected scope.</span>
        </div>
      ) : (
        <>
          <div className="overview-chart overview-bar-chart" role="img" aria-label="Attack categories ranked by count. An accessible table below provides exact counts and actions.">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, bottom: 0, left: 12 }} accessibilityLayer>
                <CartesianGrid stroke="var(--prism-color-hairline)" horizontal={false} />
                <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} />
                <YAxis type="category" dataKey="displayLabel" width={132} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-body)', fontSize: 11 }} />
                <Tooltip cursor={{ fill: 'var(--prism-color-overlay-soft)' }} contentStyle={{ background: 'var(--prism-color-surface-raised)', border: '1px solid var(--prism-color-hairline-strong)', borderRadius: 8, color: 'var(--prism-color-ink)' }} />
                <Bar
                  {...prismChartAnimation}
                  dataKey="count"
                  name="Predicted malicious requests"
                  radius={[0, 4, 4, 0]}
                  onClick={(_, index) => {
                    const target = data[index]?.href
                    if (target) onNavigate(target)
                  }}
                >
                  {data.map((entry) => <Cell key={entry.category} fill={entry.color} cursor="pointer" />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="overview-category-list" aria-label="Attack categories with exact counts">
            {data.map((entry) => (
              <Link className="overview-category-row" key={entry.category} href={entry.href}>
                <span className="category-swatch" style={{ backgroundColor: entry.color }} aria-hidden="true" />
                <span>{entry.displayLabel}</span>
                <strong>{entry.count.toLocaleString()}</strong>
                <span className="sr-only">Open Threat Analysis filtered to {entry.displayLabel}</span>
              </Link>
            ))}
          </div>
          <details className="overview-chart-data">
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
                        <Link className="overview-text-button" href={entry.href}>View category</Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  )
}

function AlertRow({ alert, timeZone }: { alert: OverviewAlertRow; timeZone: string }) {
  const category = alert.category_label ?? alert.category
  const confidence = `${(alert.confidence * 100).toFixed(1)}%`
  const endpointText = alert.endpoint ?? 'Endpoint unknown'
  const timeLabel = formatTime(alert.analyzed_at, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  const fullTimeLabel = new Intl.DateTimeFormat(undefined, { timeZone, dateStyle: 'full', timeStyle: 'long' }).format(new Date(alert.analyzed_at))

  return (
    <Link
      className="overview-alert-row"
      href={buildAlertDetailHref(alert.alert_id)}
      aria-label={`${alert.source === 'mock' ? 'Mock alert: ' : ''}${category} at ${endpointText}, ${fullTimeLabel}, model confidence estimate ${confidence}, alert ${alert.alert_id}`}
    >
      <span className="overview-alert-icon"><ShieldX aria-hidden="true" /></span>
      <span className="overview-alert-main">
        <strong>{category}</strong>
        <span>
          <code>{endpointText}</code>
          <small>{modeLabels[alert.mode]}</small>
          {alert.source === 'mock' && <span className="overview-mock-pill">MOCK</span>}
        </span>
      </span>
      <span className="overview-alert-time">
        <time dateTime={alert.analyzed_at} aria-label={fullTimeLabel} title={fullTimeLabel}>{timeLabel}</time>
        <small>{alert.model_version}</small>
      </span>
      <span className="overview-confidence">
        <span>Model confidence estimate</span>
        <strong>{confidence}</strong>
      </span>
      <span className="overview-alert-open" aria-hidden="true"><ArrowDownRight /></span>
    </Link>
  )
}

function formatMetricPercent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? 'N/A' : `${(value * 100).toFixed(1)}%`
}

function formatMetricDecimal(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? 'N/A' : value.toFixed(3)
}

function BenchmarkSnapshot({
  activeModelId,
  benchmark,
  onRefresh,
  modelSwitch,
}: {
  activeModelId: OverviewModelId | null
  benchmark: OverviewBenchmarkView
  onRefresh: () => void
  modelSwitch?: React.ReactNode
}) {
  const effectiveModelId = benchmark.selectedModelId ?? activeModelId
  const modelName = effectiveModelId ? modelNames[effectiveModelId] : 'No model selected'
  const benchmarkHref = effectiveModelId ? `/benchmark?model=${encodeURIComponent(effectiveModelId)}` : '/benchmark'
  const { heldOutSummary, reason } = benchmark
  const modelUnavailable = reason?.code === 'MODEL_NOT_SELECTED' || reason?.code === 'MODEL_UNAVAILABLE'

  return (
    <section className="overview-panel overview-benchmark" aria-labelledby="benchmark-title">
      <PanelHeader
        titleId="benchmark-title"
        eyebrow="EVIDENCE · INDEPENDENT OF ACTIVITY FILTERS"
        title="Measured benchmark snapshot"
        description={`${modelName}${benchmark.modelRevision ? ` · revision ${benchmark.modelRevision}` : ''}`}
        action={
          <Link className="overview-panel-link" href={benchmarkHref}>
            View benchmark <ArrowRight aria-hidden="true" />
          </Link>
        }
      />
      {modelSwitch && <div className="overview-model-switch">{modelSwitch}</div>}

      {heldOutSummary ? (
        <div className="overview-evidence-loaded">
          <div className="overview-evidence-provenance">
            <StatusIndicator status="success" label="Matching held-out evidence" />
            <span>
              Dataset <code>{heldOutSummary.dataset_revision ?? 'Unknown'}</code> · Frozen split <code>{heldOutSummary.split_id ?? 'Unknown'}</code>
              {heldOutSummary.sample_count !== null ? ` · n = ${heldOutSummary.sample_count.toLocaleString()}` : ''}
              {heldOutSummary.protocol?.id ? ` · Protocol ${heldOutSummary.protocol.id}` : ''}
            </span>
          </div>
          <dl className="overview-benchmark-metrics">
            <div>
              <dt>Held-out test macro F1</dt>
              <dd>{formatMetricDecimal(heldOutSummary.metrics.macro_f1)}</dd>
              {heldOutSummary.metrics.macro_f1 == null && heldOutSummary.metric_reasons.macro_f1 && (
                <small>{heldOutSummary.metric_reasons.macro_f1.message}</small>
              )}
            </div>
            <div>
              <dt>Held-out test accuracy</dt>
              <dd>{formatMetricPercent(heldOutSummary.metrics.accuracy)}</dd>
              {heldOutSummary.metrics.accuracy == null && heldOutSummary.metric_reasons.accuracy && (
                <small>{heldOutSummary.metric_reasons.accuracy.message}</small>
              )}
            </div>
          </dl>
          <small className="overview-benchmark-note">
            Measured on the frozen held-out test split · independent of observed activity filters.
            {benchmark.otherEvidenceUnavailable && ' Note: bundle-wide evidence for another model is currently unavailable.'}
          </small>
        </div>
      ) : reason?.code === 'BENCHMARK_UNAVAILABLE' ? (
        <ErrorState
          title="Benchmark evidence could not be read"
          detail={reason.message}
          action={<button className="overview-text-button" type="button" onClick={onRefresh}>Retry</button>}
        />
      ) : (
        <div className="overview-evidence-unavailable">
          <StatusIndicator status="unknown" label="Unavailable" />
          <p>{reason?.message ?? 'Matching held-out benchmark evidence is unavailable.'}</p>
          <span>Held-out test macro F1</span>
          <strong>N/A</strong>
          <span>Held-out test accuracy</span>
          <strong>N/A</strong>
          <small>
            No trained-model measurements are shown without matching installed evidence.{' '}
            <Link className="overview-readiness-link" href={modelUnavailable ? '/testing' : benchmarkHref}>
              {modelUnavailable ? 'Open Testing Lab' : 'Open Model Benchmark'}
            </Link>
          </small>
        </div>
      )}
    </section>
  )
}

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
  onNavigate,
}: {
  snapshot: OverviewSnapshot | null
  loading: boolean
  error: string | null
  range: OverviewRange
  provider: ProviderSelection
  activeModelId: OverviewModelId | null
  /** The compact model switch for the benchmark snapshot (the header no longer holds a picker). */
  modelSwitch?: React.ReactNode
  timeZone: string
  onRangeChange: (value: OverviewRange) => void
  onProviderChange: (value: ProviderSelection) => void
  onRefresh: () => void
  onClearRange: () => void
  onResetProvider: () => void
  onNavigate: (href: string) => void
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

  const headerStatus = (() => {
    if (error && !snapshot) return { status: 'error' as const, label: 'Local service unavailable' }
    if (error && snapshot) return { status: 'warning' as const, label: 'Showing last update' }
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
    <div className="page-stack overview-page" aria-busy={loading}>
      <header className="page-heading overview-heading">
        <div>
          <p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p>
          <h1 tabIndex={-1}>Overview</h1>
          <p className="overview-lede">A clear read on local model readiness, observed traffic, and the evidence behind it.</p>
        </div>
        <div className="overview-heading-actions">
          <StatusIndicator status={headerStatus.status} label={headerStatus.label} />
          <button
            className="overview-secondary-button"
            type="button"
            onClick={onRefresh}
            disabled={loading}
          >
            <RefreshCw aria-hidden="true" className={loading ? 'status-spinner' : undefined} />
            {loading ? 'Refreshing…' : 'Refresh'}
          </button>
          <Link className="overview-primary-action" href="/testing">
            <FlaskConical aria-hidden="true" />
            Open Testing Lab
          </Link>
        </div>
      </header>

      {error && snapshot && (
        <div className="overview-stale-banner" role="alert">
          <TriangleAlert aria-hidden="true" />
          <span>
            {error} Showing last confirmed snapshot from {formatTime(snapshot.read_at, timeZone, { hour: 'numeric', minute: '2-digit', second: '2-digit' })}.
          </span>
          <button className="overview-text-button" type="button" onClick={onRefresh}>Retry</button>
        </div>
      )}

      {!snapshot && loading ? (
        <LoadingState label="Checking local readiness and activity" detail="Reading service, storage, models, sample traffic, activity, alerts, and benchmark evidence…" skeletonRows={4} />
      ) : !snapshot && error ? (
        <ErrorState
          title="Local service unavailable"
          detail={error}
          action={<button className="overview-text-button" type="button" onClick={onRefresh}>Retry</button>}
        />
      ) : view ? (
        <>
          <section className="overview-section" aria-labelledby="readiness-heading">
            <div className="overview-section-heading">
              <div>
                <p className="eyebrow">SYSTEM READINESS</p>
                <h2 id="readiness-heading">Ready for local analysis?</h2>
              </div>
              {snapshot && (
                <span className="overview-read-time">
                  Last checked {formatTime(snapshot.read_at, timeZone, { hour: 'numeric', minute: '2-digit', second: '2-digit' })}
                </span>
              )}
            </div>

            {!view.readiness.available ? (
              <ErrorState
                title="System readiness could not be read"
                detail={view.readiness.reason?.message ?? 'Component readiness is unavailable; saved sections remain readable.'}
                action={<button className="overview-text-button" type="button" onClick={onRefresh}>Retry readiness</button>}
              />
            ) : (
              <>
                <div className="overview-readiness-grid">
                  {view.readiness.models.map((model) => (
                    <ReadinessCard
                      key={model.model_id}
                      icon={model.model_id === 'ann' ? Activity : ShieldCheck}
                      label={`${modelNames[model.model_id]}${model.model_id === activeModelId ? ' · Selected' : ''}`}
                      detail={
                        model.status === 'ready'
                          ? `${model.model_version ?? 'Unknown revision'} · ${model.source === 'mock' ? 'Development mock' : 'Trained model'}`
                          : model.reason?.message ?? 'Model unavailable'
                      }
                      state={model.status}
                      actionHref="/testing"
                      actionLabel="Check models in Testing Lab"
                    />
                  ))}
                  <ReadinessCard
                    icon={CircleAlert}
                    label="Local service"
                    detail={view.readiness.service.detail}
                    state={view.readiness.service.state}
                  />
                  <ReadinessCard
                    icon={Database}
                    label="Prediction history"
                    detail={view.readiness.storage.detail}
                    state={view.readiness.storage.state}
                    actionHref="/traffic"
                    actionLabel="Open Request History"
                  />
                  <ReadinessCard
                    icon={Activity}
                    label="Sample traffic"
                    detail={view.readiness.sampleTraffic.detail}
                    state={view.readiness.sampleTraffic.state}
                    actionHref={simulationControlsHref}
                    actionLabel="Check sample pack"
                  />
                  <ReadinessCard
                    icon={FileCheck2}
                    label="Benchmark evidence"
                    detail={view.readiness.benchmarkEvidence.detail}
                    state={view.readiness.benchmarkEvidence.state}
                    actionHref="/benchmark"
                    actionLabel="Open Model Benchmark"
                  />
                </div>

                {view.readiness.activeSimulation && (
                  <div className="overview-simulation-banner" role="status">
                    <div>
                      <strong>Active simulation · {simulationStates[view.readiness.activeSimulation.state]}</strong>
                      <span>
                        {modelNames[view.readiness.activeSimulation.model_id]} ({view.readiness.activeSimulation.model_version}) ·{' '}
                        {view.readiness.activeSimulation.saved_count.toLocaleString()} / {view.readiness.activeSimulation.sample_count.toLocaleString()} saved
                      </span>
                    </div>
                    <Link className="overview-panel-link" href={simulationControlsHref}>
                      Open simulation controls <ArrowRight aria-hidden="true" />
                    </Link>
                  </div>
                )}
              </>
            )}
          </section>

          <section className="overview-activity" aria-labelledby="activity-heading">
            <div className="overview-activity-heading">
              <div>
                <p className="eyebrow">OBSERVED ACTIVITY</p>
                <h2 id="activity-heading">Prediction activity</h2>
                <p className="overview-description">{`${providerCaption} · ${rangeLabel} · ${timeZone}`}</p>
              </div>
              <div className="overview-range-control">
                <label htmlFor="overview-range">Time range</label>
                <select id="overview-range" value={range} onChange={(event) => onRangeChange(event.target.value as OverviewRange)}>
                  {ranges.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
                <label htmlFor="overview-provider">Model source</label>
                <select id="overview-provider" value={provider} onChange={(event) => onProviderChange(event.target.value as ProviderSelection)}>
                  {providerOptions.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
                {range !== 'all' && (
                  <button className="overview-text-button" type="button" onClick={onClearRange}>Clear date range</button>
                )}
              </div>
            </div>

            {view.activityState === 'unavailable' || !activityData ? (
              <ErrorState
                title="Activity could not be read"
                detail={snapshot?.activity.reason?.message ?? 'The activity panel is independent; the rest of Overview remains available.'}
                action={<button className="overview-text-button" type="button" onClick={onRefresh}>Retry activity</button>}
              />
            ) : (
              <>
                <div className="overview-kpi-grid" aria-live="polite" aria-atomic="true">
                  <article className="overview-kpi">
                    <span>Total analyzed</span>
                    <strong><NumberTicker value={activityData.total_predictions} /></strong>
                    <small>{providerCaption}</small>
                    <Activity aria-hidden="true" />
                  </article>
                  <article className="overview-kpi">
                    <span>Predicted legitimate</span>
                    <strong><NumberTicker value={activityData.normal_predictions} /></strong>
                    <small>Of {activityData.total_predictions.toLocaleString()} successfully classified</small>
                    <ShieldCheck aria-hidden="true" />
                  </article>
                  <article className="overview-kpi">
                    <span>Predicted malicious</span>
                    <strong><NumberTicker value={activityData.malicious_predictions} /></strong>
                    <small>Of {activityData.total_predictions.toLocaleString()} successfully classified</small>
                    <ShieldX aria-hidden="true" />
                  </article>
                  <article className="overview-kpi">
                    <span>Predicted malicious share</span>
                    <strong>{activityData.malicious_share === null ? 'N/A' : <NumberTicker value={activityData.malicious_share * 100} decimalPlaces={1} suffix="%" />}</strong>
                    <small>Denominator: {activityData.total_predictions.toLocaleString()} predictions</small>
                    <ArrowUpRight aria-hidden="true" />
                  </article>
                  <article className="overview-kpi">
                    <span>Mean inference time</span>
                    <strong>
                      {activityData.mean_inference_time_ms === null
                        ? 'N/A'
                        : <><NumberTicker value={activityData.mean_inference_time_ms} decimalPlaces={1} /><small> ms</small></>}
                    </strong>
                    <small>n = {activityData.mean_inference_sample_count.toLocaleString()} recorded predictions</small>
                    <Clock3 aria-hidden="true" />
                  </article>
                </div>

                <div className="overview-charts-grid">
                  <RequestVolumeChart
                    activity={activityData}
                    activityState={view.activityState}
                    range={range}
                    provider={provider}
                    providerLabel={providerCaption}
                    timeZone={timeZone}
                    onClearRange={onClearRange}
                    onResetProvider={onResetProvider}
                  />
                  <AttackDistribution
                    activity={activityData}
                    fallbackAlertFilter={recentAlertsData?.alert_filter ?? activityData.history_filter}
                    range={range}
                    onNavigate={onNavigate}
                  />
                </div>

                <p className="overview-scope-note">
                  {isMockScope && <span className="overview-mock-pill">MOCK</span>}
                  <span>
                    {rangeLabel} · {providerCaption} · Times shown in {timeZone}
                    {snapshot?.as_of_commit_seq !== null && snapshot?.as_of_commit_seq !== undefined ? ` · Commit #${snapshot.as_of_commit_seq}` : ''}
                    {' · '}Activity values describe saved predictions, not ground truth.
                  </span>
                </p>
              </>
            )}
          </section>

          <section className="overview-panel overview-alerts" aria-labelledby="alerts-title">
            <PanelHeader
              titleId="alerts-title"
              eyebrow="PREDICTED DETECTIONS"
              title="Recent alerts"
              description={`Up to 5 newest malicious predictions in ${rangeLabel.toLowerCase()} · ${providerCaption.toLowerCase()}`}
              action={
                <Link
                  className="overview-panel-link"
                  href={buildThreatsHref(recentAlertsData?.alert_filter ?? activityData?.history_filter, range)}
                >
                  View all alerts <ArrowRight aria-hidden="true" />
                </Link>
              }
            />

            {view.alertsState === 'unavailable' ? (
              <ErrorState
                title="Alerts could not be read"
                detail={snapshot?.recent_alerts.reason?.message ?? 'Other Overview panels are unaffected.'}
                action={<button className="overview-text-button" type="button" onClick={onRefresh}>Retry alerts</button>}
              />
            ) : view.recentAlerts.length === 0 ? (
              <div className="overview-no-alerts">
                <StatusIndicator status="success" label="No alerts in this range" />
                <span>0 predicted malicious requests</span>
              </div>
            ) : (
              <div className="overview-alert-list">
                {view.recentAlerts.map((alert) => (
                  <AlertRow key={alert.alert_id} alert={alert} timeZone={timeZone} />
                ))}
              </div>
            )}
          </section>

          <BenchmarkSnapshot
            activeModelId={activeModelId}
            benchmark={view.benchmark}
            onRefresh={onRefresh}
            modelSwitch={modelSwitch}
          />
        </>
      ) : null}
    </div>
  )
}

export function OverviewDashboard() {
  const router = useRouter()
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
      onNavigate={(href) => router.push(href)}
    />
  )
}
