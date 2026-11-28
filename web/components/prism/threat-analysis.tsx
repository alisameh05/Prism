'use client'

import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, Clock3, ExternalLink, ShieldAlert } from 'lucide-react'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { getThreatAlert, getThreatAlerts, type ThreatAlert } from '@/lib/prism/threat-service'
import { getTrafficRequests } from '@/lib/prism/traffic-service'

type Range = 'all' | '24h' | '7d'
const pageSize = 5
const categoryColors: Record<string, string> = {
  'SQL injection': 'var(--prism-color-chart-category-1)',
  'Path traversal': 'var(--prism-color-chart-category-2)',
  'Cross-site scripting': 'var(--prism-color-chart-category-3)',
  'Command injection': 'var(--prism-color-chart-category-4)',
}
const modeLabels = { manual: 'Manual analysis', simulation: 'Automatic simulation', bulk: 'Bulk analysis' } as const

function formatTime(value: string, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', ...options }).format(new Date(value))
}

type ThreatScope = { range: Range; category: string; endpoint: string; hourStart: number | null; page: number }

function buildScopeQuery(scope: ThreatScope) {
  const params = new URLSearchParams()
  if (scope.range !== 'all') params.set('range', scope.range)
  if (scope.category !== 'all') params.set('category', scope.category)
  if (scope.endpoint !== 'all') params.set('endpoint', scope.endpoint)
  if (scope.hourStart !== null) params.set('hourStart', String(scope.hourStart))
  if (scope.page > 0) params.set('page', String(scope.page))
  const query = params.toString()
  return query ? `?${query}` : ''
}

function endpointLabel(endpoint: string | null) {
  return endpoint || 'Endpoint unknown'
}

function ThreatSourceNote() {
  return <div className="threat-source-note" role="note">
    <span className="threat-source-mark" aria-hidden="true">i</span>
    <p><strong>Mock fixtures · alert API unavailable.</strong> All values, categories, confidence estimates, request links, and model revisions are illustrative fixtures—not trained-model evidence. Alert read contracts D4–D6 are not connected.</p>
    <StatusIndicator status="warning" label="Mock data" />
  </div>
}

function ThreatFilters({
  range, setRange, category, setCategory, endpoint, setEndpoint, categoriesInScope, endpointsInScope, clear,
}: {
  range: Range
  setRange: (value: Range) => void
  category: string
  setCategory: (value: string) => void
  endpoint: string
  setEndpoint: (value: string) => void
  categoriesInScope: string[]
  endpointsInScope: string[]
  clear: () => void
}) {
  const filtered = range !== 'all' || category !== 'all' || endpoint !== 'all'
  return <section className="threat-filter-panel" aria-label="Alert scope filters">
    <div className="threat-filter-title"><div><p className="eyebrow">ALERT SCOPE</p><h2>Filter detections</h2></div>{filtered && <button className="threat-clear-button" type="button" onClick={clear}>Clear filters</button>}</div>
    <div className="threat-filter-controls">
      <label><span>Time range</span><select value={range} onChange={(event) => setRange(event.target.value as Range)}><option value="all">All recorded time</option><option value="24h">Last 24 hours</option><option value="7d">Last 7 days</option></select></label>
      <label><span>Predicted category</span><select value={category} onChange={(event) => setCategory(event.target.value)}><option value="all">All categories</option>{categoriesInScope.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
      <label><span>Targeted endpoint</span><select value={endpoint} onChange={(event) => setEndpoint(event.target.value)}><option value="all">All endpoints</option><option value="unknown">Endpoint unknown</option>{endpointsInScope.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
    </div>
    <p className="threat-scope-caption">All recorded dates · Browser local time · Filter controls apply to every count and list</p>
  </section>
}

function SummaryCards({ alerts }: { alerts: ThreatAlert[] }) {
  const categoryCount = new Set(alerts.map((alert) => alert.category)).size
  const unknownCount = alerts.filter((alert) => !alert.endpoint).length
  return <section className="threat-summary-grid" aria-label="Scoped alert totals">
    <article className="threat-summary-card"><span className="threat-summary-label">Total alerts</span><strong>{alerts.length}</strong><span>Saved malicious predictions in scope</span></article>
    <article className="threat-summary-card"><span className="threat-summary-label">Detected categories</span><strong>{categoryCount}</strong><span>Distinct predicted attack types</span></article>
    <article className="threat-summary-card"><span className="threat-summary-label">Endpoint unknown</span><strong>{unknownCount}</strong><span>Alerts without a parsed endpoint</span></article>
  </section>
}

function Timeline({ alerts, onSelect, returnScope, selectedHour }: { alerts: ThreatAlert[]; onSelect: (range: Range, bucketStart?: number) => void; returnScope: string; selectedHour: number | null }) {
  const [expandedBucket, setExpandedBucket] = useState<number | null>(selectedHour)
  const bucketSize = 60 * 60 * 1000

  useEffect(() => setExpandedBucket(selectedHour), [selectedHour])
  const bins = useMemo(() => {
    const now = Date.now()
    const start = Math.floor((now - 24 * bucketSize) / bucketSize) * bucketSize
    return Array.from({ length: 24 }, (_, index) => {
      const bucketStart = start + index * bucketSize
      const bucketEnd = bucketStart + bucketSize
      return { bucketStart, bucketEnd, alerts: alerts.filter((alert) => {
        const time = new Date(alert.timestamp).getTime()
        return time >= bucketStart && time < bucketEnd
      }) }
    })
  }, [alerts])
  const maxCount = Math.max(1, ...bins.map((bin) => bin.alerts.length))
  const hasAny = bins.some((bin) => bin.alerts.length > 0)
  return <section className="threat-panel threat-timeline-panel" aria-labelledby="threat-timeline-title">
    <div className="threat-panel-heading"><div><p className="eyebrow">ACTIVITY · 24 HOURS</p><h2 id="threat-timeline-title">Threat timeline</h2><p>Hourly alert counts · Browser local time</p></div><Clock3 aria-hidden="true" /></div>
    {hasAny || expandedBucket !== null ? <>
      <div className="threat-timeline" role="group" aria-label="Hourly alert counts for the last 24 hours">
        {bins.map((bin) => <button className={`threat-timeline-bin${bin.alerts.length ? ' has-alerts' : ''}${expandedBucket === bin.bucketStart ? ' is-selected' : ''}`} key={bin.bucketStart} type="button" aria-label={`${bin.alerts.length} alerts from ${formatTime(new Date(bin.bucketStart).toISOString())} to ${formatTime(new Date(bin.bucketEnd).toISOString())}. Filter to this hour.`} title={`${bin.alerts.length} alerts · ${formatTime(new Date(bin.bucketStart).toISOString())}`} onClick={() => {
          setExpandedBucket(bin.bucketStart)
          onSelect('24h', bin.bucketStart)
        }}>
          <span className="threat-timeline-count">{bin.alerts.length || ''}</span><span className="threat-timeline-track"><span className="threat-timeline-bar" style={{ height: `${Math.max(bin.alerts.length ? 16 : 0, (bin.alerts.length / maxCount) * 100)}%` }} /></span>
          {(new Date(bin.bucketStart).getHours() % 4 === 0 || bin.alerts.length > 0) && <span className="threat-timeline-label">{new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).format(new Date(bin.bucketStart))}</span>}
        </button>)}
      </div>
      <div className="threat-timeline-footer"><span>{alerts.length} matching alerts across scope</span>{expandedBucket !== null && <button type="button" className="threat-inline-link" onClick={() => { setExpandedBucket(null); onSelect('all') }}>Clear hourly selection</button>}</div>
      {expandedBucket !== null && <div className="threat-bin-alerts" aria-live="polite"><strong>Alerts in selected hour</strong>{bins.find((bin) => bin.bucketStart === expandedBucket)?.alerts.length ? <ul>{bins.find((bin) => bin.bucketStart === expandedBucket)?.alerts.map((alert) => <li key={alert.id}><Link href={`/threats/alerts/${encodeURIComponent(alert.id)}${returnScope}`}>{alert.category} · {endpointLabel(alert.endpoint)}<span className="sr-only"> · View alert</span></Link></li>)}</ul> : <p>No alerts recorded in this hour.</p>}</div>}
      <div className="sr-only" aria-label="Accessible hourly alert data"><ul>{bins.filter((bin) => bin.alerts.length).map((bin) => <li key={bin.bucketStart}>{formatTime(new Date(bin.bucketStart).toISOString())}: {bin.alerts.length} alerts</li>)}</ul></div>
    </> : <div className="threat-chart-empty">No alerts in this time interval. Choose a wider time range to explore the saved fixtures.</div>}
  </section>
}

function DistributionPanel({
  title, subtitle, values, active, onSelect, kind,
}: {
  title: string
  subtitle: string
  values: { label: string; count: number; color?: string; value: string }[]
  active: string
  onSelect: (value: string) => void
  kind: 'category' | 'endpoint'
}) {
  const max = Math.max(1, ...values.map((item) => item.count))
  return <section className="threat-panel threat-distribution-panel" aria-label={title}>
    <div className="threat-panel-heading"><div><p className="eyebrow">DISTRIBUTION</p><h2>{title}</h2><p>{subtitle}</p></div><span>{values.reduce((sum, item) => sum + item.count, 0)} alerts</span></div>
    {values.length ? <div className="threat-distribution-list">{values.map((item, index) => <div className="threat-distribution-row" key={item.value}>
      <button className="threat-distribution-action" type="button" aria-pressed={active === item.value} onClick={() => onSelect(active === item.value ? 'all' : item.value)}>
        <span className="threat-distribution-rank">{String(index + 1).padStart(2, '0')}</span><span className="threat-distribution-label" title={item.label}>{item.label}</span><span className="threat-distribution-count">{item.count}</span>
      </button>
      <div className="threat-distribution-track" aria-hidden="true"><span style={{ width: `${(item.count / max) * 100}%`, backgroundColor: item.color ?? 'var(--prism-color-chart-other)' }} /></div>
    </div>)}</div> : <p className="threat-chart-empty">No {kind === 'category' ? 'categories' : 'endpoints'} in this scope.</p>}
  </section>
}

function AlertTable({ alerts, returnScope }: { alerts: ThreatAlert[]; returnScope: string }) {
  return <div className="threat-table-wrap" tabIndex={0} aria-label="Scrollable security alerts table">
    <table className="threat-table"><caption className="sr-only">Mock security alert records and their exact stored request IDs</caption>
      <thead><tr><th scope="col">Alert</th><th scope="col">Predicted category</th><th scope="col">Endpoint</th><th scope="col">Analyzed</th><th scope="col">Confidence</th><th scope="col">Source · model</th><th scope="col"><span className="sr-only">Open detail</span></th></tr></thead>
      <tbody>{alerts.map((alert) => <tr key={alert.id}>
        <td><span className="threat-alert-id">{alert.id}</span><small>Request {alert.requestId}</small></td>
        <td><span className="threat-category-value"><span aria-hidden="true" style={{ backgroundColor: categoryColors[alert.category] ?? 'var(--prism-color-chart-other)' }} />{alert.category}</span></td>
        <td><span className={!alert.endpoint ? 'threat-endpoint-unknown' : ''}>{endpointLabel(alert.endpoint)}</span></td>
        <td><time dateTime={alert.timestamp} title={new Date(alert.timestamp).toLocaleString()}>{formatTime(alert.timestamp, { year: 'numeric' })}</time></td>
        <td className="threat-number">{(alert.confidence * 100).toFixed(1)}% <span className="threat-mock-value">mock</span></td>
        <td><span>{modeLabels[alert.mode]}</span><small>{alert.model} · {alert.revision} · mock</small></td>
        <td><Link className="threat-view-link" href={`/threats/alerts/${encodeURIComponent(alert.id)}${returnScope}`} aria-label={`View alert ${alert.id}, ${alert.category}, ${endpointLabel(alert.endpoint)}, request ${alert.requestId}`}>View alert<ArrowRight aria-hidden="true" /></Link></td>
      </tr>)}</tbody>
    </table>
  </div>
}

export function ThreatAnalysis() {
  const allAlerts = useMemo(() => getThreatAlerts(), [])
  const [range, setRange] = useState<Range>('all')
  const [category, setCategory] = useState('all')
  const [endpoint, setEndpoint] = useState('all')
  const [page, setPage] = useState(0)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [hourStart, setHourStart] = useState<number | null>(null)

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const storedRange = params.get('range')
    const storedCategory = params.get('category')
    const storedEndpoint = params.get('endpoint')
    const storedHour = Number(params.get('hourStart'))
    const storedPage = Number(params.get('page'))
    if (storedRange === '24h' || storedRange === '7d') setRange(storedRange)
    if (storedCategory && allAlerts.some((alert) => alert.category === storedCategory)) setCategory(storedCategory)
    if (storedEndpoint && (storedEndpoint === 'unknown' || allAlerts.some((alert) => alert.endpoint === storedEndpoint))) setEndpoint(storedEndpoint)
    if (Number.isFinite(storedHour) && params.has('hourStart')) setHourStart(storedHour)
    if (Number.isInteger(storedPage) && storedPage > 0) setPage(Math.min(storedPage, Math.max(0, Math.ceil(allAlerts.length / pageSize) - 1)))
  }, [allAlerts])

  useEffect(() => {
    const timer = window.setTimeout(() => setState('ready'), 180)
    return () => window.clearTimeout(timer)
  }, [])

  const filtered = useMemo(() => {
    const now = Date.now()
    return allAlerts.filter((alert) => {
      const timestamp = new Date(alert.timestamp).getTime()
      const withinRange = range === 'all' || now - timestamp <= (range === '24h' ? 24 : 168) * 60 * 60 * 1000
      const withinHour = hourStart === null || (timestamp >= hourStart && timestamp < hourStart + 60 * 60 * 1000)
      const categoryMatches = category === 'all' || alert.category === category
      const endpointMatches = endpoint === 'all' || (endpoint === 'unknown' ? !alert.endpoint : alert.endpoint === endpoint)
      return withinRange && withinHour && categoryMatches && endpointMatches
    })
  }, [allAlerts, range, category, endpoint, hourStart])

  useEffect(() => {
    setPage((current) => Math.min(current, Math.max(0, Math.ceil(filtered.length / pageSize) - 1)))
  }, [filtered.length])

  const categoriesInScope = Array.from(new Set(allAlerts.map((alert) => alert.category))).sort()
  const endpointsInScope = Array.from(new Set(allAlerts.map((alert) => alert.endpoint).filter((value): value is string => Boolean(value)))).sort()
  const categoryValues = Array.from(filtered.reduce((counts, alert) => counts.set(alert.category, (counts.get(alert.category) ?? 0) + 1), new Map<string, number>()).entries())
    .sort(([a, countA], [b, countB]) => countB - countA || a.localeCompare(b))
    .map(([label, count]) => ({ label, count, value: label, color: categoryColors[label] }))
  const endpointCounts = new Map<string, number>()
  filtered.forEach((alert) => { if (alert.endpoint) endpointCounts.set(alert.endpoint, (endpointCounts.get(alert.endpoint) ?? 0) + 1) })
  const endpointValues = [...endpointCounts.entries()].sort(([a, countA], [b, countB]) => countB - countA || a.localeCompare(b)).map(([label, count]) => ({ label, count, value: label }))
  const unknownCount = filtered.filter((alert) => !alert.endpoint).length
  if (unknownCount) endpointValues.push({ label: 'Endpoint unknown', count: unknownCount, value: 'unknown' })
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize))
  const visible = filtered.slice(page * pageSize, (page + 1) * pageSize)
  const hasPredictions = getTrafficRequests().length > 0
  const filterChanged = range !== 'all' || category !== 'all' || endpoint !== 'all' || hourStart !== null
  const returnScope = buildScopeQuery({ range, category, endpoint, hourStart, page })

  function persistScope(scope: ThreatScope) {
    const query = buildScopeQuery(scope)
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${query}`)
  }
  function clearFilters() {
    setRange('all'); setCategory('all'); setEndpoint('all'); setHourStart(null); setPage(0)
    persistScope({ range: 'all', category: 'all', endpoint: 'all', hourStart: null, page: 0 })
  }
  function updateRange(value: Range, binStart: number | null = null) {
    setRange(value); setHourStart(binStart); setPage(0)
    persistScope({ range: value, category, endpoint, hourStart: binStart, page: 0 })
  }
  function updateCategory(value: string) {
    setCategory(value); setPage(0)
    persistScope({ range, category: value, endpoint, hourStart, page: 0 })
  }
  function updateEndpoint(value: string) {
    setEndpoint(value); setPage(0)
    persistScope({ range, category, endpoint: value, hourStart, page: 0 })
  }
  function changePage(value: number) {
    const nextPage = Math.min(pageCount - 1, Math.max(0, value))
    setPage(nextPage)
    persistScope({ range, category, endpoint, hourStart, page: nextPage })
  }
  function retry() {
    setState('loading')
    window.setTimeout(() => setState('ready'), 250)
  }

  return <div className="page-stack traffic-page threat-page">
    <header className="page-heading traffic-heading">
      <div><p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p><h1 tabIndex={-1}>Threat Analysis</h1><p className="traffic-lede">Explore saved malicious predictions by time, category, and targeted endpoint.</p></div>
      <StatusIndicator status="warning" label="Development mock data" />
    </header>
    <ThreatSourceNote />
    <ThreatFilters range={range} setRange={(value) => updateRange(value)} category={category} setCategory={updateCategory} endpoint={endpoint} setEndpoint={updateEndpoint} categoriesInScope={categoriesInScope} endpointsInScope={endpointsInScope} clear={clearFilters} />
    {state === 'loading' ? <div className="threat-state-panel"><LoadingState label="Loading scoped alerts" detail="Reading the local alert fixture service…" /></div> : state === 'error' ? <div className="threat-state-panel"><ErrorState title="Alert records could not be loaded" detail="The fixture read failed. Any displayed totals are last known." action={<button type="button" className="threat-inline-link" onClick={retry}>Retry</button>} /></div> : <>
      <SummaryCards alerts={filtered} />
      {!hasPredictions ? <EmptyState title="No predictions have been saved" detail="Analyze a request in Testing Lab to create local activity." action={<Link className="threat-view-link" href="/testing">Open Testing Lab<ArrowRight aria-hidden="true" /></Link>} /> : <>
        <div className="threat-analysis-grid">
          <Timeline alerts={filtered} onSelect={updateRange} returnScope={returnScope} selectedHour={hourStart} />
          <DistributionPanel title="Attack category distribution" subtitle="Ranked predicted categories · horizontal count bars" values={categoryValues} active={category} onSelect={updateCategory} kind="category" />
          <DistributionPanel title="Targeted endpoints" subtitle="Known endpoints ranked by alert count" values={endpointValues} active={endpoint} onSelect={updateEndpoint} kind="endpoint" />
        </div>
        <section className="threat-alerts-panel" aria-labelledby="security-alerts-title">
          <header className="threat-alerts-header"><div><p className="eyebrow">SAVED DETECTIONS</p><h2 id="security-alerts-title">Security alerts</h2><p>Newest first · {filtered.length} {filtered.length === 1 ? 'alert' : 'alerts'} in scope</p></div><span className="threat-alert-total"><ShieldAlert aria-hidden="true" />{filtered.length} total</span></header>
          {filtered.length === 0 ? <EmptyState title={filterChanged ? 'No alerts match these filters' : 'No alerts have been saved in this scope'} detail={filterChanged ? 'Clear one or more filters to return to the full recorded scope.' : 'There are saved predictions, but none were classified as malicious in this scope.'} action={filterChanged ? <button type="button" className="threat-inline-link" onClick={clearFilters}>Clear filters</button> : <Link className="threat-view-link" href="/testing">Open Testing Lab<ArrowRight aria-hidden="true" /></Link>} /> : <AlertTable alerts={visible} returnScope={returnScope} />}
          <div className="threat-pagination"><span>Page {page + 1} of {pageCount} · {filtered.length} results</span><div><button type="button" className="threat-page-button" aria-label="Previous page" disabled={page === 0} onClick={() => changePage(page - 1)}><ChevronLeft aria-hidden="true" />Previous</button><button type="button" className="threat-page-button" aria-label="Next page" disabled={page + 1 >= pageCount} onClick={() => changePage(page + 1)}>Next<ChevronRight aria-hidden="true" /></button></div></div>
        </section>
      </>}
    </>}
    <p className="threat-contract-note">Fixture-local filtering and pagination. The backend-owned alert list, aggregate, and detail read contracts are not connected; no production alert data or model evidence is implied.</p>
  </div>
}

export function ThreatAlertDetail({ alertId, returnScope = '' }: { alertId: string; returnScope?: string }) {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const detail = useMemo(() => getThreatAlert(alertId), [alertId, attempt])
  const normalizedReturnScope = returnScope.replace(/^\?/, '')
  const requestParams = new URLSearchParams({ fromAlert: alertId })
  if (normalizedReturnScope) requestParams.set('returnScope', normalizedReturnScope)
  const requestHref = (requestId: string) => `/traffic/requests/${encodeURIComponent(requestId)}?${requestParams.toString()}`
  useEffect(() => {
    setState('loading')
    const timer = window.setTimeout(() => setState('ready'), 160)
    return () => window.clearTimeout(timer)
  }, [alertId, attempt])

  return <div className="page-stack traffic-page threat-page threat-detail-page">
    <header className="threat-detail-header"><Link className="traffic-back-link" href={`/threats${returnScope}`}><ArrowLeft aria-hidden="true" />Back to Threat Analysis</Link><p className="eyebrow">ALERT DETAIL · {detail ? 'MOCK FIXTURE' : 'LOOKUP'}</p><h1 tabIndex={-1}>Alert detail</h1><p>Informational detection record · {alertId}</p></header>
    <ThreatSourceNote />
    {state === 'loading' ? <div className="threat-state-panel"><LoadingState label="Loading alert detail" detail="Resolving the alert and its exact stored request…" /></div> : state === 'error' ? <div className="threat-state-panel"><ErrorState title="Alert detail could not be loaded" detail="The local detail read failed. The alert ID has been preserved." action={<button type="button" className="threat-inline-link" onClick={() => setAttempt((value) => value + 1)}>Retry</button>} /></div> : !detail ? <UnavailableState title="Alert not found" detail="This alert ID is not present in the current mock fixture set. The live detail read contract is not connected." action={<Link className="threat-view-link" href={`/threats${returnScope}`}><ArrowLeft aria-hidden="true" />Go to Threat Analysis</Link>} /> : <>
      <section className="threat-detail-hero"><div className="threat-detail-hero-icon"><ShieldAlert aria-hidden="true" /></div><div><StatusIndicator status="information" label="Informational model detection" /><h2>{detail.alert.category}</h2><p>This record describes a malicious model prediction; it does not indicate that a request was blocked or that the prediction is ground truth.</p></div></section>
      <section className="threat-detail-facts" aria-label="Alert attributes">
        <article><span>Analyzed</span><strong><time dateTime={detail.alert.timestamp}>{formatTime(detail.alert.timestamp, { year: 'numeric', second: '2-digit' })}</time></strong></article>
        <article><span>Targeted endpoint</span><strong>{endpointLabel(detail.alert.endpoint)}</strong></article>
        <article><span>Confidence · mock</span><strong>{(detail.alert.confidence * 100).toFixed(1)}%</strong></article>
        <article><span>Input mode</span><strong>{modeLabels[detail.alert.mode]}</strong></article>
      </section>
      <section className="threat-detail-grid">
        <article className="threat-panel threat-detail-card"><p className="eyebrow">MODEL PROVENANCE</p><h2>{detail.alert.model}</h2><dl><div><dt>Model ID</dt><dd><code>{detail.alert.modelId}</code></dd></div><div><dt>Revision</dt><dd><code>{detail.alert.revision}</code><span className="threat-mock-value">mock</span></dd></div><div><dt>Provider</dt><dd>{detail.alert.provider} · mock fixture</dd></div></dl></article>
        <article className="threat-panel threat-detail-card"><p className="eyebrow">LINKED REQUEST</p><h2>{detail.request ? `${detail.request.method} ${detail.request.endpoint || 'Unknown endpoint'}` : 'Request evidence unavailable'}</h2><dl><div><dt>Alert ID</dt><dd><code>{detail.alert.id}</code></dd></div><div><dt>Stored request ID</dt><dd><code>{detail.alert.requestId}</code></dd></div><div><dt>Request endpoint</dt><dd>{detail.request ? endpointLabel(detail.request.endpoint || null) : 'Not available'}</dd></div><div><dt>Reference label</dt><dd>{detail.request?.referenceLabel ?? 'Not supplied'}</dd></div></dl>
          {detail.request ? <Link className="threat-view-link threat-request-cta" href={requestHref(detail.alert.requestId)} aria-label={`View exact stored request ${detail.alert.requestId}`}><ExternalLink aria-hidden="true" />View exact stored request</Link> : <p className="threat-missing-evidence">Alert metadata remains available, but its linked request fixture could not be retrieved.</p>}
        </article>
      </section>
      {detail.request && <section className="threat-panel threat-request-summary"><div className="threat-panel-heading"><div><p className="eyebrow">REQUEST SUMMARY</p><h2>Exact linked request</h2><p>Read-only summary of request {detail.alert.requestId}</p></div><Link className="threat-inline-link" href={requestHref(detail.alert.requestId)}>Open request <ArrowRight aria-hidden="true" /></Link></div><dl><div><dt>Method</dt><dd>{detail.request.method}</dd></div><div><dt>Endpoint</dt><dd>{endpointLabel(detail.request.endpoint || null)}</dd></div><div><dt>Host</dt><dd>{detail.request.host || 'Unknown'}</dd></div><div><dt>Input mode</dt><dd>{modeLabels[detail.request.mode]}</dd></div></dl><pre>{detail.request.requestText}</pre></section>}
    </>}
  </div>
}
