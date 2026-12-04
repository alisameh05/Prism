'use client'

import { useMemo, useState } from 'react'
import Link from 'next/link'
import { Activity, ArrowDown, ArrowLeft, ArrowUp, ChevronLeft, ChevronRight, Clock3, ExternalLink, Pause, Play, Radio, Search, ShieldAlert, ShieldCheck } from 'lucide-react'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { SimulationTrafficNav } from '@/components/prism/simulation-traffic'
import { useLiveStream } from '@/lib/prism/live-stream'
import { modelFamilies } from '@/lib/prism/model-discovery'
import { simulationControlsHref } from '@/lib/prism/simulation'
import { getTrafficRequest, getTrafficRequests, type TrafficMode, type TrafficRequest, type TrafficVerdict } from '@/lib/prism/traffic-service'
import { getThreatAlert, getThreatAlertForRequest } from '@/lib/prism/threat-service'

type View = 'stream' | 'history'
type SortKey = 'timestamp' | 'confidence' | 'inferenceMs'

const modeLabel: Record<TrafficMode, string> = { manual: 'Manual', simulation: 'Simulation', bulk: 'Bulk' }
const pageSize = 5

function formatTimestamp(timestamp: string) {
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(new Date(timestamp))
}

function Verdict({ verdict }: { verdict: TrafficVerdict }) {
  const malicious = verdict === 'malicious'
  return <span className={`traffic-verdict ${malicious ? 'is-malicious' : 'is-legitimate'}`}>{malicious ? <ShieldAlert aria-hidden="true" /> : <ShieldCheck aria-hidden="true" />}{malicious ? 'Malicious' : 'Legitimate'}</span>
}

type TableRow = Pick<TrafficRequest, 'id' | 'timestamp' | 'method' | 'endpoint' | 'host' | 'verdict' | 'category' | 'confidence' | 'inferenceMs' | 'mode' | 'model'>

function RequestTable({ rows, live = false }: { rows: TableRow[]; live?: boolean }) {
  return <div className="traffic-table-scroll" tabIndex={0} aria-label="Scrollable request records">
    <table className="traffic-table">
      <caption className="sr-only">{live ? 'Saved simulation predictions' : 'Mock request records with prediction verdicts and provenance'}</caption>
      <thead><tr><th scope="col">Time</th><th scope="col">Request</th><th scope="col">Verdict</th><th scope="col">Confidence</th><th scope="col">Mode · model</th><th scope="col">Inference duration</th></tr></thead>
      <tbody>{rows.map((row) => {
        const request = <><span className={`traffic-method method-${row.method.toLowerCase()}`}>{row.method}</span><span className="traffic-endpoint"><strong>{row.endpoint || 'Unknown endpoint'}</strong>{row.host && <small>{row.host}</small>}</span></>
        return <tr key={row.id} tabIndex={live ? 0 : undefined}>
          <td className="traffic-time-cell"><time dateTime={row.timestamp}>{formatTimestamp(row.timestamp)}</time><span>{row.id}</span></td>
          <td>{live ? <span className="traffic-request-link">{request}</span> : <Link className="traffic-request-link" href={`/traffic/requests/${encodeURIComponent(row.id)}`}>{request}</Link>}</td>
          <td><Verdict verdict={row.verdict} />{row.category && <small className="traffic-category">{row.category}</small>}</td>
          <td className="traffic-numeric">{(row.confidence * 100).toFixed(1)}%</td>
          <td><span className="traffic-model-cell">{modeLabel[row.mode]}<small>{row.model}</small></span></td>
          <td className="traffic-numeric">{row.inferenceMs.toFixed(1)} ms</td>
        </tr>
      })}</tbody>
    </table>
  </div>
}

function PanelState({ kind, onRetry }: { kind: 'loading' | 'empty' | 'error' | 'unavailable'; onRetry: () => void }) {
  if (kind === 'loading') return <div className="traffic-state"><LoadingState label="Loading request records" detail="Reading local activity…" /></div>
  if (kind === 'error') return <div className="traffic-state"><ErrorState title="Request records could not be loaded" detail="The local history read is unavailable. Your display controls are unchanged." action={<button className="traffic-text-button" type="button" onClick={onRetry}>Retry</button>} /></div>
  if (kind === 'unavailable') return <div className="traffic-state"><UnavailableState title="Live request source unavailable" detail="The local API read contract is not connected. The request history below uses labeled mock fixtures." action={<button className="traffic-text-button" type="button" onClick={onRetry}>Show mock fixtures</button>} /></div>
  return <div className="traffic-state"><Activity aria-hidden="true" /><strong>No requests match these filters</strong><span>Try a broader search or clear one or more filters.</span></div>
}

function LiveStreamPanel({ live, scoped, showHistory }: { live: ReturnType<typeof useLiveStream>; scoped: boolean; showHistory: () => void }) {
  const { stream, paused, failed, togglePause, retry } = live
  const rows = useMemo(() => (stream?.rows ?? []).map<TableRow>((row) => ({
    id: row.request_id,
    timestamp: row.analyzed_at,
    method: row.method,
    endpoint: row.endpoint ?? '',
    host: '',
    verdict: row.verdict === 'normal' ? 'legitimate' : 'malicious',
    category: row.verdict === 'malicious' ? row.class_label ?? row.class_id : null,
    confidence: row.confidence,
    inferenceMs: row.inference_time_ms,
    mode: 'simulation',
    model: `${row.model_name} · ${row.model_version}${row.source === 'mock' ? ' · Mock' : ''}`,
  })), [stream?.rows])
  const model = modelFamilies.find((family) => family.id === stream?.model_id)?.label ?? stream?.model_id

  return <section id="traffic-panel-stream" role={scoped ? undefined : 'tabpanel'} aria-labelledby={scoped ? 'traffic-stream-link' : 'traffic-tab-stream'} className="traffic-panel">
    <div className="traffic-panel-heading">
      <div>
        <div className="traffic-title-line"><span className="traffic-live-dot" aria-hidden="true" /><h2>Simulation stream</h2></div>
        {stream && <p><code>{stream.run_id}</code> · {model} · {stream.model_version} · {stream.source === 'mock' ? 'Development mock' : 'Trained'}</p>}
      </div>
      {stream && <div className="traffic-stream-actions">
        <span className="traffic-run-state">Simulation {stream.state}</span>
        <button type="button" className="traffic-pause-button" onClick={togglePause}>{paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}{paused ? 'Resume display' : 'Pause display'}</button>
      </div>}
    </div>
    {stream && <div className="traffic-display-note" role="status">
      <strong>{paused ? 'Display paused' : failed ? 'Display updates unavailable' : stream.has_more ? 'Catching up' : 'Display live'}</strong>
      {paused && <span>{stream.remainingCount} new {stream.remainingCount === 1 ? 'prediction' : 'predictions'} waiting</span>}
    </div>}
    {failed && <div className="traffic-state"><ErrorState title="Live Stream could not be loaded" detail={stream ? `Last updated ${formatTimestamp(new Date(stream.refreshedAt).toISOString())}. Retry to check for updates.` : 'Check that the local API is available and retry.'} action={<button className="traffic-text-button" type="button" onClick={retry}>Retry</button>} /></div>}
    {!failed && stream === undefined && <div className="traffic-state"><LoadingState label="Loading simulation stream" /></div>}
    {!failed && stream === null && <div className="traffic-state"><EmptyState title="No simulation yet" action={<Link className="traffic-text-button" href={simulationControlsHref}>Open simulation controls</Link>} /></div>}
    {stream && (rows.length ? <RequestTable rows={rows} live /> : !failed && <div className="traffic-state"><Activity aria-hidden="true" /><strong>{stream.state === 'running' ? 'Waiting for first prediction' : 'No saved predictions for this run'}</strong></div>)}
    {stream && <div className="traffic-panel-footer"><span>Showing {rows.length} saved {rows.length === 1 ? 'prediction' : 'predictions'}</span>{!scoped && <button className="traffic-text-button" type="button" onClick={showHistory}>Browse request history <ChevronRight aria-hidden="true" /></button>}</div>}
  </section>
}

function preserveStreamFocus() {
  if (document.activeElement?.closest('#traffic-panel-stream .traffic-table-scroll')) {
    document.getElementById('traffic-tab-stream')?.focus()
  }
}

export function TrafficDashboard({ runId }: { runId?: string }) {
  const requests = useMemo(() => getTrafficRequests(), [])
  const [activeTab, setView] = useState<View>('stream')
  const view = runId ? 'stream' : activeTab
  const live = useLiveStream(runId, view === 'stream', preserveStreamFocus)
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState('all')
  const [verdict, setVerdict] = useState('all')
  const [category, setCategory] = useState('all')
  const [range, setRange] = useState('all')
  const [sort, setSort] = useState<SortKey>('timestamp')
  const [ascending, setAscending] = useState(false)
  const [page, setPage] = useState(0)
  const [readState, setReadState] = useState<'ready' | 'loading' | 'error' | 'unavailable'>('ready')

  const filteredRows = useMemo(() => {
    let result = [...requests]
    const term = query.trim().toLowerCase()
    if (term) result = result.filter((row) => `${row.id} ${row.endpoint} ${row.host} ${row.requestText}`.toLowerCase().includes(term))
    if (mode !== 'all') result = result.filter((row) => row.mode === mode)
    if (verdict !== 'all') result = result.filter((row) => row.verdict === verdict)
    if (category !== 'all') result = result.filter((row) => row.category === category)
    if (range !== 'all') {
      const hours = range === '24h' ? 24 : 24 * 7
      result = result.filter((row) => Date.now() - new Date(row.timestamp).getTime() <= hours * 3_600_000)
    }
    result.sort((a, b) => {
      const compare = sort === 'timestamp' ? a.timestamp.localeCompare(b.timestamp) : a[sort] - b[sort]
      return (ascending ? compare : -compare) || a.id.localeCompare(b.id)
    })
    return result
  }, [requests, query, mode, verdict, category, range, sort, ascending])
  const pages = Math.max(1, Math.ceil(filteredRows.length / pageSize))
  const visibleRows = filteredRows.slice(page * pageSize, (page + 1) * pageSize)

  function resetPage(update: () => void) {
    update()
    setPage(0)
  }

  function retry() {
    setReadState('loading')
    window.setTimeout(() => setReadState('ready'), 250)
  }

  function changeSort(value: SortKey) {
    if (sort === value) setAscending(!ascending)
    else { setSort(value); setAscending(value !== 'timestamp') }
    setPage(0)
  }

  const sortButton = (key: SortKey, label: string) => <button className="traffic-sort-button" type="button" aria-label={`Sort by ${label}`} aria-pressed={sort === key} onClick={() => changeSort(key)}>{label}{sort === key && (ascending ? <ArrowUp aria-hidden="true" /> : <ArrowDown aria-hidden="true" />)}</button>

  return <div className="page-stack traffic-page">
    <header className="page-heading traffic-heading">
      <div><p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p><h1 tabIndex={-1}>Live Traffic &amp; Request History</h1><p className="traffic-lede">Inspect saved predictions, follow simulation activity, and trace each result to its request.</p></div>
      {runId && <Link className="lab-button" href={simulationControlsHref}>Simulation controls</Link>}
      {view === 'history' && <StatusIndicator status="warning" label="Development mock data" />}
    </header>

    {view === 'history' && <div className="traffic-source-note" role="note"><span className="traffic-source-mark" aria-hidden="true">i</span><p><strong>Request History uses mock fixtures.</strong> Its predictions, confidence values, model revisions and request bodies are illustrative.</p></div>}

    {runId ? <SimulationTrafficNav view="stream" runId={runId} /> : <div className="traffic-tabs" role="tablist" aria-label="Traffic views" onKeyDown={(event) => {
      const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
      const activeIndex = tabs.indexOf(document.activeElement as HTMLButtonElement)
      const nextIndex = event.key === 'ArrowRight' ? (activeIndex + 1) % tabs.length : event.key === 'ArrowLeft' ? (activeIndex - 1 + tabs.length) % tabs.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1
      if (nextIndex >= 0) {
        event.preventDefault()
        tabs[nextIndex].focus()
        setView(nextIndex === 0 ? 'stream' : 'history')
      }
    }}>
      <button type="button" role="tab" id="traffic-tab-stream" aria-controls="traffic-panel-stream" aria-selected={view === 'stream'} tabIndex={view === 'stream' ? 0 : -1} onClick={() => setView('stream')}><Radio aria-hidden="true" />Live Stream</button>
      <button type="button" role="tab" id="traffic-tab-history" aria-controls="traffic-panel-history" aria-selected={view === 'history'} tabIndex={view === 'history' ? 0 : -1} onClick={() => setView('history')}><Clock3 aria-hidden="true" />Request History<span className="traffic-tab-count">{requests.length}</span></button>
    </div>}

    {view === 'stream' ? <LiveStreamPanel live={live} scoped={Boolean(runId)} showHistory={() => {
      setView('history')
      document.getElementById('traffic-tab-history')?.focus()
    }} /> : <section id="traffic-panel-history" role="tabpanel" aria-labelledby="traffic-tab-history" className="traffic-panel">
      <div className="traffic-panel-heading history-heading"><div><h2>Request history</h2><p>Search request text and endpoint. Search terms stay in this page and are not added to the URL.</p></div><button className="traffic-refresh-button" type="button" onClick={retry}><Activity aria-hidden="true" />Refresh fixtures</button></div>
      <div className="traffic-filter-bar">
        <label className="traffic-search"><Search aria-hidden="true" /><span className="sr-only">Search request text or endpoint</span><input type="search" value={query} onChange={(event) => resetPage(() => setQuery(event.target.value))} placeholder="Search request text or endpoint" /></label>
        <label><span className="sr-only">Filter by mode</span><select value={mode} onChange={(event) => resetPage(() => setMode(event.target.value))}><option value="all">All modes</option><option value="manual">Manual</option><option value="simulation">Simulation</option><option value="bulk">Bulk</option></select></label>
        <label><span className="sr-only">Filter by verdict</span><select value={verdict} onChange={(event) => resetPage(() => setVerdict(event.target.value))}><option value="all">All verdicts</option><option value="legitimate">Legitimate</option><option value="malicious">Malicious</option></select></label>
        <label><span className="sr-only">Filter by attack category</span><select value={category} onChange={(event) => resetPage(() => setCategory(event.target.value))}><option value="all">All categories</option>{Array.from(new Set(requests.map((row) => row.category).filter((item): item is string => Boolean(item)))).sort().map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        <label><span className="sr-only">Filter by date range</span><select value={range} onChange={(event) => resetPage(() => setRange(event.target.value))}><option value="all">Any time</option><option value="24h">Last 24 hours</option><option value="7d">Last 7 days</option></select></label>
      </div>
      <div className="traffic-sort-toolbar"><span>{filteredRows.length} matching requests</span><div>Sort by {sortButton('timestamp', 'Time')}{sortButton('confidence', 'Confidence')}{sortButton('inferenceMs', 'Inference time')}</div></div>
      {readState === 'loading' ? <PanelState kind="loading" onRetry={retry} /> : readState === 'error' ? <PanelState kind="error" onRetry={retry} /> : readState === 'unavailable' ? <PanelState kind="unavailable" onRetry={() => setReadState('ready')} /> : visibleRows.length ? <RequestTable rows={visibleRows} /> : <PanelState kind="empty" onRetry={retry} />}
      <div className="traffic-pagination"><span>Page {page + 1} of {pages} · {filteredRows.length} results</span><div><button className="traffic-page-button" type="button" aria-label="Previous page" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft aria-hidden="true" />Previous</button><button className="traffic-page-button" type="button" aria-label="Next page" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next<ChevronRight aria-hidden="true" /></button></div></div>
    </section>}
  </div>
}

export function TrafficRequestDetail({ requestId, fromAlertId, returnScope }: { requestId: string; fromAlertId?: string; returnScope?: string }) {
  const row = getTrafficRequest(requestId)
  const linkedAlert = row ? getThreatAlertForRequest(row.id) : undefined
  const requestedAlert = fromAlertId ? getThreatAlert(fromAlertId)?.alert : undefined
  const returnToAlert = Boolean(linkedAlert && requestedAlert?.requestId === requestId)
  const normalizedReturnScope = returnScope ? new URLSearchParams(returnScope).toString() : ''
  const returnHref = returnToAlert ? `/threats/alerts/${encodeURIComponent(fromAlertId!)}${normalizedReturnScope ? `?${normalizedReturnScope}` : ''}` : '/traffic'
  const returnLabel = returnToAlert ? 'Back to alert' : 'Back to traffic'
  if (!row) return <div className="page-stack traffic-page"><header className="page-heading"><div><p className="eyebrow">REQUEST HISTORY</p><h1 tabIndex={-1}>Request detail</h1></div></header><UnavailableState title="Request not available" detail="This request ID is not present in the current mock fixture set. The live API detail contract is not connected." action={<Link className="traffic-text-button" href={returnHref}><ArrowLeft aria-hidden="true" />{returnLabel}</Link>} /></div>

  return <div className="page-stack traffic-page">
    <header className="traffic-detail-header"><Link className="traffic-back-link" href={returnHref}><ArrowLeft aria-hidden="true" />{returnLabel}</Link><StatusIndicator status="warning" label="Mock fixture" /><p className="eyebrow">REQUEST DETAIL · MOCK FIXTURE</p><h1 tabIndex={-1}>{row.method} <span>{row.endpoint || 'Unknown endpoint'}</span></h1><p className="traffic-detail-id">{row.id} · analyzed {formatTimestamp(row.timestamp)}</p></header>
    <div className="traffic-source-note" role="note"><span className="traffic-source-mark" aria-hidden="true">i</span><p><strong>Illustrative fixture only.</strong> This record is not a live saved request or trained-model prediction. Values and request content are marked mock.</p></div>
    <section className="traffic-detail-grid" aria-label="Request prediction details">
      <article className="traffic-detail-card"><p className="eyebrow">PREDICTION</p><h2><Verdict verdict={row.verdict} /></h2><dl><div><dt>Predicted category</dt><dd>{row.category ?? 'None'}</dd></div><div><dt>Confidence (mock)</dt><dd>{(row.confidence * 100).toFixed(1)}%</dd></div><div><dt>Inference duration</dt><dd>{row.inferenceMs.toFixed(1)} ms</dd></div><div><dt>Reference label</dt><dd>{row.referenceLabel ?? 'Not supplied'}</dd></div></dl></article>
      <article className="traffic-detail-card"><p className="eyebrow">MODEL PROVENANCE</p><h2>{row.model}</h2><dl><div><dt>Model ID</dt><dd><code>{row.modelId}</code></dd></div><div><dt>Revision</dt><dd><code>{row.revision}</code> <span className="traffic-provenance-tag">MOCK</span></dd></div><div><dt>Provider</dt><dd>{row.provider}</dd></div><div><dt>Input mode</dt><dd>{modeLabel[row.mode]}</dd></div>{row.runId && <div><dt>Run</dt><dd><code>{row.runId}</code></dd></div>}</dl></article>
    </section>
    <section className="traffic-detail-card traffic-request-body"><div><p className="eyebrow">SAVED REQUEST CONTENT</p><h2>Request text</h2></div><p className="traffic-body-safety">Rendered as inert text · fixture values are not operational evidence.</p><pre>{row.requestText}</pre></section>
    {linkedAlert && <section className="traffic-detail-card traffic-alert-link"><div><p className="eyebrow">RELATED ALERT · MOCK FIXTURE</p><h2>Informational model detection</h2><p>This prediction is linked to alert {linkedAlert.id}.</p><Link className="traffic-text-button" href={`/threats/alerts/${encodeURIComponent(linkedAlert.id)}`}>View alert<ExternalLink aria-hidden="true" /></Link></div><ExternalLink aria-hidden="true" /></section>}
  </div>
}
