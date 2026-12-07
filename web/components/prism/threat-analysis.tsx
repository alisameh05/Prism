'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import {
  Activity, AlertCircle, ArrowLeft, ArrowRight, ChevronLeft, ChevronRight,
  Clock3, ExternalLink, ShieldAlert, X,
} from 'lucide-react'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { formatTrafficFullTimestamp, formatTrafficTimestamp, modeLabels } from '@/components/prism/traffic-shared'
import { modelFamilies } from '@/lib/prism/model-discovery'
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

const categoryPalette = [
  'var(--prism-color-chart-category-1)',
  'var(--prism-color-chart-category-2)',
  'var(--prism-color-chart-category-3)',
  'var(--prism-color-chart-category-4)',
  'var(--prism-color-chart-category-5)',
]

const canonicalCategoryColors: Record<string, string> = {
  sql_injection: categoryPalette[0],
  command_injection: categoryPalette[1],
  xss: categoryPalette[2],
  cross_site_scripting: categoryPalette[2],
  path_traversal: categoryPalette[3],
  ssrf: categoryPalette[4],
}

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
    assigned.set(id, free[index] ?? 'var(--prism-color-chart-other)')
  })
  return assigned
}

function formatTime(value: string, timeZone: string, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(undefined, { timeZone, ...options }).format(new Date(value))
}

function formatBinRange(bin: ThreatTimelineBin, timeZone: string) {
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

function modelLabel(modelId: SavedAlertSummary['model_id']) {
  return modelFamilies.find((family) => family.id === modelId)?.label ?? modelId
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

function ThreatSummaryCards({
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
  return <section className="threat-summary-grid" aria-label="Scoped alert totals">
    <article className="threat-summary-card">
      <span className="threat-summary-label">Total alerts{isMockScope ? ' (Mock)' : ''}</span>
      <strong>{summary.total_alerts.toLocaleString()}</strong>
      <span>{isMockScope ? 'Saved mock malicious predictions in scope' : 'Saved malicious predictions in scope'}</span>
    </article>
    <article className="threat-summary-card">
      <span className="threat-summary-label">Detected categories</span>
      <strong>{summary.distinct_categories.toLocaleString()}</strong>
      <span>Distinct predicted attack types</span>
    </article>
    <article className="threat-summary-card">
      <span className="threat-summary-label">Endpoint unknown</span>
      <strong>{summary.unknown_endpoint_count.toLocaleString()}</strong>
      <span>
        Alerts without a parsed endpoint
        {unknownFilter && (
          <>
            {' · '}
            <button
              type="button"
              className="threat-card-action"
              aria-pressed={unknownActive}
              onClick={() => (unknownActive ? onClearEndpoint() : onDrillDown(unknownFilter))}
            >
              {unknownActive ? 'Clear unknown filter' : 'Inspect unknown endpoints'}
            </button>
          </>
        )}
      </span>
    </article>
  </section>
}

function isTimelineBinSelected(
  bin: ThreatTimelineBin,
  binCount: number,
  activeBinFrom: string | null,
  scopeFromTs: string | null,
) {
  return activeBinFrom === bin.from_ts || (binCount === 1 && Boolean(scopeFromTs) && scopeFromTs === bin.from_ts)
}

function ThreatTimelinePanel({
  summary,
  alerts,
  returnScope,
  timeZone,
  activeBinFrom,
  onDrillDown,
  onClearTime,
}: {
  summary: ThreatSummary
  alerts: SavedAlertsPage
  returnScope: string
  timeZone: string
  activeBinFrom: string | null
  onDrillDown: (filter: AlertQueryFilter) => void
  onClearTime: () => void
}) {
  const { timeline } = summary
  const bins = timeline.bins
  const maxCount = Math.max(1, ...bins.map((bin) => bin.count))
  const labelStride = Math.max(1, Math.ceil(bins.length / 8))
  const intervalText = timeline.interval_minutes !== null
    ? `${timeline.interval_minutes}-minute ${timeline.zone} bins · Displayed in ${timeZone}`
    : `No matching time bins · ${timeZone}`
  const hasSelectedBin = bins.some((bin) =>
    isTimelineBinSelected(bin, bins.length, activeBinFrom, summary.scope.from_ts),
  )

  return <section className="threat-panel threat-timeline-panel" aria-labelledby="threat-timeline-title">
    <div className="threat-panel-heading">
      <div>
        <p className="eyebrow">TIMELINE · {timeline.zone}</p>
        <h2 id="threat-timeline-title">Threat timeline</h2>
        <p>{intervalText}</p>
      </div>
      <Clock3 aria-hidden="true" />
    </div>

    {bins.length > 0 ? (
      <>
        <div className="threat-timeline-scroll" tabIndex={0} aria-label="Scrollable threat timeline chart">
          <div
            className="threat-timeline"
            role="group"
            aria-label="Alert counts by time bin"
            style={{ gridTemplateColumns: `repeat(${Math.max(1, bins.length)}, minmax(44px, 1fr))` }}
          >
            {bins.map((bin, index) => {
              const selected = isTimelineBinSelected(bin, bins.length, activeBinFrom, summary.scope.from_ts)
              const rangeLabel = formatBinRange(bin, timeZone)
              const tickLabel = formatBinTick(bin, timeline.interval_minutes, timeZone)
              const showTick = index === 0 || index === bins.length - 1 || index % labelStride === 0 || bin.count > 0
              return (
                <button
                  key={bin.from_ts}
                  type="button"
                  className={`threat-timeline-bin${bin.count ? ' has-alerts' : ''}${selected ? ' is-selected' : ''}`}
                  aria-pressed={selected}
                  aria-label={`${bin.count} ${bin.count === 1 ? 'alert' : 'alerts'} during ${rangeLabel}. Filter to this bin.`}
                  title={`${bin.count} ${bin.count === 1 ? 'alert' : 'alerts'} · ${rangeLabel}`}
                  onClick={() => (selected ? onClearTime() : onDrillDown(bin.alert_filter))}
                >
                  <span className="threat-timeline-count">{bin.count || ''}</span>
                  <span className="threat-timeline-track">
                    <span
                      className="threat-timeline-bar"
                      style={{ height: `${Math.max(bin.count ? 16 : 0, (bin.count / maxCount) * 100)}%` }}
                    />
                  </span>
                  <span className="threat-timeline-label">{showTick ? tickLabel : ''}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div className="threat-timeline-footer">
          <span>{summary.total_alerts.toLocaleString()} matching {summary.total_alerts === 1 ? 'alert' : 'alerts'} across scope</span>
          {(activeBinFrom !== null || summary.scope.from_ts !== null || summary.scope.to_ts !== null) && (
            <button type="button" className="threat-inline-link" onClick={onClearTime}>
              Clear time filter
            </button>
          )}
        </div>

        {hasSelectedBin && (
          <div className="threat-bin-alerts" aria-live="polite">
            <strong>Alerts in selected time bin ({alerts.matching_count.toLocaleString()})</strong>
            {alerts.rows.length > 0 ? (
              <ul>
                {alerts.rows.map((alert) => (
                  <li key={alert.alert_id}>
                    <Link href={buildAlertDetailHref(alert.alert_id, returnScope)}>
                      {alert.category_label ?? alert.category} · {endpointLabel(alert.endpoint)}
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

        <details className="threat-chart-data">
          <summary>View timeline data table</summary>
          <div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable threat timeline data">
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
                        <button
                          type="button"
                          className="threat-table-action"
                          aria-pressed={selected}
                          onClick={() => (selected ? onClearTime() : onDrillDown(bin.alert_filter))}
                        >
                          {selected ? 'Clear bin' : 'Filter to bin'}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </details>
      </>
    ) : (
      <div className="threat-chart-empty">No alerts fall within a timeline bin for this scope.</div>
    )}
  </section>
}

type DistributionItem = {
  key: string
  label: string
  count: number
  selected: boolean
  color: string
  filter: AlertQueryFilter | null
  isUnknown?: boolean
}

function DistributionPanel({
  titleId,
  title,
  subtitle,
  items,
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
  titleId: string
  title: string
  subtitle: string
  items: DistributionItem[]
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
  const total = items.reduce((sum, item) => sum + item.count, 0)

  return <section className="threat-panel threat-distribution-panel" aria-labelledby={titleId}>
    <div className="threat-panel-heading">
      <div>
        <p className="eyebrow">DISTRIBUTION</p>
        <h2 id={titleId}>{title}</h2>
        <p>{subtitle}</p>
      </div>
      <span>{total.toLocaleString()} {total === 1 ? 'alert' : 'alerts'}</span>
    </div>

    {items.length > 0 ? (
      <>
        <div className="threat-distribution-list">
          {items.map((item, index) => (
            <div className="threat-distribution-row" key={item.key}>
              <button
                className="threat-distribution-action"
                type="button"
                aria-pressed={item.selected}
                onClick={() => {
                  if (item.selected) onClear()
                  else if (item.filter) onDrillDown(item.filter)
                }}
              >
                <span className="threat-distribution-rank">{String(index + 1).padStart(2, '0')}</span>
                <span
                  className={`threat-distribution-label${item.isUnknown ? ' threat-endpoint-unknown' : ''}`}
                  title={item.label}
                >
                  {item.label}
                </span>
                <span className="threat-distribution-count">{item.count.toLocaleString()}</span>
              </button>
              <div className="threat-distribution-track" aria-hidden="true">
                <span style={{ width: `${(item.count / max) * 100}%`, backgroundColor: item.color }} />
              </div>
            </div>
          ))}
        </div>

        <details className="threat-chart-data">
          <summary>{tableSummaryLabel}</summary>
          <div className="prism-table-wrap" tabIndex={0} aria-label={tableAriaLabel}>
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
                      <span className={item.isUnknown ? 'threat-endpoint-unknown' : undefined}>{item.label}</span>
                    </th>
                    <td className="numeric">{item.count.toLocaleString()}</td>
                    <td>
                      <button
                        type="button"
                        className="threat-table-action"
                        aria-pressed={item.selected}
                        onClick={() => {
                          if (item.selected) onClear()
                          else if (item.filter) onDrillDown(item.filter)
                        }}
                      >
                        {item.selected ? clearLabel : filterLabel}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </>
    ) : (
      <p className="threat-chart-empty">{emptyText}</p>
    )}
  </section>
}

function AlertTable({
  rows,
  returnScope,
  timeZone,
  colorMap,
}: {
  rows: SavedAlertSummary[]
  returnScope: string
  timeZone: string
  colorMap: Map<string, string>
}) {
  return <div className="threat-table-wrap" tabIndex={0} aria-label="Scrollable security alerts table">
    <table className="threat-table">
      <caption className="sr-only">Saved security alert records and their linked request IDs</caption>
      <thead>
        <tr>
          <th scope="col">Alert</th>
          <th scope="col">Predicted category</th>
          <th scope="col">Endpoint</th>
          <th scope="col">Analyzed</th>
          <th scope="col" className="threat-number">Confidence</th>
          <th scope="col">Source · model</th>
          <th scope="col"><span className="sr-only">Open detail</span></th>
        </tr>
      </thead>
      <tbody>
        {rows.map((alert) => {
          const categoryText = alert.category_label ?? alert.category
          const fullTime = formatTrafficFullTimestamp(alert.analyzed_at)
          const shortTime = formatTime(alert.analyzed_at, timeZone, { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
          const endpointText = endpointLabel(alert.endpoint)
          const detailHref = buildAlertDetailHref(alert.alert_id, returnScope)
          const isMock = alert.source === 'mock'
          return (
            <tr key={alert.alert_id}>
              <td>
                <span className="threat-alert-id">{alert.alert_id}</span>
                <small>Request {alert.request_id}</small>
              </td>
              <td>
                <span className="threat-category-value">
                  <span aria-hidden="true" style={{ backgroundColor: colorMap.get(alert.category) ?? 'var(--prism-color-chart-other)' }} />
                  {categoryText}
                </span>
              </td>
              <td>
                <span className={!alert.endpoint ? 'threat-endpoint-unknown' : ''}>{endpointText}</span>
              </td>
              <td>
                <time dateTime={alert.analyzed_at} title={fullTime} aria-label={fullTime}>{shortTime}</time>
              </td>
              <td className="threat-number">
                {(alert.confidence * 100).toFixed(1)}%
                {isMock && <span className="threat-mock-value">mock</span>}
              </td>
              <td>
                <span>{modeLabels[alert.mode]}</span>
                <small>
                  {modelLabel(alert.model_id)} · {alert.model_version}
                  {isMock && <> · <span className="threat-mock-value">mock</span></>}
                </small>
              </td>
              <td>
                <Link
                  className="threat-view-link"
                  href={detailHref}
                  aria-label={`View alert ${alert.alert_id}, ${categoryText}, ${endpointText}, request ${alert.request_id}`}
                >
                  View alert<ArrowRight aria-hidden="true" />
                </Link>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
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

  const categoryItems: DistributionItem[] = useMemo(
    () => (summary?.categories ?? []).map((entry) => ({
      key: entry.category,
      label: entry.category_label ?? entry.category,
      count: entry.count,
      selected: category === entry.category,
      color: colorMap.get(entry.category) ?? 'var(--prism-color-chart-other)',
      filter: entry.alert_filter,
    })),
    [category, colorMap, summary?.categories],
  )

  const endpointItems: DistributionItem[] = useMemo(() => {
    if (!summary) return []
    const items: DistributionItem[] = summary.known_endpoints.map((entry) => ({
      key: entry.endpoint_filter,
      label: entry.endpoint,
      count: entry.count,
      selected: endpoint === entry.endpoint_filter || (activeEndpointLabel !== null && entry.endpoint === activeEndpointLabel),
      color: 'var(--prism-color-chart-other)',
      filter: entry.alert_filter,
      isUnknown: false,
    }))
    if (summary.unknown_endpoint_count > 0 && summary.unknown_endpoint_filter) {
      items.push({
        key: 'unknown',
        label: 'Endpoint unknown',
        count: summary.unknown_endpoint_count,
        selected: endpoint === 'unknown',
        color: 'var(--prism-color-status-warning)',
        filter: summary.unknown_endpoint_filter,
        isUnknown: true,
      })
    }
    return items
  }, [activeEndpointLabel, endpoint, summary])

  return <div className="page-stack traffic-page threat-page">
    <header className="page-heading traffic-heading">
      <div>
        <p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p>
        <h1 tabIndex={-1}>Threat Analysis</h1>
        <p className="traffic-lede">
          Trace saved malicious predictions across time bins, attack categories, and targeted endpoints to their exact requests.
        </p>
      </div>
      <div className="lab-control-row">
        {isMockScope && <StatusIndicator status="warning" label="Development mock scope" compact />}
        {runId && (
          <Link className="lab-button" href={`/traffic?${new URLSearchParams({ view: 'history', run_id: runId })}`}>
            View run history
          </Link>
        )}
        <button
          type="button"
          className="traffic-refresh-button"
          aria-disabled={loading}
          onClick={() => { if (!loading) onRefresh() }}
        >
          <Activity aria-hidden="true" />Refresh alerts
        </button>
      </div>
    </header>

    <section className="threat-filter-panel" aria-label="Alert scope filters">
      <div className="threat-filter-title">
        <div>
          <p className="eyebrow">ALERT SCOPE</p>
          <h2>Filter detections</h2>
        </div>
        {filtersActive && (
          <button className="threat-clear-button" type="button" onClick={onClearFilters}>
            <X aria-hidden="true" />Clear filters
          </button>
        )}
      </div>

      <div className="threat-filter-controls threat-filter-controls-4">
        <label>
          <span>Time range</span>
          <select value={range} onChange={(event) => onRangeChange(event.target.value as ThreatRangePreset)}>
            <option value="all">All recorded time</option>
            <option value="24h">Last 24 hours</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="custom">Custom range</option>
          </select>
        </label>

        <label>
          <span>Predicted category</span>
          <select value={category} onChange={(event) => onCategoryChange(event.target.value)}>
            <option value="all">All categories</option>
            {categoryOptions.map((item) => (
              <option key={item.category} value={item.category}>{item.label}</option>
            ))}
          </select>
        </label>

        <label>
          <span>Targeted endpoint</span>
          <select value={endpoint} onChange={(event) => onEndpointChange(event.target.value)}>
            <option value="all">All endpoints</option>
            <option value="unknown">Endpoint unknown</option>
            {endpointOptions.map((item) => (
              <option key={item.value} value={item.value}>{item.label}</option>
            ))}
          </select>
        </label>

        <label>
          <span>Model source</span>
          <select value={provider} onChange={(event) => onProviderChange(event.target.value as AlertProviderFilter)}>
            <option value="auto">Default source</option>
            <option value="trained">Trained</option>
            <option value="mock">Development mock</option>
            <option value="all">All sources</option>
          </select>
        </label>
      </div>

      {range === 'custom' && (
        <div className="traffic-custom-range threat-custom-range">
          <label>
            <span>From ({timeZone})</span>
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
            <span>To ({timeZone})</span>
            <input
              type="datetime-local"
              step="1"
              value={customTo}
              aria-invalid={Boolean(rangeError)}
              aria-describedby={rangeError ? 'threat-range-error' : undefined}
              onChange={(event) => onCustomToChange(event.target.value)}
            />
          </label>
          <button type="button" className="traffic-refresh-button" onClick={onApplyCustomRange}>
            Apply range
          </button>
        </div>
      )}
      {rangeError && (
        <p id="threat-range-error" className="traffic-inline-error" role="alert">
          <AlertCircle aria-hidden="true" />{rangeError}
        </p>
      )}

      {runId && (
        <div className="traffic-active-filters threat-run-chip-bar">
          <div className="traffic-filter-chips" aria-label="Active run scope">
            <span className="traffic-filter-chip">Run: {runId}</span>
          </div>
          <button type="button" className="threat-clear-button" onClick={onClearRun}>
            <X aria-hidden="true" />Show all runs
          </button>
        </div>
      )}

      <p className="threat-scope-caption" role="status">
        {effectiveProvider ? `Source: ${providerLabels[effectiveProvider]}` : 'Resolving source'}
        {snapshotCutoff !== null ? ` · Snapshot #${snapshotCutoff}` : ''}
        {` · Displayed in ${timeZone}`}
        {lastRefreshedAt ? ` · Updated ${lastRefreshedAt}` : ''}
      </p>
    </section>

    {loading && !summary && (
      <div className="threat-state-panel">
        <LoadingState label="Loading scoped alerts" detail="Reading saved threat summary and alert records…" />
      </div>
    )}

    {missingRun && (
      <div className="threat-state-panel">
        <UnavailableState
          title="Run not found"
          detail="No saved run matches this run ID in local storage."
          action={<Link className="threat-view-link" href="/threats">View all Threat Analysis<ArrowRight aria-hidden="true" /></Link>}
        />
      </div>
    )}

    {error && (
      <div className="threat-state-panel">
        <ErrorState
          title="Alert records could not be loaded"
          detail={summary ? `${error} Any displayed totals and alerts below are last known.` : error}
          action={<button type="button" className="threat-inline-link" onClick={onRetry}>Retry</button>}
        />
      </div>
    )}

    {!missingRun && summary && alerts && (
      <>
        <ThreatSummaryCards
          summary={summary}
          isMockScope={isMockScope}
          onDrillDown={onDrillDown}
          onClearEndpoint={() => onEndpointChange('all')}
          endpointActive={endpoint !== 'all'}
        />

        {outcome === 'empty' && !error && (
          <EmptyState
            title="No predictions have been saved"
            detail="Analyze a request in Testing Lab to create local activity."
            action={<Link className="threat-view-link" href="/testing">Open Testing Lab<ArrowRight aria-hidden="true" /></Link>}
          />
        )}

        {outcome !== 'empty' && (
          <>
            <div className="threat-analysis-grid">
              <ThreatTimelinePanel
                summary={summary}
                alerts={alerts}
                returnScope={returnScope}
                timeZone={timeZone}
                activeBinFrom={activeBinFrom}
                onDrillDown={onDrillDown}
                onClearTime={() => onRangeChange('all')}
              />
              <DistributionPanel
                titleId="threat-categories-title"
                title="Attack category distribution"
                subtitle="Ranked predicted categories · horizontal count bars"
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
              <DistributionPanel
                titleId="threat-endpoints-title"
                title="Targeted endpoints"
                subtitle="Known endpoints ranked by alert count · plain text"
                items={endpointItems}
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

            <section className="threat-alerts-panel" aria-labelledby="security-alerts-title" aria-busy={loading}>
              <header className="threat-alerts-header">
                <div>
                  <p className="eyebrow">SAVED DETECTIONS</p>
                  <h2 id="security-alerts-title">Security alerts</h2>
                  <p>
                    Newest first · {alerts.matching_count.toLocaleString()} {alerts.matching_count === 1 ? 'alert' : 'alerts'} in scope
                    {` · Snapshot #${alerts.as_of_commit_seq}`}
                  </p>
                </div>
                <span className="threat-alert-total">
                  <ShieldAlert aria-hidden="true" />
                  {alerts.matching_count.toLocaleString()} total
                </span>
              </header>

              {outcome === 'no-alerts' && !error ? (
                <EmptyState
                  title="No alerts have been saved in this scope"
                  detail="There are saved predictions, but none were classified as malicious in this scope."
                  action={<Link className="threat-view-link" href="/testing">Open Testing Lab<ArrowRight aria-hidden="true" /></Link>}
                />
              ) : outcome === 'filtered-empty' && !error ? (
                <EmptyState
                  title="No alerts match these filters"
                  detail="Clear one or more filters to return to the full recorded scope."
                  action={<button type="button" className="threat-inline-link" onClick={onClearFilters}>Clear filters</button>}
                />
              ) : alerts.rows.length === 0 ? (
                <EmptyState
                  title="No alerts on this page"
                  detail="Return to an earlier page or refresh to inspect the latest snapshot."
                  action={<button type="button" className="threat-inline-link" onClick={() => onPageChange(1)}>Go to page 1</button>}
                />
              ) : (
                <AlertTable rows={alerts.rows} returnScope={returnScope} timeZone={timeZone} colorMap={colorMap} />
              )}

              <div className="threat-pagination">
                <span>
                  {alerts.total_pages > 0
                    ? `Page ${alerts.page} of ${alerts.total_pages} · ${alerts.matching_count.toLocaleString()} ${alerts.matching_count === 1 ? 'result' : 'results'}`
                    : `${alerts.matching_count.toLocaleString()} results`}
                </span>
                <div>
                  <button
                    type="button"
                    className="threat-page-button"
                    aria-label="Previous page"
                    disabled={alerts.page <= 1}
                    aria-disabled={loading || alerts.page <= 1}
                    onClick={() => { if (!loading && alerts.page > 1) onPageChange(alerts.page - 1) }}
                  >
                    <ChevronLeft aria-hidden="true" />Previous
                  </button>
                  <button
                    type="button"
                    className="threat-page-button"
                    aria-label="Next page"
                    disabled={alerts.page >= alerts.total_pages}
                    aria-disabled={loading || alerts.page >= alerts.total_pages}
                    onClick={() => { if (!loading && alerts.page < alerts.total_pages) onPageChange(alerts.page + 1) }}
                  >
                    Next<ChevronRight aria-hidden="true" />
                  </button>
                </div>
              </div>
            </section>
          </>
        )}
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

export function ThreatAlertDetailView({
  alertId,
  returnScope,
  status,
  detail,
  errorMessage,
  onRetry,
}: ThreatAlertDetailViewProps) {
  const timeZone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local time', [])
  const backHref = `/threats${returnScope}`

  if (status === 'loading') {
    return <div className="page-stack traffic-page threat-page threat-detail-page">
      <header className="threat-detail-header">
        <Link className="traffic-back-link" href={backHref}><ArrowLeft aria-hidden="true" />Back to Threat Analysis</Link>
        <p className="eyebrow">ALERT DETAIL · LOADING</p>
        <h1 tabIndex={-1}>Alert detail</h1>
        <p>Informational detection record · {alertId}</p>
      </header>
      <div className="threat-state-panel">
        <LoadingState label="Loading alert detail" detail="Resolving the alert and its exact stored request…" />
      </div>
    </div>
  }

  if (status === 'missing' || status === 'invalid') {
    const isInvalid = status === 'invalid'
    return <div className="page-stack traffic-page threat-page threat-detail-page">
      <header className="threat-detail-header">
        <Link className="traffic-back-link" href={backHref}><ArrowLeft aria-hidden="true" />Back to Threat Analysis</Link>
        <p className="eyebrow">ALERT DETAIL · LOOKUP</p>
        <h1 tabIndex={-1}>{isInvalid ? 'Invalid alert ID' : 'Alert not found'}</h1>
        <p>Informational detection record · {alertId}</p>
      </header>
      <div className="threat-state-panel">
        <UnavailableState
          title={isInvalid ? 'Invalid alert ID' : 'Alert not found'}
          detail={isInvalid ? 'This alert ID is not valid. Return to Threat Analysis to choose a saved alert.' : 'No saved alert matches this ID in local storage.'}
          action={<Link className="threat-view-link" href={backHref}><ArrowLeft aria-hidden="true" />Go to Threat Analysis</Link>}
        />
      </div>
    </div>
  }

  if (status === 'error' || !detail) {
    return <div className="page-stack traffic-page threat-page threat-detail-page">
      <header className="threat-detail-header">
        <Link className="traffic-back-link" href={backHref}><ArrowLeft aria-hidden="true" />Back to Threat Analysis</Link>
        <p className="eyebrow">ALERT DETAIL</p>
        <h1 tabIndex={-1}>Alert detail</h1>
        <p>Informational detection record · {alertId}</p>
      </header>
      <div className="threat-state-panel">
        <ErrorState
          title="Alert detail could not be loaded"
          detail={errorMessage || 'The local detail read failed. The alert ID has been preserved.'}
          action={<button type="button" className="threat-inline-link" onClick={onRetry}>Retry</button>}
        />
      </div>
    </div>
  }

  const { summary, request, request_availability: requestAvailability } = detail
  const isMock = summary.source === 'mock'
  const categoryDisplay = summary.category_label ?? summary.category
  const fullTime = formatTrafficFullTimestamp(summary.analyzed_at)
  const shortTime = formatTime(summary.analyzed_at, timeZone, { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit' })
  const requestHref = buildRequestFromAlertHref(summary.request_id, summary.alert_id, returnScope)
  const linkedAvailable = requestAvailability === 'available' && request !== null

  return <div className="page-stack traffic-page threat-page threat-detail-page">
    <header className="threat-detail-header">
      <Link className="traffic-back-link" href={backHref}><ArrowLeft aria-hidden="true" />Back to Threat Analysis</Link>
      <StatusIndicator status={isMock ? 'warning' : 'success'} label={isMock ? 'Mock' : 'Trained'} />
      <p className="eyebrow">ALERT DETAIL · {isMock ? 'MOCK' : 'SAVED DETECTION'}</p>
      <h1 tabIndex={-1}>Alert detail</h1>
      <p>Informational detection record · {summary.alert_id}</p>
    </header>

    <section className="threat-detail-hero">
      <div className="threat-detail-hero-icon"><ShieldAlert aria-hidden="true" /></div>
      <div>
        <StatusIndicator status="information" label="Informational model detection" />
        <h2>{categoryDisplay}</h2>
        <p>
          This record describes a malicious model prediction; it does not indicate that a request was blocked or that the prediction is ground truth.
        </p>
      </div>
    </section>

    <section className="threat-detail-facts" aria-label="Alert attributes">
      <article>
        <span>Analyzed</span>
        <strong><time dateTime={summary.analyzed_at} title={fullTime} aria-label={fullTime}>{shortTime}</time></strong>
      </article>
      <article>
        <span>Targeted endpoint</span>
        <strong className={!summary.endpoint ? 'threat-endpoint-unknown' : undefined}>{endpointLabel(summary.endpoint)}</strong>
      </article>
      <article>
        <span>Model confidence estimate{isMock ? ' (mock)' : ''}</span>
        <strong>{(summary.confidence * 100).toFixed(1)}%</strong>
      </article>
      <article>
        <span>Input mode</span>
        <strong>{modeLabels[summary.mode]}</strong>
      </article>
    </section>

    <section className="threat-detail-grid">
      <article className="threat-panel threat-detail-card">
        <p className="eyebrow">MODEL PROVENANCE</p>
        <h2>{request?.model_name ?? modelLabel(summary.model_id)}</h2>
        <dl>
          <div><dt>Model ID</dt><dd><code>{summary.model_id}</code></dd></div>
          <div>
            <dt>Revision</dt>
            <dd>
              <code>{summary.model_version}</code>
              {isMock && <span className="threat-mock-value">mock</span>}
            </dd>
          </div>
          <div><dt>Model source</dt><dd>{isMock ? 'Mock' : 'Trained'}</dd></div>
          <div><dt>Predicted category ID</dt><dd><code>{summary.category}</code></dd></div>
          {summary.run_id && (
            <div>
              <dt>Run</dt>
              <dd>
                <code>{summary.run_id}</code>{' '}
                <Link className="traffic-inline-link" href={`/traffic?${new URLSearchParams({ view: 'history', run_id: summary.run_id })}`}>
                  View run history
                </Link>
              </dd>
            </div>
          )}
        </dl>
      </article>

      <article className="threat-panel threat-detail-card">
        <p className="eyebrow">LINKED REQUEST</p>
        <h2>
          {linkedAvailable
            ? `${request.method === 'UNKNOWN' ? 'Unknown' : request.method} ${request.endpoint || 'Unknown endpoint'}`
            : 'Related request evidence unavailable'}
        </h2>
        <dl>
          <div><dt>Alert ID</dt><dd><code>{summary.alert_id}</code></dd></div>
          <div><dt>Stored request ID</dt><dd><code>{summary.request_id}</code></dd></div>
          <div>
            <dt>Request endpoint</dt>
            <dd>{linkedAvailable ? endpointLabel(request.endpoint) : endpointLabel(summary.endpoint)}</dd>
          </div>
          {linkedAvailable && (
            <>
              <div><dt>Inference duration</dt><dd>{request.inference_time_ms.toFixed(3)} ms</dd></div>
              <div><dt>Predicted class</dt><dd>{request.class_label ?? request.class_id}</dd></div>
            </>
          )}
        </dl>
        {linkedAvailable ? (
          <Link
            className="threat-view-link threat-request-cta"
            href={requestHref}
            aria-label={`View exact stored request ${summary.request_id}`}
          >
            <ExternalLink aria-hidden="true" />View exact stored request
          </Link>
        ) : (
          <div className="threat-missing-evidence-box">
            <UnavailableState
              title="Related request evidence unavailable"
              detail="Primary alert metadata remains available above, but the linked request summary could not be retrieved from local storage."
            />
          </div>
        )}
      </article>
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
