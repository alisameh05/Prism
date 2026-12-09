'use client'

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import Link from 'next/link'
import { AnimatePresence, LayoutGroup, motion } from 'motion/react'
import {
  AlertCircle, ArrowLeft, ArrowRight, ChevronRight, CircleHelp, ListFilter, RefreshCw, X,
} from 'lucide-react'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { PrismFigureCaption, PrismTab, PrismTabs } from '@/components/prism/shared-ui'
import {
  formatTrafficFullTimestamp, formatTrafficTimestamp, MockTag, ModelMark, modeLabels, modelLabel,
} from '@/components/prism/traffic-shared'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Meter } from '@/components/ui/meter'
import { Pagination, PaginationContent, PaginationItem, PaginationNext, PaginationPrevious } from '@/components/ui/pagination'
import { Popover, PopoverDescription, PopoverPopup, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tooltip, TooltipPopup, TooltipTrigger } from '@/components/ui/tooltip'
import { shortRevision } from '@/lib/prism/model-identity'
import { prismDuration, prismSpring } from '@/lib/prism/motion'
import {
  buildAlertDetailHref,
  buildRequestFromAlertHref,
  buildThreatReturnScope,
  defaultAlertPageSize,
  filterToScopeState,
  readAlertDetail,
  readSavedAlerts,
  readThreatSummary,
  ThreatApiError,
  threatViewOutcome,
  type AlertProvider,
  type AlertProviderFilter,
  type AlertQueryFilter,
  type SavedAlertDetail,
  type SavedAlertsPage,
  type SavedAlertSummary,
  type ThreatRangePreset,
  type ThreatScopeState,
  type ThreatSummary,
  type ThreatTimelineBin,
} from '@/lib/prism/threat-service'
import { cn } from '@/lib/utils'

export type InitialThreatScope = {
  range?: ThreatRangePreset
  fromTs?: string | null
  toTs?: string | null
  provider?: AlertProviderFilter
  runId?: string | null
  asOfCommitSeq?: number | null
  category?: string
  endpoint?: string
  includeUnknownEndpoint?: 'true' | 'false' | null
  page?: number
}

const rangeHours: Record<'24h' | '7d' | '30d', number> = { '24h': 24, '7d': 24 * 7, '30d': 24 * 30 }

const providerLabels: Record<AlertProvider, string> = {
  trained: 'Trained',
  mock: 'Development mock',
  all: 'All sources',
}

const providerFilterLabels: Record<AlertProviderFilter, string> = {
  auto: 'Default source',
  trained: 'Trained',
  mock: 'Development mock',
  all: 'All sources',
}

const rangeTabs: Array<{ value: Exclude<ThreatRangePreset, 'custom'>; short: string; label: string }> = [
  { value: '24h', short: '24h', label: 'Last 24 hours' },
  { value: '7d', short: '7d', label: 'Last 7 days' },
  { value: '30d', short: '30d', label: 'Last 30 days' },
  { value: 'all', short: 'All', label: 'All recorded time' },
]

const categoryPalette = [
  'var(--prism-color-chart-category-1)',
  'var(--prism-color-chart-category-2)',
  'var(--prism-color-chart-category-3)',
  'var(--prism-color-chart-category-4)',
  'var(--prism-color-chart-category-5)',
]

// Same fixed slots as the Overview's attack distribution, so a category keeps its colour on every page.
const canonicalCategoryColors: Record<string, string> = {
  sql_injection: categoryPalette[0],
  command_injection: categoryPalette[1],
  xss: categoryPalette[2],
  cross_site_scripting: categoryPalette[2],
  path_traversal: categoryPalette[3],
  ssrf: categoryPalette[4],
}

const otherColor = 'var(--prism-color-chart-other)'
const unknownEndpointColor = 'var(--prism-color-status-warning)'

function assignCategoryColors(categories: Array<{ category: string }>): Map<string, string> {
  const assigned = new Map<string, string>()
  const used = new Set<string>()
  const unmapped: string[] = []

  const sortedIds = [...new Set(categories.map((entry) => entry.category))].sort((a, b) => a.localeCompare(b))
  for (const id of sortedIds) {
    const fixed = canonicalCategoryColors[id.toLowerCase()]
    if (fixed) {
      assigned.set(id, fixed)
      used.add(fixed)
    } else {
      unmapped.push(id)
    }
  }
  const free = categoryPalette.filter((color) => !used.has(color))
  unmapped.forEach((id, index) => {
    assigned.set(id, free[index] ?? otherColor)
  })
  return assigned
}

function formatTime(value: string, timeZone: string, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(undefined, { timeZone, ...options }).format(new Date(value))
}

function formatBinRange(bin: { from_ts: string; to_ts: string | null }, timeZone: string) {
  const start = formatTime(bin.from_ts, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  if (!bin.to_ts) return `From ${start}`
  const end = formatTime(bin.to_ts, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  return `${start} – ${end}`
}

function formatBinTick(bin: ThreatTimelineBin, intervalMinutes: number | null, timeZone: string) {
  if (intervalMinutes !== null && intervalMinutes < 1440) {
    return formatTime(bin.from_ts, timeZone, { hour: 'numeric', minute: '2-digit' })
  }
  return formatTime(bin.from_ts, timeZone, { month: 'short', day: 'numeric' })
}

function formatSpan(minutes: number) {
  if (minutes < 60) return `${minutes} min`
  if (minutes < 1440) {
    const hours = Math.floor(minutes / 60)
    const rest = minutes % 60
    return rest ? `${hours} h ${rest} min` : `${hours} h`
  }
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  return hours ? `${days} d ${hours} h` : `${days} d`
}

function toLocalDatetimeInput(iso: string | null | undefined) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function fromLocalDatetimeInput(value: string): string | null {
  if (!value.trim()) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

function resolveRangeBounds(
  range: ThreatRangePreset,
  customFrom: string,
  customTo: string,
  exactFrom: string | null,
  exactTo: string | null,
): { fromTs: string | null; toTs: string | null; error: string | null } {
  if (range === 'all') return { fromTs: null, toTs: null, error: null }
  if (range === 'custom') {
    const fromTs = exactFrom ?? (customFrom ? fromLocalDatetimeInput(customFrom) : null)
    const toTs = exactTo ?? (customTo ? fromLocalDatetimeInput(customTo) : null)
    if ((customFrom && !fromTs) || (customTo && !toTs)) {
      return { fromTs: null, toTs: null, error: 'Enter valid start and end dates.' }
    }
    if (fromTs && toTs && Date.parse(fromTs) >= Date.parse(toTs)) {
      return { fromTs: null, toTs: null, error: 'Start time must be earlier than end time.' }
    }
    return { fromTs: fromTs ?? null, toTs: toTs ?? null, error: null }
  }
  if (exactFrom || exactTo) {
    return { fromTs: exactFrom, toTs: exactTo, error: null }
  }
  return {
    fromTs: new Date(Date.now() - rangeHours[range] * 3_600_000).toISOString(),
    toTs: null,
    error: null,
  }
}

function endpointLabel(endpoint: string | null) {
  return endpoint || 'Endpoint unknown'
}

function shortId(id: string) {
  return id.length > 8 ? id.slice(0, 8) : id
}

export type ThreatAnalysisViewProps = {
  summary: ThreatSummary | null
  alerts: SavedAlertsPage | null
  loading: boolean
  error: string | null
  missingRun: boolean
  range: ThreatRangePreset
  customFrom: string
  customTo: string
  rangeError: string | null
  provider: AlertProviderFilter
  category: string
  endpoint: string
  runId: string | null
  activeBinFrom: string | null
  categoryOptions: Array<{ category: string; label: string }>
  endpointOptions: Array<{ value: string; label: string }>
  filtersActive: boolean
  returnScope: string
  timeZone: string
  lastRefreshedAt: string
  onRangeChange: (value: ThreatRangePreset) => void
  onCustomFromChange: (value: string) => void
  onCustomToChange: (value: string) => void
  onApplyCustomRange: () => void
  onCategoryChange: (value: string) => void
  onEndpointChange: (value: string) => void
  onProviderChange: (value: AlertProviderFilter) => void
  onClearFilters: () => void
  onClearRun: () => void
  onRefresh: () => void
  onRetry: () => void
  onDrillDown: (filter: AlertQueryFilter) => void
  onPageChange: (page: number) => void
}

/* ── Scope totals ─────────────────────────────────────────────────────────────────────────── */

function ScopeReadouts({
  summary,
  isMockScope,
  onDrillDown,
  onClearEndpoint,
  endpointActive,
}: {
  summary: ThreatSummary
  isMockScope: boolean
  onDrillDown: (filter: AlertQueryFilter) => void
  onClearEndpoint: () => void
  endpointActive: boolean
}) {
  const unknownFilter = summary.unknown_endpoint_filter
  const unknownActive = endpointActive && summary.scope.endpoint === 'unknown'
  return <dl className="ta-readouts" aria-label="Scoped alert totals">
    <div className="ta-readout">
      <dt>Total alerts{isMockScope && <Badge variant="mock" size="sm">Mock</Badge>}</dt>
      <dd className="ta-readout-value"><NumberTicker value={summary.total_alerts} /></dd>
      <dd className="ta-readout-meta">{isMockScope ? 'Saved mock malicious predictions in scope' : 'Saved malicious predictions in scope'}</dd>
    </div>
    <div className="ta-readout">
      <dt>Detected categories</dt>
      <dd className="ta-readout-value"><NumberTicker value={summary.distinct_categories} /></dd>
      <dd className="ta-readout-meta">Distinct predicted attack types</dd>
    </div>
    <div className="ta-readout" data-tone="warning">
      <dt><CircleHelp aria-hidden="true" />Endpoint unknown</dt>
      <dd className="ta-readout-value"><NumberTicker value={summary.unknown_endpoint_count} /></dd>
      <dd className="ta-readout-meta">
        <span>Alerts without a parsed endpoint</span>
        {unknownFilter && <Button
          variant="link"
          size="sm"
          className="ta-readout-action"
          aria-pressed={unknownActive}
          onClick={() => (unknownActive ? onClearEndpoint() : onDrillDown(unknownFilter))}
        >
          {unknownActive ? 'Clear unknown filter' : 'Inspect unknown endpoints'}
        </Button>}
      </dd>
    </div>
  </dl>
}

/* ── Timeline: bars per bin, long quiet stretches folded into labelled gaps ──────────────── */

const foldThreshold = 3

type TimelineSegment =
  | { kind: 'bin'; key: string; bin: ThreatTimelineBin; startsCluster: boolean; clusterIndex: number }
  | { kind: 'gap'; key: string; fromTs: string; toTs: string | null; binCount: number; minutes: number | null }

function foldTimeline(bins: ThreatTimelineBin[], intervalMinutes: number | null): TimelineSegment[] {
  const segments: TimelineSegment[] = []
  let index = 0
  let clusterIndex = 0
  let afterGap = true
  const pushBin = (bin: ThreatTimelineBin) => {
    segments.push({ kind: 'bin', key: bin.from_ts, bin, startsCluster: afterGap, clusterIndex: afterGap ? 0 : clusterIndex })
    clusterIndex = afterGap ? 1 : clusterIndex + 1
    afterGap = false
  }
  while (index < bins.length) {
    if (bins[index].count > 0) {
      pushBin(bins[index])
      index += 1
      continue
    }
    let end = index
    while (end < bins.length && bins[end].count === 0) end += 1
    const run = end - index
    if (run >= foldThreshold) {
      segments.push({
        kind: 'gap',
        key: `gap-${bins[index].from_ts}`,
        fromTs: bins[index].from_ts,
        toTs: bins[end - 1].to_ts,
        binCount: run,
        minutes: intervalMinutes !== null ? run * intervalMinutes : null,
      })
      afterGap = true
    } else {
      for (let k = index; k < end; k += 1) pushBin(bins[k])
    }
    index = end
  }
  return segments
}

function isTimelineBinSelected(
  bin: ThreatTimelineBin,
  binCount: number,
  activeBinFrom: string | null,
  scopeFromTs: string | null,
) {
  return activeBinFrom === bin.from_ts || (binCount === 1 && Boolean(scopeFromTs) && scopeFromTs === bin.from_ts)
}

function ChartData({ summary, children }: { summary: string; children: ReactNode }) {
  return <details className="ta-chart-data">
    <summary>{summary}</summary>
    {children}
  </details>
}

function TimelineSection({
  summary,
  alerts,
  returnScope,
  timeZone,
  activeBinFrom,
  colorMap,
  onDrillDown,
  onClearTime,
}: {
  summary: ThreatSummary
  alerts: SavedAlertsPage
  returnScope: string
  timeZone: string
  activeBinFrom: string | null
  colorMap: Map<string, string>
  onDrillDown: (filter: AlertQueryFilter) => void
  onClearTime: () => void
}) {
  const { timeline } = summary
  const bins = timeline.bins
  const maxCount = Math.max(1, ...bins.map((bin) => bin.count))
  const segments = useMemo(() => foldTimeline(bins, timeline.interval_minutes), [bins, timeline.interval_minutes])
  const foldedCount = segments.filter((segment) => segment.kind === 'gap').length
  const intervalText = timeline.interval_minutes !== null
    ? `${timeline.interval_minutes}-minute ${timeline.zone} bins · displayed in ${timeZone}`
    : `No matching time bins · ${timeZone}`
  const hasSelectedBin = bins.some((bin) => isTimelineBinSelected(bin, bins.length, activeBinFrom, summary.scope.from_ts))
  const timeFiltered = activeBinFrom !== null || summary.scope.from_ts !== null || summary.scope.to_ts !== null

  return <section className="ta-section ta-timeline-section" aria-labelledby="threat-timeline-title">
    <div className="ta-section-head">
      <div className="ta-section-title">
        <h2 id="threat-timeline-title">Alerts over time</h2>
        <p>{intervalText}. Choose a bar to filter everything to that time.</p>
      </div>
      {timeFiltered && <Button variant="ghost" size="sm" onClick={onClearTime}><X aria-hidden="true" />Clear time filter</Button>}
    </div>

    {bins.length > 0 ? (
      <>
        <div className="ta-timeline-scroll" tabIndex={0} role="region" aria-label="Scrollable threat timeline chart">
          <LayoutGroup id="threat-timeline">
            <ol className="ta-timeline" aria-label="Alert counts by time bin">
              {segments.map((segment) => {
                if (segment.kind === 'gap') {
                  const span = segment.minutes !== null ? formatSpan(segment.minutes) : `${segment.binCount} bins`
                  return <li key={segment.key} className="ta-gap">
                    <span className="ta-gap-line" aria-hidden="true" />
                    <span className="ta-gap-label" aria-hidden="true">{span}<br />no alerts</span>
                    <span className="sr-only">{span} with no alerts, {formatBinRange({ from_ts: segment.fromTs, to_ts: segment.toTs }, timeZone)}, folded</span>
                  </li>
                }
                const { bin } = segment
                const selected = isTimelineBinSelected(bin, bins.length, activeBinFrom, summary.scope.from_ts)
                const rangeLabel = formatBinRange(bin, timeZone)
                const showTick = segment.startsCluster || segment.clusterIndex % 3 === 0
                const share = bin.count / maxCount
                const noun = bin.count === 1 ? 'alert' : 'alerts'
                return <li key={segment.key} className="ta-bin-item">
                  <button
                    type="button"
                    className={cn('ta-bin', bin.count > 0 && 'has-alerts', selected && 'is-selected')}
                    aria-pressed={selected}
                    aria-label={`${bin.count} ${noun} during ${rangeLabel}. ${selected ? 'Clear this time filter.' : 'Filter to this bin.'}`}
                    title={`${bin.count} ${noun} · ${rangeLabel}`}
                    onClick={() => (selected ? onClearTime() : onDrillDown(bin.alert_filter))}
                  >
                    {selected && <motion.span layoutId="threat-bin-selection" className="ta-bin-plate" transition={prismSpring.glide} aria-hidden="true" />}
                    <span className="ta-bin-count" aria-hidden="true">{bin.count > 0 ? bin.count.toLocaleString() : ''}</span>
                    <span className="ta-bin-track" aria-hidden="true">
                      <span
                        className="ta-bin-bar"
                        style={{ '--ta-bar-share': bin.count ? Math.max(0.06, share) : 0 } as CSSProperties}
                      />
                    </span>
                    <span className="ta-bin-tick" aria-hidden="true">{showTick ? formatBinTick(bin, timeline.interval_minutes, timeZone) : ''}</span>
                  </button>
                </li>
              })}
            </ol>
          </LayoutGroup>
        </div>

        <PrismFigureCaption figure="1" className="ta-caption">
          <span>Saved alerts per {timeline.interval_minutes !== null ? `${timeline.interval_minutes}-minute` : ''} bin · count · n = {summary.total_alerts.toLocaleString()}</span>
          {foldedCount > 0 && <span>Stretches of {foldThreshold}+ empty bins are folded and labelled</span>}
        </PrismFigureCaption>

        {hasSelectedBin && (
          <div className="ta-bin-alerts" aria-live="polite">
            <strong>Alerts in selected time bin ({alerts.matching_count.toLocaleString()})</strong>
            {alerts.rows.length > 0 ? (
              <ul>
                {alerts.rows.map((alert) => (
                  <li key={alert.alert_id}>
                    <Link className="ta-bin-alert" href={buildAlertDetailHref(alert.alert_id, returnScope)}>
                      <span className="ta-swatch" style={{ background: colorMap.get(alert.category) ?? otherColor }} aria-hidden="true" />
                      {alert.category_label ?? alert.category}
                      <span className="ta-bin-alert-endpoint">{endpointLabel(alert.endpoint)}</span>
                      <span className="sr-only"> · View alert {alert.alert_id}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p>No alerts recorded in this time bin.</p>
            )}
          </div>
        )}

        <ChartData summary="View timeline data table">
          <div className="prism-table-wrap" tabIndex={0} role="region" aria-label="Scrollable threat timeline data">
            <table className="prism-table">
              <caption className="sr-only">Alert counts by time bin</caption>
              <thead>
                <tr>
                  <th scope="col">Time ({timeZone})</th>
                  <th scope="col">UTC window</th>
                  <th scope="col" className="numeric">Alerts</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {bins.map((bin) => {
                  const selected = isTimelineBinSelected(bin, bins.length, activeBinFrom, summary.scope.from_ts)
                  return (
                    <tr key={bin.from_ts}>
                      <th scope="row">{formatBinRange(bin, timeZone)}</th>
                      <td><code>{bin.from_ts}</code> → <code>{bin.to_ts ?? 'open'}</code></td>
                      <td className="numeric">{bin.count.toLocaleString()}</td>
                      <td>
                        <Button
                          variant="outline"
                          size="sm"
                          aria-pressed={selected}
                          onClick={() => (selected ? onClearTime() : onDrillDown(bin.alert_filter))}
                        >
                          {selected ? 'Clear bin' : 'Filter to bin'}
                        </Button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </ChartData>
      </>
    ) : (
      <p className="ta-chart-empty">No alerts fall within a timeline bin for this scope.</p>
    )}
  </section>
}

/* ── Rankings: bar lists for categories and endpoints ─────────────────────────────────────── */

type RankItem = {
  key: string
  label: string
  count: number
  selected: boolean
  color: string
  filter: AlertQueryFilter | null
  isUnknown?: boolean
}

function RankingSection({
  id,
  title,
  description,
  figure,
  caption,
  items,
  mono = false,
  emptyText,
  tableSummaryLabel,
  tableAriaLabel,
  tableCaption,
  columnLabel,
  filterLabel,
  clearLabel,
  onDrillDown,
  onClear,
}: {
  id: string
  title: string
  description: string
  figure: string
  caption: string
  items: RankItem[]
  mono?: boolean
  emptyText: string
  tableSummaryLabel: string
  tableAriaLabel: string
  tableCaption: string
  columnLabel: string
  filterLabel: string
  clearLabel: string
  onDrillDown: (filter: AlertQueryFilter) => void
  onClear: () => void
}) {
  const max = Math.max(1, ...items.map((item) => item.count))
  const titleId = `${id}-title`
  const toggle = (item: RankItem) => {
    if (item.selected) onClear()
    else if (item.filter) onDrillDown(item.filter)
  }

  return <section className="ta-section ta-rank-section" aria-labelledby={titleId}>
    <div className="ta-section-head">
      <div className="ta-section-title">
        <h2 id={titleId}>{title}</h2>
        <p>{description}</p>
      </div>
    </div>

    {items.length > 0 ? (
      <>
        <LayoutGroup id={id}>
          <ol className="ta-ranks" aria-label={`${title}, ranked by alert count`}>
            <AnimatePresence initial={false}>
              {items.map((item) => (
                <motion.li
                  key={item.key}
                  layout="position"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0, transition: { duration: prismDuration.fast } }}
                  transition={{ layout: prismSpring.glide, opacity: { duration: prismDuration.base } }}
                >
                  <button
                    type="button"
                    className={cn('ta-rank', item.selected && 'is-selected', item.isUnknown && 'is-unknown')}
                    aria-pressed={item.selected}
                    onClick={() => toggle(item)}
                  >
                    {item.selected && <motion.span layoutId={`${id}-selection`} className="ta-rank-plate" transition={prismSpring.glide} aria-hidden="true" />}
                    <span className="ta-rank-track">
                      <span
                        className="ta-rank-fill"
                        style={{ '--ta-bar-share': item.count / max, '--ta-bar-color': item.color } as CSSProperties}
                        aria-hidden="true"
                      />
                      <span className={cn('ta-rank-label', mono && 'is-mono')} title={item.label}>
                        {item.isUnknown
                          ? <CircleHelp aria-hidden="true" className="ta-rank-icon" />
                          : <span className="ta-swatch" style={{ background: item.color }} aria-hidden="true" />}
                        <span className="ta-rank-text">{item.label}</span>
                      </span>
                    </span>
                    <span className="ta-rank-count">{item.count.toLocaleString()}</span>
                    <span className="sr-only">{item.selected ? `, selected. ${clearLabel}.` : `. ${filterLabel}.`}</span>
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ol>
        </LayoutGroup>

        <PrismFigureCaption figure={figure} className="ta-caption"><span>{caption}</span></PrismFigureCaption>

        <ChartData summary={tableSummaryLabel}>
          <div className="prism-table-wrap" tabIndex={0} role="region" aria-label={tableAriaLabel}>
            <table className="prism-table">
              <caption className="sr-only">{tableCaption}</caption>
              <thead>
                <tr>
                  <th scope="col">{columnLabel}</th>
                  <th scope="col" className="numeric">Alerts</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.key}>
                    <th scope="row">
                      <span className={cn(mono && 'tr-mono', item.isUnknown && 'ta-unknown')}>{item.label}</span>
                    </th>
                    <td className="numeric">{item.count.toLocaleString()}</td>
                    <td>
                      <Button variant="outline" size="sm" aria-pressed={item.selected} onClick={() => toggle(item)}>
                        {item.selected ? clearLabel : filterLabel}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartData>
      </>
    ) : (
      <p className="ta-chart-empty">{emptyText}</p>
    )}
  </section>
}

/* ── Alert ledger ─────────────────────────────────────────────────────────────────────────── */

function AlertIdCell({ alert }: { alert: SavedAlertSummary }) {
  return <Tooltip>
    <TooltipTrigger render={<span className="ta-alert-id" />}>
      <span aria-hidden="true">{shortId(alert.alert_id)}</span>
      <span className="sr-only">Alert {alert.alert_id}, request {alert.request_id}</span>
    </TooltipTrigger>
    <TooltipPopup side="top" className="tr-model-tooltip">
      <span>Alert <span className="tr-mono">{alert.alert_id}</span></span>
      <span>Request <span className="tr-mono">{alert.request_id}</span></span>
    </TooltipPopup>
  </Tooltip>
}

function AlertLedger({
  rows,
  returnScope,
  colorMap,
}: {
  rows: SavedAlertSummary[]
  returnScope: string
  colorMap: Map<string, string>
}) {
  return <div className="tr-table-scroll" tabIndex={0} role="region" aria-label="Scrollable security alerts table">
    <table className="prism-table tr-table ta-ledger">
      <caption className="sr-only">Saved security alert records and their linked request IDs</caption>
      <thead>
        <tr>
          <th scope="col">Time</th>
          <th scope="col">Predicted category</th>
          <th scope="col">Endpoint</th>
          <th scope="col" className="numeric">Confidence</th>
          <th scope="col">Model · mode</th>
          <th scope="col">Alert</th>
          <th scope="col" className="tr-go"><span className="sr-only">Open</span></th>
        </tr>
      </thead>
      <tbody>
        <AnimatePresence initial={false}>
          {rows.map((alert) => {
            const categoryText = alert.category_label ?? alert.category
            const fullTime = formatTrafficFullTimestamp(alert.analyzed_at)
            const endpointText = endpointLabel(alert.endpoint)
            const detailHref = buildAlertDetailHref(alert.alert_id, returnScope)
            const isMock = alert.source === 'mock'
            return (
              <motion.tr
                key={alert.alert_id}
                layout="position"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0, transition: { duration: prismDuration.fast } }}
                transition={{ layout: prismSpring.glide, opacity: { duration: prismDuration.base } }}
              >
                <td>
                  <time className="tr-time" dateTime={alert.analyzed_at} title={fullTime} aria-label={fullTime}>
                    {formatTrafficTimestamp(alert.analyzed_at)}
                  </time>
                </td>
                <td className="ta-category-cell">
                  <Link
                    className="tr-row-link ta-row-link"
                    href={detailHref}
                    aria-label={`View alert ${alert.alert_id}, ${categoryText}, ${endpointText}, request ${alert.request_id}`}
                  >
                    <span className="ta-swatch" style={{ background: colorMap.get(alert.category) ?? otherColor }} aria-hidden="true" />
                    <span className="ta-category-name">{categoryText}</span>
                  </Link>
                </td>
                <td className="ta-endpoint-cell">
                  {alert.endpoint
                    ? <span className="tr-endpoint" title={alert.endpoint}>{alert.endpoint}</span>
                    : <span className="ta-unknown"><CircleHelp aria-hidden="true" />Endpoint unknown</span>}
                </td>
                <td className="numeric">{(alert.confidence * 100).toFixed(1)}%</td>
                <td>
                  <span className="tr-model-cell">
                    <ModelMark modelId={alert.model_id} version={alert.model_version} source={alert.source} />
                    <span className="tr-mode">{modeLabels[alert.mode]}</span>
                    {isMock && <MockTag />}
                  </span>
                </td>
                <td><AlertIdCell alert={alert} /></td>
                <td className="tr-go" aria-hidden="true"><ChevronRight /></td>
              </motion.tr>
            )
          })}
        </AnimatePresence>
      </tbody>
    </table>
  </div>
}

/* ── Scope controls: range tabs, Filters popover, chips ───────────────────────────────────── */

type ScopeChip = { key: string; label: string; onRemove: () => void; removeLabel: string }

function FilterSelect({ id, label, value, items, onChange }: {
  id: string
  label: string
  value: string
  items: Array<{ value: string; label: string }>
  onChange: (next: string) => void
}) {
  return <div className="tr-filter-field">
    <span id={id} className="tr-filter-label">{label}</span>
    <Select value={value} items={items} onValueChange={(next) => { if (next) onChange(String(next)) }}>
      <SelectTrigger aria-labelledby={id} className="tr-filter-trigger"><SelectValue /></SelectTrigger>
      <SelectPopup align="start">
        {items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
      </SelectPopup>
    </Select>
  </div>
}

export function ThreatAnalysisView({
  summary,
  alerts,
  loading,
  error,
  missingRun,
  range,
  customFrom,
  customTo,
  rangeError,
  provider,
  category,
  endpoint,
  runId,
  activeBinFrom,
  categoryOptions,
  endpointOptions,
  filtersActive,
  returnScope,
  timeZone,
  lastRefreshedAt,
  onRangeChange,
  onCustomFromChange,
  onCustomToChange,
  onApplyCustomRange,
  onCategoryChange,
  onEndpointChange,
  onProviderChange,
  onClearFilters,
  onClearRun,
  onRefresh,
  onRetry,
  onDrillDown,
  onPageChange,
}: ThreatAnalysisViewProps) {
  const effectiveProvider = summary?.scope.provider ?? alerts?.scope.provider ?? null
  const isMockScope = effectiveProvider === 'mock'
  const outcome = summary && alerts ? threatViewOutcome(summary, alerts, filtersActive) : null
  const colorMap = useMemo(
    () => assignCategoryColors([...categoryOptions, ...(summary?.categories ?? [])]),
    [categoryOptions, summary?.categories],
  )
  const snapshotCutoff = alerts?.as_of_commit_seq ?? summary?.as_of_commit_seq ?? null
  const activeEndpointLabel = endpoint !== 'all' && endpoint !== 'unknown'
    ? (endpointOptions.find((item) => item.value === endpoint)?.label ?? null)
    : null

  const categoryItems: RankItem[] = useMemo(
    () => (summary?.categories ?? []).map((entry) => ({
      key: entry.category,
      label: entry.category_label ?? entry.category,
      count: entry.count,
      selected: category === entry.category,
      color: colorMap.get(entry.category) ?? otherColor,
      filter: entry.alert_filter,
    })),
    [category, colorMap, summary?.categories],
  )

  const endpointItems: RankItem[] = useMemo(() => {
    if (!summary) return []
    const items: RankItem[] = summary.known_endpoints.map((entry) => ({
      key: entry.endpoint_filter,
      label: entry.endpoint,
      count: entry.count,
      selected: endpoint === entry.endpoint_filter || (activeEndpointLabel !== null && entry.endpoint === activeEndpointLabel),
      color: otherColor,
      filter: entry.alert_filter,
      isUnknown: false,
    }))
    if (summary.unknown_endpoint_count > 0 && summary.unknown_endpoint_filter) {
      items.push({
        key: 'unknown',
        label: 'Endpoint unknown',
        count: summary.unknown_endpoint_count,
        selected: endpoint === 'unknown',
        color: unknownEndpointColor,
        filter: summary.unknown_endpoint_filter,
        isUnknown: true,
      })
    }
    return items
  }, [activeEndpointLabel, endpoint, summary])

  const categorySelectItems = [{ value: 'all', label: 'All categories' }, ...categoryOptions.map((item) => ({ value: item.category, label: item.label }))]
  const endpointSelectItems = [{ value: 'all', label: 'All endpoints' }, { value: 'unknown', label: 'Endpoint unknown' }, ...endpointOptions]
  const providerSelectItems = (Object.keys(providerFilterLabels) as AlertProviderFilter[]).map((value) => ({ value, label: providerFilterLabels[value] }))
  const panelFilterCount = [range === 'custom', category !== 'all', endpoint !== 'all', provider !== 'auto'].filter(Boolean).length

  const timeChipLabel = (() => {
    if (range !== 'custom') return null
    const fromTs = summary?.scope.from_ts ?? fromLocalDatetimeInput(customFrom)
    const toTs = summary?.scope.to_ts ?? fromLocalDatetimeInput(customTo)
    if (fromTs && toTs) return `Time: ${formatBinRange({ from_ts: fromTs, to_ts: toTs }, timeZone)}`
    if (fromTs) return `Time: from ${formatTime(fromTs, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}`
    if (toTs) return `Time: until ${formatTime(toTs, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}`
    return 'Time: custom range'
  })()

  const chips: ScopeChip[] = []
  if (timeChipLabel) chips.push({ key: 'time', label: timeChipLabel, removeLabel: 'Remove time filter', onRemove: () => onRangeChange('all') })
  if (category !== 'all') {
    const label = categoryOptions.find((item) => item.category === category)?.label ?? category
    chips.push({ key: 'category', label: `Category: ${label}`, removeLabel: `Remove category filter ${label}`, onRemove: () => onCategoryChange('all') })
  }
  if (endpoint !== 'all') {
    const label = endpoint === 'unknown' ? 'Endpoint unknown' : (activeEndpointLabel ?? endpoint)
    chips.push({ key: 'endpoint', label: `Endpoint: ${label}`, removeLabel: `Remove endpoint filter ${label}`, onRemove: () => onEndpointChange('all') })
  }
  if (provider !== 'auto') {
    chips.push({ key: 'provider', label: `Source: ${providerFilterLabels[provider]}`, removeLabel: 'Remove model source filter', onRemove: () => onProviderChange('auto') })
  }
  if (runId) chips.push({ key: 'run', label: `Run: ${runId}`, removeLabel: 'Show all runs', onRemove: onClearRun })

  const showBoard = !missingRun && summary && alerts && outcome !== 'empty'

  return <div className="page-stack tr-page ta-page">
    <header className="page-heading tr-heading">
      <h1 tabIndex={-1}>Threat Analysis</h1>
      <p className="tr-lede">
        Saved malicious predictions by time, attack category and endpoint. Choose any bar to narrow everything to it, then open an alert to reach its exact request.
      </p>
      <div className="tr-heading-actions ta-heading-actions">
        {isMockScope && <StatusIndicator status="warning" label="Development mock scope" compact />}
        {runId && <Button variant="outline" render={<Link href={`/traffic?${new URLSearchParams({ view: 'history', run_id: runId })}`} />}>
          View run history
        </Button>}
        <Button
          variant="outline"
          aria-disabled={loading || undefined}
          className={loading ? 'is-busy' : undefined}
          onClick={() => { if (!loading) onRefresh() }}
        >
          <RefreshCw aria-hidden="true" className="tr-refresh-icon" />Refresh alerts
        </Button>
      </div>
    </header>

    <section className="ta-scope" aria-label="Alert scope filters">
      <div className="ta-toolbar">
        <PrismTabs label="Time range" className="ta-range">
          {rangeTabs.map((item) => (
            <PrismTab
              key={item.value}
              selected={range === item.value}
              aria-label={item.label}
              title={item.label}
              tabIndex={range === item.value || (range === 'custom' && item.value === 'all') ? 0 : -1}
              onClick={() => onRangeChange(item.value)}
            >
              {item.short}
            </PrismTab>
          ))}
        </PrismTabs>

        <Popover>
          <PopoverTrigger render={<Button variant="secondary" className="tr-filters-trigger" />}>
            <ListFilter aria-hidden="true" />Filters
            {panelFilterCount > 0 && <span className="tr-filters-count" aria-label={`${panelFilterCount} applied`}>{panelFilterCount}</span>}
          </PopoverTrigger>
          <PopoverPopup className="tr-filters-popup" align="end">
            <div className="tr-filters-head">
              <PopoverTitle>Filters</PopoverTitle>
              <PopoverDescription>Each change applies at once to the totals, charts and alerts.</PopoverDescription>
            </div>
            <FilterSelect id="threat-filter-category" label="Predicted category" value={category} items={categorySelectItems} onChange={onCategoryChange} />
            <FilterSelect id="threat-filter-endpoint" label="Targeted endpoint" value={endpoint} items={endpointSelectItems} onChange={onEndpointChange} />
            <FilterSelect id="threat-filter-source" label="Model source" value={provider} items={providerSelectItems} onChange={(value) => onProviderChange(value as AlertProviderFilter)} />
            <div className="tr-custom-range">
              <span className="tr-filter-label">Custom time range</span>
              <label>
                <span className="tr-filter-label">From ({timeZone})</span>
                <input
                  type="datetime-local"
                  step="1"
                  value={customFrom}
                  aria-invalid={Boolean(rangeError)}
                  aria-describedby={rangeError ? 'threat-range-error' : undefined}
                  onChange={(event) => onCustomFromChange(event.target.value)}
                />
              </label>
              <label>
                <span className="tr-filter-label">To ({timeZone})</span>
                <input
                  type="datetime-local"
                  step="1"
                  value={customTo}
                  aria-invalid={Boolean(rangeError)}
                  aria-describedby={rangeError ? 'threat-range-error' : undefined}
                  onChange={(event) => onCustomToChange(event.target.value)}
                />
              </label>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  if (range !== 'custom') onRangeChange('custom')
                  onApplyCustomRange()
                }}
              >
                Apply range
              </Button>
              {rangeError && <p id="threat-range-error" className="tr-inline-error" role="alert"><AlertCircle aria-hidden="true" />{rangeError}</p>}
            </div>
            {filtersActive && <div className="tr-filters-foot">
              <Button variant="ghost" size="sm" onClick={onClearFilters}><X aria-hidden="true" />Clear filters</Button>
            </div>}
          </PopoverPopup>
        </Popover>
      </div>

      {rangeError && <p className="tr-inline-error ta-inline-error" role="alert"><AlertCircle aria-hidden="true" />{rangeError}</p>}

      {(chips.length > 0 || filtersActive) && <div className="ta-chips-row">
        <ul className="tr-chips" aria-label="Active filters">
          {chips.map((chip) => <li key={chip.key} className="tr-chip">
            <span>{chip.label}</span>
            <button type="button" className="tr-chip-remove" aria-label={chip.removeLabel} onClick={chip.onRemove}>
              <X aria-hidden="true" />
            </button>
          </li>)}
        </ul>
        {filtersActive && <Button variant="ghost" size="sm" onClick={onClearFilters}>Clear filters</Button>}
      </div>}

      <p className="ta-meta" role="status">
        <span>{effectiveProvider ? `Source: ${providerLabels[effectiveProvider]}` : 'Resolving source'}</span>
        {snapshotCutoff !== null && <span className="tr-mono">Snapshot #{snapshotCutoff}</span>}
        <span>Times in {timeZone}</span>
        {lastRefreshedAt && <span>Updated {lastRefreshedAt}</span>}
      </p>
    </section>

    {loading && !summary && (
      <div className="tr-panel tr-state">
        <LoadingState label="Loading scoped alerts" detail="Reading saved threat summary and alert records…" skeletonRows={4} />
      </div>
    )}

    {missingRun && (
      <div className="tr-panel tr-state">
        <UnavailableState
          title="Run not found"
          detail="No saved run matches this run ID in local storage."
          action={<Button variant="outline" render={<Link href="/threats" />}>View all Threat Analysis<ArrowRight aria-hidden="true" /></Button>}
        />
      </div>
    )}

    {error && (
      <div className="tr-panel tr-state">
        <ErrorState
          title="Alert records could not be loaded"
          detail={summary ? `${error} Any displayed totals and alerts below are last known.` : error}
          action={<Button variant="outline" onClick={onRetry}>Retry</Button>}
        />
      </div>
    )}

    {!missingRun && summary && alerts && outcome === 'empty' && !error && (
      <div className="tr-panel tr-state">
        <EmptyState
          title="No predictions have been saved"
          detail="Analyze a request in Testing Lab to create local activity."
          action={<Button render={<Link href="/testing" />}>Open Testing Lab<ArrowRight aria-hidden="true" /></Button>}
        />
      </div>
    )}

    {showBoard && (
      <>
        <div className={cn('ta-board', loading && 'is-loading')} aria-busy={loading}>
          <ScopeReadouts
            summary={summary}
            isMockScope={isMockScope}
            onDrillDown={onDrillDown}
            onClearEndpoint={() => onEndpointChange('all')}
            endpointActive={endpoint !== 'all'}
          />
          <TimelineSection
            summary={summary}
            alerts={alerts}
            returnScope={returnScope}
            timeZone={timeZone}
            activeBinFrom={activeBinFrom}
            colorMap={colorMap}
            onDrillDown={onDrillDown}
            onClearTime={() => onRangeChange('all')}
          />
          <div className="ta-rankings">
            <RankingSection
              id="threat-categories"
              title="Attack categories"
              description="Predicted categories ranked by alerts. Choose one to filter."
              figure="2"
              caption={`Saved alerts by predicted category · count · n = ${summary.total_alerts.toLocaleString()}`}
              items={categoryItems}
              emptyText="No categories in this scope."
              tableSummaryLabel="View category data table"
              tableAriaLabel="Scrollable attack category distribution data"
              tableCaption="Predicted attack categories and alert counts"
              columnLabel="Category"
              filterLabel="Filter category"
              clearLabel="Clear category"
              onDrillDown={onDrillDown}
              onClear={() => onCategoryChange('all')}
            />
            <RankingSection
              id="threat-endpoints"
              title="Targeted endpoints"
              description="Known endpoints ranked by alerts, with unknown counted apart."
              figure="3"
              caption={`Saved alerts by endpoint · count · ${summary.unknown_endpoint_count.toLocaleString()} unknown`}
              items={endpointItems}
              mono
              emptyText="No endpoints in this scope."
              tableSummaryLabel="View endpoint data table"
              tableAriaLabel="Scrollable targeted endpoint distribution data"
              tableCaption="Targeted endpoints and alert counts"
              columnLabel="Endpoint"
              filterLabel="Filter endpoint"
              clearLabel="Clear endpoint"
              onDrillDown={onDrillDown}
              onClear={() => onEndpointChange('all')}
            />
          </div>
        </div>

        <section className="tr-panel ta-alerts" aria-labelledby="security-alerts-title" aria-busy={loading}>
          <div className="tr-panel-head">
            <div className="tr-panel-title">
              <h2 id="security-alerts-title">Security alerts</h2>
              <p>Newest first. Each row opens the alert and the exact request it was saved with.</p>
            </div>
          </div>
          <p className="tr-meta" aria-live="polite">
            <span className="tr-meta-count"><NumberTicker value={alerts.matching_count} className="tr-num" /> {alerts.matching_count === 1 ? 'alert' : 'alerts'} in scope</span>
            <span className="tr-mono">Snapshot #{alerts.as_of_commit_seq}</span>
          </p>

          {outcome === 'no-alerts' && !error ? (
            <div className="tr-state ta-ledger-state">
              <EmptyState
                title="No alerts have been saved in this scope"
                detail="There are saved predictions, but none were classified as malicious in this scope."
                action={<Button variant="outline" render={<Link href="/testing" />}>Open Testing Lab<ArrowRight aria-hidden="true" /></Button>}
              />
            </div>
          ) : outcome === 'filtered-empty' && !error ? (
            <div className="tr-state ta-ledger-state">
              <EmptyState
                title="No alerts match these filters"
                detail="Clear one or more filters to return to the full recorded scope."
                action={<Button variant="outline" onClick={onClearFilters}>Clear filters</Button>}
              />
            </div>
          ) : alerts.rows.length === 0 ? (
            <div className="tr-state ta-ledger-state">
              <EmptyState
                title="No alerts on this page"
                detail="Return to an earlier page or refresh to inspect the latest snapshot."
                action={<Button variant="outline" onClick={() => onPageChange(1)}>Go to page 1</Button>}
              />
            </div>
          ) : (
            <div className={loading ? 'tr-table-frame is-loading' : 'tr-table-frame'}>
              <AlertLedger rows={alerts.rows} returnScope={returnScope} colorMap={colorMap} />
            </div>
          )}

          <Pagination className="tr-pagination">
            <span className="tr-page-label">
              {alerts.total_pages > 0
                ? `Page ${alerts.page} of ${alerts.total_pages} · ${alerts.matching_count.toLocaleString()} ${alerts.matching_count === 1 ? 'result' : 'results'}`
                : `${alerts.matching_count.toLocaleString()} results`}
            </span>
            <PaginationContent>
              <PaginationItem>
                <PaginationPrevious
                  disabled={alerts.page <= 1}
                  aria-disabled={loading || alerts.page <= 1 || undefined}
                  onClick={() => { if (!loading && alerts.page > 1) onPageChange(alerts.page - 1) }}
                />
              </PaginationItem>
              <PaginationItem>
                <PaginationNext
                  disabled={alerts.page >= alerts.total_pages}
                  aria-disabled={loading || alerts.page >= alerts.total_pages || undefined}
                  onClick={() => { if (!loading && alerts.page < alerts.total_pages) onPageChange(alerts.page + 1) }}
                />
              </PaginationItem>
            </PaginationContent>
          </Pagination>
        </section>
      </>
    )}
  </div>
}

export function ThreatAnalysis({ initialScope }: { initialScope?: InitialThreatScope }) {
  const initialRange: ThreatRangePreset = initialScope?.range
    ?? (initialScope?.fromTs || initialScope?.toTs ? 'custom' : 'all')

  const [range, setRange] = useState<ThreatRangePreset>(initialRange)
  const [customFrom, setCustomFrom] = useState(() => toLocalDatetimeInput(initialScope?.fromTs))
  const [customTo, setCustomTo] = useState(() => toLocalDatetimeInput(initialScope?.toTs))
  const [exactBounds, setExactBounds] = useState<{ fromTs: string | null; toTs: string | null }>({
    fromTs: initialScope?.fromTs ?? null,
    toTs: initialScope?.toTs ?? null,
  })
  const [rangeError, setRangeError] = useState<string | null>(null)
  const [provider, setProvider] = useState<AlertProviderFilter>(initialScope?.provider ?? 'auto')
  const [category, setCategory] = useState<string>(initialScope?.category ?? 'all')
  const [endpoint, setEndpoint] = useState<string>(initialScope?.endpoint ?? 'all')
  const [includeUnknownEndpoint, setIncludeUnknownEndpoint] = useState<'true' | 'false' | null>(
    initialScope?.includeUnknownEndpoint ?? null,
  )
  const [runId, setRunId] = useState<string | null>(initialScope?.runId ?? null)
  const [activeBinFrom, setActiveBinFrom] = useState<string | null>(null)

  const [summary, setSummary] = useState<ThreatSummary | null>(null)
  const [alerts, setAlerts] = useState<SavedAlertsPage | null>(null)
  const [appliedState, setAppliedState] = useState<{
    scope: ThreatScopeState
    range: ThreatRangePreset
    page: number
  } | null>(null)
  const [knownCategories, setKnownCategories] = useState<Map<string, string>>(() => new Map())
  const [knownEndpoints, setKnownEndpoints] = useState<Map<string, string>>(() => new Map())
  const [loading, setLoading] = useState(true)
  const [missingRun, setMissingRun] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastRefreshedAt, setLastRefreshedAt] = useState('')

  const timeZone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local time', [])
  const controllerRef = useRef<AbortController | null>(null)
  const lastOperationRef = useRef<(() => void) | null>(null)

  const mergeMetadataLabels = useCallback((nextSummary: ThreatSummary, nextAlerts: SavedAlertsPage, activeEndpoint: string) => {
    setKnownCategories((prev) => {
      const next = new Map(prev)
      for (const item of nextSummary.categories) {
        next.set(item.category, item.category_label ?? item.category)
      }
      for (const row of nextAlerts.rows) {
        if (!next.has(row.category) || row.category_label) {
          next.set(row.category, row.category_label ?? row.category)
        }
      }
      return next
    })
    setKnownEndpoints((prev) => {
      const next = new Map(prev)
      for (const item of nextSummary.known_endpoints) {
        next.set(item.endpoint_filter, item.endpoint)
      }
      if (activeEndpoint !== 'all' && activeEndpoint !== 'unknown' && !next.has(activeEndpoint)) {
        const matchedRow = nextAlerts.rows.find((row) => row.alert_id === activeEndpoint)
          ?? nextAlerts.rows.find((row) => row.endpoint !== null)
        if (matchedRow?.endpoint) next.set(activeEndpoint, matchedRow.endpoint)
      }
      return next
    })
  }, [])

  const syncBrowserUrl = useCallback((
    scope: ThreatScopeState,
    rangePreset: ThreatRangePreset,
    page: number,
  ) => {
    if (typeof window === 'undefined') return
    const query = buildThreatReturnScope({
      range: rangePreset,
      fromTs: scope.fromTs,
      toTs: scope.toTs,
      provider: scope.provider,
      runId: scope.runId,
      asOfCommitSeq: scope.asOfCommitSeq,
      category: scope.category,
      endpoint: scope.endpoint,
      includeUnknownEndpoint: scope.includeUnknownEndpoint,
      page,
    })
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${query}`)
  }, [])

  const loadSnapshot = useCallback(async (
    scope: ThreatScopeState,
    rangePreset: ThreatRangePreset,
    targetPage: number,
  ) => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    lastOperationRef.current = () => { void loadSnapshot(scope, rangePreset, targetPage) }

    setLoading(true)
    setError(null)
    setMissingRun(false)
    try {
      const nextSummary = await readThreatSummary({
        fromTs: scope.fromTs,
        toTs: scope.toTs,
        provider: scope.provider,
        runId: scope.runId,
        asOfCommitSeq: scope.asOfCommitSeq,
        category: scope.category,
        endpoint: scope.endpoint,
        includeUnknownEndpoint: scope.includeUnknownEndpoint,
      }, controller.signal)
      if (controller.signal.aborted) return

      const alertQuery = filterToScopeState(nextSummary.alert_filter)
      const nextAlerts = await readSavedAlerts({
        ...alertQuery,
        page: targetPage,
        pageSize: defaultAlertPageSize,
      }, controller.signal)
      if (controller.signal.aborted) return

      const resolvedScope: ThreatScopeState = {
        ...alertQuery,
        asOfCommitSeq: nextAlerts.as_of_commit_seq,
        provider: nextAlerts.scope.provider,
      }
      setSummary(nextSummary)
      setAlerts(nextAlerts)
      setAppliedState({ scope: resolvedScope, range: rangePreset, page: nextAlerts.page })
      mergeMetadataLabels(nextSummary, nextAlerts, resolvedScope.endpoint)
      setLastRefreshedAt(new Date().toLocaleTimeString())
      syncBrowserUrl(resolvedScope, rangePreset, nextAlerts.page)
    } catch (failure) {
      if (controller.signal.aborted) return
      if (failure instanceof ThreatApiError && failure.status === 404) {
        setMissingRun(true)
        setSummary(null)
        setAlerts(null)
      } else {
        setError(failure instanceof Error ? failure.message : 'Alert records could not be loaded. Try again.')
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [mergeMetadataLabels, syncBrowserUrl])

  const loadFresh = useCallback((overrides?: Partial<{
    range: ThreatRangePreset
    customFrom: string
    customTo: string
    exactFrom: string | null
    exactTo: string | null
    provider: AlertProviderFilter
    category: string
    endpoint: string
    includeUnknownEndpoint: 'true' | 'false' | null
    runId: string | null
    asOfCommitSeq: number | null
    page: number
    binFrom: string | null
  }>) => {
    const nextRange = overrides?.range ?? range
    const nextCustomFrom = overrides?.customFrom ?? customFrom
    const nextCustomTo = overrides?.customTo ?? customTo
    const nextExactFrom = overrides && 'exactFrom' in overrides ? (overrides.exactFrom ?? null) : exactBounds.fromTs
    const nextExactTo = overrides && 'exactTo' in overrides ? (overrides.exactTo ?? null) : exactBounds.toTs
    const bounds = resolveRangeBounds(nextRange, nextCustomFrom, nextCustomTo, nextExactFrom, nextExactTo)
    if (bounds.error) {
      setRangeError(bounds.error)
      setLoading(false)
      return
    }
    setRangeError(null)
    if (overrides && 'binFrom' in overrides) {
      setActiveBinFrom(overrides.binFrom ?? null)
    } else if (overrides && ('range' in overrides || 'exactFrom' in overrides || 'exactTo' in overrides)) {
      setActiveBinFrom(null)
    }

    const nextEndpoint = overrides?.endpoint ?? endpoint
    const nextIncludeUnknown = nextEndpoint === 'unknown'
      ? null
      : (overrides && 'includeUnknownEndpoint' in overrides
        ? (overrides.includeUnknownEndpoint ?? null)
        : includeUnknownEndpoint)

    const scope: ThreatScopeState = {
      fromTs: bounds.fromTs,
      toTs: bounds.toTs,
      provider: overrides?.provider ?? provider,
      runId: overrides && 'runId' in overrides ? (overrides.runId ?? null) : runId,
      asOfCommitSeq: overrides && 'asOfCommitSeq' in overrides ? (overrides.asOfCommitSeq ?? null) : null,
      category: overrides?.category ?? category,
      endpoint: nextEndpoint,
      includeUnknownEndpoint: nextIncludeUnknown,
    }
    const targetPage = overrides?.page ?? 1
    void loadSnapshot(scope, nextRange, targetPage)
  }, [
    category, customFrom, customTo, endpoint, exactBounds.fromTs, exactBounds.toTs,
    includeUnknownEndpoint, loadSnapshot, provider, range, runId,
  ])

  useEffect(() => {
    loadFresh({
      page: initialScope?.page ?? 1,
      asOfCommitSeq: initialScope?.asOfCommitSeq ?? null,
      exactFrom: initialScope?.fromTs ?? null,
      exactTo: initialScope?.toTs ?? null,
    })
    return () => controllerRef.current?.abort()
    // Initial load runs once on mount; filter updates dispatch explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function handleRangeChange(nextRange: ThreatRangePreset) {
    setRange(nextRange)
    setActiveBinFrom(null)
    if (nextRange !== 'custom') {
      setCustomFrom('')
      setCustomTo('')
      setExactBounds({ fromTs: null, toTs: null })
      loadFresh({ range: nextRange, customFrom: '', customTo: '', exactFrom: null, exactTo: null, binFrom: null })
    } else {
      setExactBounds({ fromTs: null, toTs: null })
      setRangeError(null)
    }
  }

  function handleApplyCustomRange() {
    setExactBounds({ fromTs: null, toTs: null })
    setActiveBinFrom(null)
    loadFresh({ range: 'custom', exactFrom: null, exactTo: null, binFrom: null })
  }

  function handleCategoryChange(nextCategory: string) {
    setCategory(nextCategory)
    loadFresh({ category: nextCategory })
  }

  function handleEndpointChange(nextEndpoint: string) {
    const nextInclude = nextEndpoint === 'all' || nextEndpoint === 'unknown' ? null : 'false'
    setEndpoint(nextEndpoint)
    setIncludeUnknownEndpoint(nextInclude)
    loadFresh({ endpoint: nextEndpoint, includeUnknownEndpoint: nextInclude })
  }

  function handleProviderChange(nextProvider: AlertProviderFilter) {
    setProvider(nextProvider)
    loadFresh({ provider: nextProvider })
  }

  function handleClearFilters() {
    setRange('all')
    setCustomFrom('')
    setCustomTo('')
    setExactBounds({ fromTs: null, toTs: null })
    setRangeError(null)
    setCategory('all')
    setEndpoint('all')
    setIncludeUnknownEndpoint(null)
    setProvider('auto')
    setRunId(null)
    setActiveBinFrom(null)
    loadFresh({
      range: 'all',
      customFrom: '',
      customTo: '',
      exactFrom: null,
      exactTo: null,
      category: 'all',
      endpoint: 'all',
      includeUnknownEndpoint: null,
      provider: 'auto',
      runId: null,
      binFrom: null,
    })
  }

  function handleClearRun() {
    setRunId(null)
    loadFresh({ runId: null })
  }

  function handleDrillDown(filter: AlertQueryFilter) {
    const nextScope = filterToScopeState(filter)
    const hasBounds = Boolean(nextScope.fromTs || nextScope.toTs)
    const nextRange: ThreatRangePreset = hasBounds ? 'custom' : range
    const isTimeDrillDown = Boolean(nextScope.fromTs) && (
      nextScope.fromTs !== appliedState?.scope.fromTs || nextScope.toTs !== appliedState?.scope.toTs
    )
    if (hasBounds) {
      setRange('custom')
      setCustomFrom(toLocalDatetimeInput(nextScope.fromTs))
      setCustomTo(toLocalDatetimeInput(nextScope.toTs))
      setExactBounds({ fromTs: nextScope.fromTs, toTs: nextScope.toTs })
    }
    if (isTimeDrillDown) setActiveBinFrom(nextScope.fromTs)
    setProvider(nextScope.provider)
    setCategory(nextScope.category)
    setEndpoint(nextScope.endpoint)
    setIncludeUnknownEndpoint(nextScope.includeUnknownEndpoint)
    setRunId(nextScope.runId)
    setRangeError(null)
    void loadSnapshot(nextScope, nextRange, 1)
  }

  async function handlePageChange(targetPage: number) {
    if (!alerts || !appliedState) return
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    const pinnedScope: ThreatScopeState = {
      ...appliedState.scope,
      asOfCommitSeq: alerts.as_of_commit_seq,
      provider: alerts.scope.provider,
    }
    lastOperationRef.current = () => { void handlePageChange(targetPage) }
    setLoading(true)
    setError(null)
    try {
      const nextAlerts = await readSavedAlerts({
        ...pinnedScope,
        page: targetPage,
        pageSize: defaultAlertPageSize,
      }, controller.signal)
      if (controller.signal.aborted) return
      setAlerts(nextAlerts)
      setAppliedState({ scope: pinnedScope, range: appliedState.range, page: nextAlerts.page })
      syncBrowserUrl(pinnedScope, appliedState.range, nextAlerts.page)
    } catch (failure) {
      if (controller.signal.aborted) return
      setError(failure instanceof Error ? failure.message : 'Alert page could not be loaded. Try again.')
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  const categoryOptions = useMemo(() => {
    const map = new Map(knownCategories)
    if (category !== 'all' && !map.has(category)) map.set(category, category)
    return Array.from(map.entries())
      .map(([value, label]) => ({ category: value, label }))
      .sort((a, b) => a.label.localeCompare(b.label) || a.category.localeCompare(b.category))
  }, [category, knownCategories])

  const endpointOptions = useMemo(() => {
    const map = new Map(knownEndpoints)
    if (endpoint !== 'all' && endpoint !== 'unknown' && !map.has(endpoint)) {
      map.set(endpoint, `Selected endpoint (${endpoint})`)
    }
    return Array.from(map.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label) || a.value.localeCompare(b.value))
  }, [endpoint, knownEndpoints])

  const filtersActive = Boolean(
    range !== 'all' ||
    exactBounds.fromTs ||
    exactBounds.toTs ||
    category !== 'all' ||
    endpoint !== 'all' ||
    includeUnknownEndpoint !== null ||
    provider !== 'auto' ||
    runId !== null,
  )

  const returnScope = appliedState
    ? buildThreatReturnScope({
      range: appliedState.range,
      fromTs: appliedState.scope.fromTs,
      toTs: appliedState.scope.toTs,
      provider: appliedState.scope.provider,
      runId: appliedState.scope.runId,
      asOfCommitSeq: appliedState.scope.asOfCommitSeq,
      category: appliedState.scope.category,
      endpoint: appliedState.scope.endpoint,
      includeUnknownEndpoint: appliedState.scope.includeUnknownEndpoint,
      page: appliedState.page,
    })
    : ''

  return <ThreatAnalysisView
    summary={summary}
    alerts={alerts}
    loading={loading}
    error={error}
    missingRun={missingRun}
    range={range}
    customFrom={customFrom}
    customTo={customTo}
    rangeError={rangeError}
    provider={provider}
    category={category}
    endpoint={endpoint}
    runId={runId}
    activeBinFrom={activeBinFrom}
    categoryOptions={categoryOptions}
    endpointOptions={endpointOptions}
    filtersActive={filtersActive}
    returnScope={returnScope}
    timeZone={timeZone}
    lastRefreshedAt={lastRefreshedAt}
    onRangeChange={handleRangeChange}
    onCustomFromChange={(value) => {
      setCustomFrom(value)
      setExactBounds((prev) => ({ ...prev, fromTs: null }))
      setRangeError(null)
    }}
    onCustomToChange={(value) => {
      setCustomTo(value)
      setExactBounds((prev) => ({ ...prev, toTs: null }))
      setRangeError(null)
    }}
    onApplyCustomRange={handleApplyCustomRange}
    onCategoryChange={handleCategoryChange}
    onEndpointChange={handleEndpointChange}
    onProviderChange={handleProviderChange}
    onClearFilters={handleClearFilters}
    onClearRun={handleClearRun}
    onRefresh={() => loadFresh()}
    onRetry={() => {
      if (lastOperationRef.current) lastOperationRef.current()
      else loadFresh()
    }}
    onDrillDown={handleDrillDown}
    onPageChange={(nextPage) => { void handlePageChange(nextPage) }}
  />
}

export type ThreatAlertDetailViewProps = {
  alertId: string
  returnScope: string
  status: 'loading' | 'ready' | 'missing' | 'invalid' | 'error'
  detail: SavedAlertDetail | null
  errorMessage: string
  onRetry: () => void
}

function AlertBackLink({ href }: { href: string }) {
  return <Button variant="ghost" size="sm" className="tr-back" render={<Link href={href} />}>
    <ArrowLeft aria-hidden="true" />Back to Threat Analysis
  </Button>
}

function AlertStateShell({ backHref, title, alertId, children }: { backHref: string; title: string; alertId: string; children: ReactNode }) {
  return <div className="page-stack tr-page tr-detail ta-detail">
    <header className="tr-detail-head">
      <AlertBackLink href={backHref} />
      <h1 tabIndex={-1}>{title}</h1>
      <p className="tr-detail-meta"><span>Informational detection record</span><span className="tr-mono">{alertId}</span></p>
    </header>
    <div className="tr-panel tr-state">{children}</div>
  </div>
}

function AlertRevision({ value }: { value: string }) {
  return <Tooltip>
    <TooltipTrigger render={<span className="tr-mono tr-revision" />}>
      <span aria-hidden="true">{shortRevision(value)}</span>
      <span className="sr-only">Revision {value}</span>
    </TooltipTrigger>
    <TooltipPopup side="top" className="tr-model-tooltip"><span className="tr-mono">{value}</span></TooltipPopup>
  </Tooltip>
}

export function ThreatAlertDetailView({
  alertId,
  returnScope,
  status,
  detail,
  errorMessage,
  onRetry,
}: ThreatAlertDetailViewProps) {
  const backHref = `/threats${returnScope}`

  if (status === 'loading') {
    return <AlertStateShell backHref={backHref} title="Alert detail" alertId={alertId}>
      <LoadingState label="Loading alert detail" detail="Resolving the alert and its exact stored request…" skeletonRows={3} />
    </AlertStateShell>
  }

  if (status === 'missing' || status === 'invalid') {
    const isInvalid = status === 'invalid'
    const title = isInvalid ? 'Invalid alert ID' : 'Alert not found'
    return <AlertStateShell backHref={backHref} title={title} alertId={alertId}>
      <UnavailableState
        title={title}
        detail={isInvalid ? 'This alert ID is not valid. Return to Threat Analysis to choose a saved alert.' : 'No saved alert matches this ID in local storage.'}
        action={<Button variant="outline" render={<Link href={backHref} />}><ArrowLeft aria-hidden="true" />Go to Threat Analysis</Button>}
      />
    </AlertStateShell>
  }

  if (status === 'error' || !detail) {
    return <AlertStateShell backHref={backHref} title="Alert detail" alertId={alertId}>
      <ErrorState
        title="Alert detail could not be loaded"
        detail={errorMessage || 'The local detail read failed. The alert ID has been preserved.'}
        action={<Button variant="outline" onClick={onRetry}>Retry</Button>}
      />
    </AlertStateShell>
  }

  const { summary, request, request_availability: requestAvailability } = detail
  const isMock = summary.source === 'mock'
  const categoryDisplay = summary.category_label ?? summary.category
  const categoryColor = assignCategoryColors([{ category: summary.category }]).get(summary.category) ?? otherColor
  const fullTime = formatTrafficFullTimestamp(summary.analyzed_at)
  const requestHref = buildRequestFromAlertHref(summary.request_id, summary.alert_id, returnScope)
  const linkedAvailable = requestAvailability === 'available' && request !== null
  const modelName = request?.model_name || modelLabel(summary.model_id)

  return <div className="page-stack tr-page tr-detail ta-detail">
    <header className="tr-detail-head">
      <AlertBackLink href={backHref} />
      <div className="ta-detail-badges">
        <StatusIndicator status="information" label="Informational model detection" compact />
        {isMock && <MockTag />}
      </div>
      <h1 tabIndex={-1} className="ta-detail-title">
        <span className="ta-swatch is-large" style={{ background: categoryColor }} aria-hidden="true" />
        {categoryDisplay}
      </h1>
      <p className="tr-detail-meta">
        <span>Analyzed <time dateTime={summary.analyzed_at} title={fullTime} aria-label={fullTime}>{formatTrafficTimestamp(summary.analyzed_at)}</time></span>
        <span>Alert <span className="tr-mono">{summary.alert_id}</span></span>
      </p>
      <p className="ta-detail-note">
        This record describes a malicious model prediction. It does not mean the request was blocked, and the prediction is not ground truth.
      </p>
    </header>

    <section className="tr-summary is-strip" aria-label="Alert attributes">
      <dl className="tr-readouts ta-detail-readouts">
        <div className="tr-readout">
          <dt>Predicted category</dt>
          <dd className="tr-readout-text">{categoryDisplay}</dd>
          <dd className="tr-readout-meta">ID <span className="tr-mono">{summary.category}</span></dd>
        </div>
        <div className="tr-readout">
          <dt>Confidence estimate{isMock ? ' (mock)' : ''}</dt>
          <dd className="tr-readout-value">{(summary.confidence * 100).toFixed(1)}%</dd>
          <dd><Meter value={summary.confidence} label="Model confidence estimate" className="tr-meter-ink" /></dd>
        </div>
        <div className="tr-readout">
          <dt>Targeted endpoint</dt>
          <dd className="ta-detail-endpoint">
            {summary.endpoint
              ? <span className="tr-mono">{summary.endpoint}</span>
              : <span className="ta-unknown"><CircleHelp aria-hidden="true" />Endpoint unknown</span>}
          </dd>
        </div>
        <div className="tr-readout">
          <dt>Input mode</dt>
          <dd className="tr-readout-text">{modeLabels[summary.mode]}</dd>
        </div>
      </dl>
      <dl className="tr-provenance">
        <div className="tr-provenance-model">
          <dt className="sr-only">Model</dt>
          <dd>
            <ModelMark modelId={summary.model_id} name={modelName} version={summary.model_version} source={summary.source} />
            <strong>{modelName}</strong>
          </dd>
        </div>
        <div><dt>Revision</dt><dd><AlertRevision value={summary.model_version} /></dd></div>
        <div><dt>Provider</dt><dd>{isMock ? <MockTag /> : 'Trained'}</dd></div>
        <div><dt>Model ID</dt><dd className="tr-mono">{summary.model_id}</dd></div>
        {summary.run_id && <div>
          <dt>Run</dt>
          <dd>
            <Link className="tr-inline-link tr-mono" href={`/traffic?${new URLSearchParams({ view: 'history', run_id: summary.run_id })}`}>
              {summary.run_id}<span className="sr-only">, view run history</span>
            </Link>
          </dd>
        </div>}
      </dl>
    </section>

    <section className="tr-panel ta-linked" aria-labelledby="alert-linked-request-heading">
      <div className="tr-panel-head">
        <div className="tr-panel-title">
          <h2 id="alert-linked-request-heading">Linked request</h2>
          <p>The exact stored prediction this alert was saved with.</p>
        </div>
        {linkedAvailable && <Button render={<Link href={requestHref} aria-label={`View exact stored request ${summary.request_id}`} />}>
          View exact stored request<ArrowRight aria-hidden="true" />
        </Button>}
      </div>

      {linkedAvailable ? (
        <dl className="ta-linked-facts">
          <div className="ta-linked-request">
            <dt>Request</dt>
            <dd>
              <span className="tr-method">{request.method === 'UNKNOWN' ? 'Unknown' : request.method}</span>
              <span className={cn('tr-endpoint', !request.endpoint && 'ta-unknown')}>{request.endpoint || 'Unknown endpoint'}</span>
            </dd>
          </div>
          <div><dt>Stored request ID</dt><dd className="tr-mono">{summary.request_id}</dd></div>
          <div><dt>Predicted class</dt><dd>{request.class_label ?? request.class_id}</dd></div>
          <div><dt>Inference duration</dt><dd className="tr-num">{request.inference_time_ms.toFixed(3)}<span className="tr-unit"> ms</span></dd></div>
        </dl>
      ) : (
        <>
          <dl className="ta-linked-facts">
            <div><dt>Stored request ID</dt><dd className="tr-mono">{summary.request_id}</dd></div>
            <div><dt>Endpoint</dt><dd>{endpointLabel(summary.endpoint)}</dd></div>
          </dl>
          <div className="tr-evidence-unavailable ta-linked-unavailable">
            <UnavailableState
              title="Related request evidence unavailable"
              detail="The alert details above are still available, but the linked request summary could not be retrieved from local storage."
            />
          </div>
        </>
      )}
    </section>
  </div>
}

export function ThreatAlertDetail({ alertId, returnScope = '' }: { alertId: string; returnScope?: string }) {
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState<'loading' | 'ready' | 'missing' | 'invalid' | 'error'>('loading')
  const [detail, setDetail] = useState<SavedAlertDetail | null>(null)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    setStatus('loading')
    setErrorMessage('')
    void readAlertDetail(alertId, controller.signal).then(
      (result) => {
        if (controller.signal.aborted) return
        setDetail(result)
        setStatus('ready')
      },
      (failure) => {
        if (controller.signal.aborted) return
        setDetail(null)
        if (failure instanceof ThreatApiError && failure.status === 404) {
          setStatus('missing')
        } else if (failure instanceof ThreatApiError && failure.status === 422) {
          setStatus('invalid')
        } else {
          setStatus('error')
          setErrorMessage(failure instanceof Error ? failure.message : 'Alert detail could not be loaded.')
        }
      },
    )
    return () => controller.abort()
  }, [alertId, attempt])

  return <ThreatAlertDetailView
    alertId={alertId}
    returnScope={returnScope}
    status={status}
    detail={detail}
    errorMessage={errorMessage}
    onRetry={() => setAttempt((count) => count + 1)}
  />
}
