'use client'

import { useContext, useMemo, useState } from 'react'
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
  FlaskConical,
  ShieldCheck,
  ShieldX,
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
import { ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { getOverviewSnapshot, type OverviewModelId, type OverviewPanelState, type OverviewPrediction, type OverviewSnapshot } from '@/lib/prism/overview-service'

const ranges = [
  { value: '24h', label: 'Last 24 hours' },
  { value: '7d', label: 'Last 7 days' },
  { value: '30d', label: 'Last 30 days' },
  { value: 'all', label: 'All recorded dates' },
] as const

type RangeValue = (typeof ranges)[number]['value']

const categoryColors = [
  'var(--prism-color-chart-category-1)',
  'var(--prism-color-chart-category-2)',
  'var(--prism-color-chart-category-3)',
  'var(--prism-color-chart-category-4)',
  'var(--prism-color-chart-category-5)',
]

const categoryColorByName: Record<string, string> = {
  'SQL injection': categoryColors[0],
  'Command injection': categoryColors[1],
  'Cross-site scripting': categoryColors[2],
  'Path traversal': categoryColors[3],
  'Server-side request forgery': categoryColors[4],
}

function categoryColor(category: string) {
  return categoryColorByName[category] ?? categoryColors[4]
}

function hrefWithScope(path: string, range: RangeValue) {
  return range === 'all' ? path : `${path}?range=${range}`
}

function isWithinRange(timestamp: string, range: RangeValue) {
  if (range === 'all') return true
  const hours = range === '24h' ? 24 : range === '7d' ? 24 * 7 : 24 * 30
  return Date.now() - new Date(timestamp).getTime() <= hours * 60 * 60 * 1000
}

function formatTime(value: string, timeZone: string, options: Intl.DateTimeFormatOptions = {}) {
  return new Intl.DateTimeFormat(undefined, { timeZone, ...options }).format(new Date(value))
}

function StatePanel({ state, title, detail, onRetry, action }: { state: OverviewPanelState; title: string; detail?: string; onRetry?: () => void; action?: React.ReactNode }) {
  if (state === 'ready') return null
  if (state === 'loading') return <LoadingState label={title} detail={detail} />
  if (state === 'empty') return <div className="overview-inline-state"><span>{title}</span>{detail && <span>{detail}</span>}{action}</div>
  if (state === 'error') return <ErrorState title={title} detail={detail} action={<button className="overview-text-button" type="button" onClick={onRetry}>Retry</button>} />
  return <UnavailableState title={title} detail={detail} action={onRetry ? <button className="overview-text-button" type="button" onClick={onRetry}>Retry</button> : undefined} />
}

function PanelHeader({ eyebrow, title, titleId, description, action }: { eyebrow?: string; title: string; titleId: string; description?: string; action?: React.ReactNode }) {
  return <header className="overview-panel-header">
    <div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h2 id={titleId}>{title}</h2>{description && <p className="overview-description">{description}</p>}</div>
    {action}
  </header>
}

function RequestVolumeChart({ rows, range, timeZone, onRetry, onClearRange }: { rows: OverviewPrediction[]; range: RangeValue; timeZone: string; onRetry: () => void; onClearRange: () => void }) {
  const data = useMemo(() => {
    const grouped = new Map<string, { label: string; total: number; legitimate: number; malicious: number }>()
    for (const row of rows) {
      const date = new Date(row.timestamp)
      const key = range === '24h' ? `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}-${date.getHours()}` : `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`
      const label = range === '24h'
        ? formatTime(row.timestamp, timeZone, { hour: 'numeric' })
        : formatTime(row.timestamp, timeZone, { month: 'short', day: 'numeric' })
      const point = grouped.get(key) ?? { label, total: 0, legitimate: 0, malicious: 0 }
      point.total += 1
      point[row.verdict] += 1
      grouped.set(key, point)
    }
    return Array.from(grouped.values()).reverse()
  }, [rows, range, timeZone])

  return <section className="overview-panel overview-chart-panel" aria-labelledby="volume-title">
    <PanelHeader titleId="volume-title" eyebrow="OBSERVED ACTIVITY" title="Request volume" description={`Mock prediction records · ${range === 'all' ? 'all dates' : ranges.find((item) => item.value === range)?.label.toLowerCase()} · ${timeZone}`} action={<Link className="overview-panel-link" href={hrefWithScope('/traffic', range)}>View traffic <ArrowRight aria-hidden="true" /></Link>} />
    <StatePanel state={rows.length ? 'ready' : 'empty'} title={range === 'all' ? 'No requests analyzed yet' : 'No requests in this range'} detail={range === 'all' ? 'Run a request in Testing Lab to see activity here.' : 'No mock predictions fall within the selected period.'} action={range === 'all' ? <Link className="overview-text-button" href="/testing">Open Testing Lab</Link> : <button className="overview-text-button" type="button" onClick={onClearRange}>Clear date range</button>} onRetry={onRetry} />
    {rows.length > 0 && <>
      <div className="overview-chart" role="img" aria-label={`Request volume line chart with ${data.length} time buckets. Counts are shown in the accessible table below.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 12, right: 14, bottom: 0, left: -16 }} accessibilityLayer>
            <CartesianGrid stroke="var(--prism-color-hairline)" vertical={false} />
            <XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} minTickGap={16} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} />
            <Tooltip contentStyle={{ background: 'var(--prism-color-surface-raised)', border: '1px solid var(--prism-color-hairline-strong)', borderRadius: 8, color: 'var(--prism-color-ink)' }} />
            <Line type="monotone" dataKey="total" name="Total requests" stroke="var(--prism-color-chart-total)" strokeWidth={2} dot={{ r: 3, fill: 'var(--prism-color-chart-total)' }} activeDot={{ r: 5 }} />
            <Line type="monotone" dataKey="legitimate" name="Legitimate" stroke="var(--prism-color-status-legitimate)" strokeWidth={2} strokeDasharray="0" dot={{ r: 3, fill: 'var(--prism-color-status-legitimate)' }} />
            <Line type="monotone" dataKey="malicious" name="Malicious" stroke="var(--prism-color-status-malicious)" strokeWidth={2} strokeDasharray="6 4" dot={{ r: 3, fill: 'var(--prism-color-status-malicious)' }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="overview-chart-legend" aria-label="Chart series">
        <span><i className="legend-total" />Total requests</span><span><i className="legend-legitimate" />Legitimate</span><span><i className="legend-malicious" />Malicious</span>
      </div>
      <details className="overview-chart-data"><summary>View chart data table</summary><div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable request volume data">
        <table className="prism-table"><caption className="sr-only">Request volume by time bucket</caption><thead><tr><th scope="col">Time ({timeZone})</th><th scope="col" className="numeric">Total</th><th scope="col" className="numeric">Legitimate</th><th scope="col" className="numeric">Malicious</th></tr></thead><tbody>{data.map((point) => <tr key={point.label}><th scope="row">{point.label}</th><td className="numeric">{point.total}</td><td className="numeric">{point.legitimate}</td><td className="numeric">{point.malicious}</td></tr>)}</tbody></table>
      </div></details>
    </>}
  </section>
}

function AttackDistribution({ rows, range, onRetry }: { rows: OverviewPrediction[]; range: RangeValue; onRetry: () => void }) {
  const data = useMemo(() => {
    const counts = new Map<string, number>()
    rows.filter((row) => row.verdict === 'malicious').forEach((row) => {
      const category = row.category ?? 'Unknown category'
      counts.set(category, (counts.get(category) ?? 0) + 1)
    })
    return Array.from(counts, ([category, count]) => ({ category, count })).sort((a, b) => b.count - a.count || a.category.localeCompare(b.category))
  }, [rows])
  const router = useRouter()

  function openCategory(category: string) {
    const query = new URLSearchParams({ category, ...(range !== 'all' ? { range } : {}) })
    router.push(`/threats?${query.toString()}`)
  }

  return <section className="overview-panel overview-chart-panel" aria-labelledby="distribution-title">
    <PanelHeader titleId="distribution-title" eyebrow="PREDICTED ATTACKS" title="Attack distribution" description="Predicted categories · count" action={<Link className="overview-panel-link" href={hrefWithScope('/threats', range)}>Threat analysis <ArrowRight aria-hidden="true" /></Link>} />
    <StatePanel state={data.length === 0 ? 'empty' : 'ready'} title="No alerts in this range" detail="No malicious predictions were recorded in the selected period." onRetry={onRetry} />
    {data.length > 0 && <>
      <div className="overview-chart overview-bar-chart" role="img" aria-label="Attack categories ranked by count. An accessible table below provides exact counts and actions.">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 16, bottom: 0, left: 12 }} accessibilityLayer>
            <CartesianGrid stroke="var(--prism-color-hairline)" horizontal={false} />
            <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-chart-axis)', fontSize: 11 }} />
            <YAxis type="category" dataKey="category" width={132} tickLine={false} axisLine={false} tick={{ fill: 'var(--prism-color-body)', fontSize: 11 }} />
            <Tooltip cursor={{ fill: 'var(--prism-color-overlay-soft)' }} contentStyle={{ background: 'var(--prism-color-surface-raised)', border: '1px solid var(--prism-color-hairline-strong)', borderRadius: 8, color: 'var(--prism-color-ink)' }} />
            <Bar dataKey="count" name="Predicted malicious requests" radius={[0, 4, 4, 0]} onClick={(_, index) => { const category = data[index]?.category; if (category) openCategory(category) }}>
              {data.map((entry) => <Cell key={entry.category} fill={categoryColor(entry.category)} cursor="pointer" />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="overview-category-list" aria-label="Attack categories with exact counts">{data.map((entry) => <button className="overview-category-row" key={entry.category} type="button" onClick={() => openCategory(entry.category)}><span className="category-swatch" style={{ backgroundColor: categoryColor(entry.category) }} aria-hidden="true" /><span>{entry.category}</span><strong>{entry.count}</strong><span className="sr-only">Open Threat Analysis filtered to {entry.category}</span></button>)}</div>
      <details className="overview-chart-data"><summary>View chart data table</summary><div className="prism-table-wrap" tabIndex={0} aria-label="Scrollable attack category data"><table className="prism-table"><caption className="sr-only">Predicted attack categories and counts</caption><thead><tr><th scope="col">Category</th><th scope="col" className="numeric">Count</th><th scope="col">Action</th></tr></thead><tbody>{data.map((entry) => <tr key={entry.category}><th scope="row">{entry.category}</th><td className="numeric">{entry.count}</td><td><button className="overview-text-button" type="button" onClick={() => openCategory(entry.category)}>View category</button></td></tr>)}</tbody></table></div></details>
    </>}
  </section>
}

function ReadinessCard({ icon: Icon, label, detail, state }: { icon: LucideIcon; label: string; detail: string; state: OverviewPanelState }) {
  return <article className="overview-readiness-card">
    <span className="overview-readiness-icon"><Icon aria-hidden="true" /></span>
    <span className="overview-readiness-copy"><strong>{label}</strong><span>{detail}</span></span>
    <StatusIndicator status={state === 'ready' ? 'success' : state === 'error' ? 'error' : state === 'empty' ? 'warning' : state === 'loading' ? 'processing' : 'unknown'} label={state === 'ready' ? 'Available' : state === 'error' ? 'Error' : state === 'empty' ? 'Empty' : state === 'loading' ? 'Loading' : 'Unavailable'} />
  </article>
}

function BenchmarkSnapshot({ modelId, modelName, modelRevision, state, detail }: { modelId: OverviewModelId; modelName: string; modelRevision: string | null; state: OverviewPanelState; detail: string }) {
  return <section className="overview-panel overview-benchmark" aria-labelledby="benchmark-title">
    <PanelHeader titleId="benchmark-title" eyebrow="EVIDENCE · INDEPENDENT OF ACTIVITY FILTERS" title="Measured benchmark snapshot" description={`${modelName}${modelRevision ? ` · revision ${modelRevision}` : ''}`} action={<Link className="overview-panel-link" href={`/benchmark?model=${encodeURIComponent(modelId)}`}>View benchmark <ArrowRight aria-hidden="true" /></Link>} />
    {state === 'loading' ? <LoadingState label="Loading benchmark evidence" /> : state === 'error' ? <ErrorState title="Benchmark evidence could not be read" detail={detail} action={<button className="overview-text-button" type="button" onClick={() => window.location.reload()}>Retry</button>} /> : state !== 'ready' ? <div className="overview-evidence-unavailable"><StatusIndicator status="unknown" label="Unavailable" /><p>{detail}</p><span>Held-out test macro F1</span><strong>N/A</strong><span>Held-out test accuracy</span><strong>N/A</strong><small>No trained-model measurements are shown without matching installed evidence.</small></div> : <p className="overview-description">Measured evidence is available for the selected model.</p>}
  </section>
}

export function OverviewDashboard({ initialSnapshot }: { initialSnapshot: OverviewSnapshot }) {
  const { selectedModel } = useContext(ModelSelectionContext)
  const [range, setRange] = useState<RangeValue>('all')
  const activeModelId = (initialSnapshot.models.some((model) => model.id === selectedModel) ? selectedModel : 'logistic_regression') as OverviewModelId
  const activeModel = initialSnapshot.models.find((model) => model.id === activeModelId) ?? initialSnapshot.models[0]
  const filteredPredictions = useMemo(() => initialSnapshot.predictions.filter((row) => isWithinRange(row.timestamp, range)), [initialSnapshot.predictions, range])
  const alerts = filteredPredictions.filter((row) => row.verdict === 'malicious' && row.alertId).slice(0, 4)
  const total = filteredPredictions.length
  const legitimate = filteredPredictions.filter((row) => row.verdict === 'legitimate').length
  const malicious = filteredPredictions.filter((row) => row.verdict === 'malicious').length
  const meanInference = total ? filteredPredictions.reduce((sum, row) => sum + row.inferenceTimeMs, 0) / total : null
  const maliciousShare = total ? malicious / total * 100 : null
  const rangeLabel = ranges.find((item) => item.value === range)?.label ?? 'All recorded dates'

  return <div className="page-stack overview-page">
    <header className="page-heading overview-heading">
      <div><p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p><h1 tabIndex={-1}>Overview</h1><p className="overview-lede">A clear read on local model readiness, observed traffic, and the evidence behind it.</p></div>
      <div className="overview-heading-actions"><StatusIndicator status="warning" label="Development mock data" /><Link className="overview-primary-action" href="/testing"><FlaskConical aria-hidden="true" />Open Testing Lab</Link></div>
    </header>

    <section className="overview-section" aria-labelledby="readiness-heading">
      <div className="overview-section-heading"><div><p className="eyebrow">SYSTEM READINESS</p><h2 id="readiness-heading">Ready for local analysis?</h2></div><span className="overview-mock-note"><span aria-hidden="true" /> All readiness indicators below are fixture-backed</span></div>
      <div className="overview-readiness-grid">
        {initialSnapshot.models.map((model) => <ReadinessCard key={model.id} icon={model.id === 'ann' ? Activity : ShieldCheck} label={`${model.name}${model.id === activeModelId ? ' · Selected' : ''}`} detail={model.state === 'ready' ? `${model.revision} · Mock model` : model.reason ?? 'Model unavailable'} state={model.state === 'ready' ? 'ready' : 'unavailable'} />)}
        <ReadinessCard icon={CircleAlert} label={initialSnapshot.service.label} detail={initialSnapshot.service.detail} state={initialSnapshot.service.state} />
        <ReadinessCard icon={Database} label="Prediction history" detail={initialSnapshot.storage.detail} state={initialSnapshot.storage.state} />
        <ReadinessCard icon={Activity} label="Sample traffic" detail={initialSnapshot.sampleTraffic.detail} state={initialSnapshot.sampleTraffic.state} />
      </div>
    </section>

    <section className="overview-activity" aria-labelledby="activity-heading">
      <div className="overview-activity-heading"><div><p className="eyebrow">OBSERVED ACTIVITY</p><h2 id="activity-heading">Prediction activity</h2><p className="overview-description">Mock prediction fixtures · not connected to local history</p></div>
        <div className="overview-range-control"><label htmlFor="overview-range">Time range</label><select id="overview-range" value={range} onChange={(event) => setRange(event.target.value as RangeValue)}>{ranges.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select>{range !== 'all' && <button className="overview-text-button" type="button" onClick={() => setRange('all')}>Clear date range</button>}</div>
      </div>
      <div className="overview-kpi-grid" aria-live="polite" aria-atomic="true">
        <article className="overview-kpi"><span>Total analyzed</span><strong>{total.toLocaleString()}</strong><small>Mock prediction records</small><Activity aria-hidden="true" /></article>
        <article className="overview-kpi"><span>Predicted legitimate</span><strong>{legitimate.toLocaleString()}</strong><small>Of {total.toLocaleString()} successfully classified</small><ShieldCheck aria-hidden="true" /></article>
        <article className="overview-kpi"><span>Predicted malicious</span><strong>{malicious.toLocaleString()}</strong><small>Of {total.toLocaleString()} successfully classified</small><ShieldX aria-hidden="true" /></article>
        <article className="overview-kpi"><span>Malicious share</span><strong>{maliciousShare === null ? 'N/A' : `${maliciousShare.toFixed(1)}%`}</strong><small>Denominator: {total.toLocaleString()} predictions</small><ArrowUpRight aria-hidden="true" /></article>
        <article className="overview-kpi"><span>Mean inference time</span><strong>{meanInference === null ? 'N/A' : <>{meanInference.toFixed(1)}<small> ms</small></>}</strong><small>n = {total.toLocaleString()} recorded predictions</small><Clock3 aria-hidden="true" /></article>
      </div>
      {initialSnapshot.activityState === 'loading' ? <LoadingState label="Loading observed activity" /> : initialSnapshot.activityState === 'error' ? <ErrorState title="Activity could not be read" detail="The activity panel is independent; the rest of Overview remains available." action={<button className="overview-text-button" type="button" onClick={() => window.location.reload()}>Retry activity</button>} /> : initialSnapshot.activityState === 'unavailable' ? <UnavailableState title="Activity unavailable" detail="The local activity read API is not configured." /> : null}
      <div className="overview-charts-grid">
        <RequestVolumeChart rows={filteredPredictions} range={range} timeZone={initialSnapshot.timeZone} onRetry={() => window.location.reload()} onClearRange={() => setRange('all')} />
        <AttackDistribution rows={filteredPredictions} range={range} onRetry={() => window.location.reload()} />
      </div>
      <p className="overview-scope-note"><span className="overview-mock-pill">MOCK</span> {rangeLabel} · Times shown in {initialSnapshot.timeZone} · Activity values describe predictions, not ground truth.</p>
    </section>

    <section className="overview-panel overview-alerts" aria-labelledby="alerts-title">
      <PanelHeader titleId="alerts-title" eyebrow="PREDICTED DETECTIONS" title="Recent alerts" description={`Newest malicious predictions in ${rangeLabel.toLowerCase()} · mock fixtures`} action={<Link className="overview-panel-link" href={hrefWithScope('/threats', range)}>View all alerts <ArrowRight aria-hidden="true" /></Link>} />
      {initialSnapshot.alertsState === 'loading' ? <LoadingState label="Loading recent alerts" /> : initialSnapshot.alertsState === 'error' ? <ErrorState title="Alerts could not be read" detail="Other Overview panels are unaffected." action={<button className="overview-text-button" type="button" onClick={() => window.location.reload()}>Retry alerts</button>} /> : initialSnapshot.alertsState === 'unavailable' ? <UnavailableState title="Alerts unavailable" detail="The local alert read API is not configured." /> : alerts.length === 0 ? <div className="overview-no-alerts"><StatusIndicator status="success" label="No alerts in this range" /><span>0 predicted malicious requests</span></div> : <div className="overview-alert-list">{alerts.map((alert) => <AlertRow key={alert.id} alert={alert} timeZone={initialSnapshot.timeZone} />)}</div>}
    </section>

    <BenchmarkSnapshot modelId={activeModelId} modelName={activeModel?.name ?? 'Selected model'} modelRevision={activeModel?.revision ?? null} state={initialSnapshot.benchmark.state} detail={initialSnapshot.benchmark.detail} />
    <p className="overview-footnote"><CircleAlert aria-hidden="true" /> Demo fixtures are for interface development only. No trained-model, live-service, or measured benchmark evidence is represented.</p>
  </div>
}

function AlertRow({ alert, timeZone }: { alert: OverviewPrediction; timeZone: string }) {
  const confidence = `${(alert.confidence * 100).toFixed(0)}%`
  const timeLabel = formatTime(alert.timestamp, timeZone, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
  const fullTimeLabel = new Intl.DateTimeFormat(undefined, { timeZone, dateStyle: 'full', timeStyle: 'long' }).format(new Date(alert.timestamp))
  return <Link className="overview-alert-row" href={`/threats/alerts/${encodeURIComponent(alert.alertId ?? alert.id)}`} aria-label={`Mock alert: ${alert.category ?? 'Malicious prediction'} at ${alert.endpoint ?? 'unknown endpoint'}, ${fullTimeLabel}, confidence ${confidence}`}>
    <span className="overview-alert-icon"><ShieldX aria-hidden="true" /></span>
    <span className="overview-alert-main"><strong>{alert.category ?? 'Malicious prediction'}</strong><span><code>{alert.method ?? 'Unknown'} {alert.endpoint ?? 'Endpoint unknown'}</code><span className="overview-mock-pill">MOCK</span></span></span>
    <span className="overview-alert-time"><time dateTime={alert.timestamp} aria-label={fullTimeLabel} title={fullTimeLabel}>{timeLabel}</time><small>{alert.modelRevision}</small></span>
    <span className="overview-confidence"><span>Confidence</span><strong>{confidence}</strong></span>
    <span className="overview-alert-open" aria-hidden="true"><ArrowDownRight /></span>
  </Link>
}
