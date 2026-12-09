'use client'

import { useMemo, useState } from 'react'
import Link from 'next/link'
import { LayoutGroup, motion } from 'motion/react'
import { ChevronRight, Clock3, Pause, Play, Radio } from 'lucide-react'
import { RequestHistoryPanel, type InitialHistoryScope } from '@/components/prism/request-history-panel'
import { SimulationTrafficNav } from '@/components/prism/simulation-traffic'
import { EmptyState, ErrorState, LoadingState } from '@/components/prism/status-indicator'
import { formatTrafficTimestamp, modeLabels, TrafficVerdictBadge } from '@/components/prism/traffic-shared'
import { useLiveStream } from '@/lib/prism/live-stream'
import { modelFamilies } from '@/lib/prism/model-discovery'
import type { HistoryMode, HistoryVerdict } from '@/lib/prism/request-history'
import { simulationControlsHref } from '@/lib/prism/simulation'
import { prismSpring } from '@/lib/prism/motion'

type View = 'stream' | 'history'

type StreamTableRow = {
  id: string
  timestamp: string
  method: string
  endpoint: string
  verdict: HistoryVerdict
  category: string | null
  confidence: number
  inferenceMs: number
  mode: HistoryMode
  model: string
  source: 'trained' | 'mock'
}

function LiveStreamTable({ rows, runId }: { rows: StreamTableRow[]; runId?: string }) {
  // Rows on screen when the table first renders are already seen; only rows saved after that
  // get the arrival highlight, so the motion marks a real new prediction and nothing else.
  const [seenIds] = useState(() => new Set(rows.map((row) => row.id)))
  return <div className="traffic-table-scroll" tabIndex={0} aria-label="Scrollable request records">
    <table className="traffic-table">
      <caption className="sr-only">Saved simulation predictions</caption>
      <thead>
        <tr>
          <th scope="col">Time</th>
          <th scope="col">Request</th>
          <th scope="col">Verdict</th>
          <th scope="col">Confidence</th>
          <th scope="col">Mode · model</th>
          <th scope="col">Inference duration</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const method = row.method === 'UNKNOWN' ? 'Unknown' : row.method
          const endpoint = row.endpoint || 'Unknown endpoint'
          const href = runId
            ? `/traffic/requests/${encodeURIComponent(row.id)}?${new URLSearchParams({ fromRun: runId })}`
            : `/traffic/requests/${encodeURIComponent(row.id)}`
          return <tr key={row.id} tabIndex={0} data-arrival={seenIds.has(row.id) ? undefined : ''}>
            <td className="traffic-time-cell">
              <time dateTime={row.timestamp}>{formatTrafficTimestamp(row.timestamp)}</time>
              <span>{row.id}</span>
            </td>
            <td>
              <Link
                className="traffic-request-link"
                href={href}
                aria-label={`View request ${row.id}, ${method} ${endpoint}`}
              >
                <span className={`traffic-method method-${row.method.toLowerCase()}`}>{method}</span>
                <span className="traffic-endpoint"><strong>{endpoint}</strong></span>
              </Link>
            </td>
            <td>
              <TrafficVerdictBadge verdict={row.verdict} />
              {row.category && <small className="traffic-category">{row.category}</small>}
            </td>
            <td className="traffic-numeric">{(row.confidence * 100).toFixed(1)}%</td>
            <td>
              <span className="traffic-model-cell">
                {modeLabels[row.mode]}
                <small>
                  {row.model}
                  {row.source === 'mock' && <> · <span className="traffic-provenance-tag">Mock</span></>}
                </small>
              </span>
            </td>
            <td className="traffic-numeric">{row.inferenceMs.toFixed(3)} ms</td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}

function LiveStreamPanel({ live, scoped, showHistory }: { live: ReturnType<typeof useLiveStream>; scoped: boolean; showHistory: () => void }) {
  const { stream, paused, failed, togglePause, retry } = live
  const rows = useMemo(() => (stream?.rows ?? []).map<StreamTableRow>((row) => ({
    id: row.request_id,
    timestamp: row.analyzed_at,
    method: row.method,
    endpoint: row.endpoint ?? '',
    verdict: row.verdict,
    category: row.verdict === 'malicious' ? row.class_label ?? row.class_id : null,
    confidence: row.confidence,
    inferenceMs: row.inference_time_ms,
    mode: 'simulation',
    model: `${row.model_name} · ${row.model_version}`,
    source: row.source,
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
    {failed && <div className="traffic-state"><ErrorState title="Live Stream could not be loaded" detail={stream ? `Last updated ${formatTrafficTimestamp(new Date(stream.refreshedAt).toISOString())}. Retry to check for updates.` : 'Check that the local API is available and retry.'} action={<button className="traffic-text-button" type="button" onClick={retry}>Retry</button>} /></div>}
    {!failed && stream === undefined && <div className="traffic-state"><LoadingState label="Loading simulation stream" /></div>}
    {!failed && stream === null && <div className="traffic-state"><EmptyState title="No simulation yet" action={<Link className="traffic-text-button" href={simulationControlsHref}>Open simulation controls</Link>} /></div>}
    {stream && (rows.length ? <LiveStreamTable rows={rows} runId={stream.run_id} /> : !failed && <div className="traffic-state"><strong>{stream.state === 'running' ? 'Waiting for first prediction' : 'No saved predictions for this run'}</strong></div>)}
    {stream && <div className="traffic-panel-footer"><span>Showing {rows.length} saved {rows.length === 1 ? 'prediction' : 'predictions'}</span>{!scoped && <button className="traffic-text-button" type="button" onClick={showHistory}>Browse request history <ChevronRight aria-hidden="true" /></button>}</div>}
  </section>
}

function preserveStreamFocus() {
  if (document.activeElement?.closest('#traffic-panel-stream .traffic-table-scroll')) {
    document.getElementById('traffic-tab-stream')?.focus()
  }
}

export function TrafficDashboard({
  runId,
  initialView,
  initialScope,
}: {
  runId?: string
  initialView?: View
  initialScope?: InitialHistoryScope
}) {
  const defaultView: View = initialView ?? (runId ? 'stream' : 'history')
  const [activeTab, setView] = useState<View>(defaultView)
  const [detectedRunMode, setDetectedRunMode] = useState<HistoryMode | null>(
    initialScope?.mode && initialScope.mode !== 'all' ? initialScope.mode : null,
  )
  const view = runId ? defaultView : activeTab
  const live = useLiveStream(runId, view === 'stream', preserveStreamFocus)
  const showSimulationChrome = Boolean(runId && (view === 'stream' || detectedRunMode !== 'bulk'))

  return <div className="page-stack traffic-page">
    <header className="page-heading traffic-heading">
      <div>
        <p className="eyebrow">PRISM WORKSPACE · LOCAL DEMONSTRATION</p>
        <h1 tabIndex={-1}>Live Traffic &amp; Request History</h1>
        <p className="traffic-lede">
          {runId
            ? <>{detectedRunMode === 'bulk' ? 'Bulk batch' : 'Simulation run'} <code>{runId}</code>.</>
            : 'Inspect saved predictions, follow simulation activity, and trace each result to its request.'}
        </p>
      </div>
      <div className="lab-control-row">
        {runId && view === 'history' && <Link className="lab-button" href="/traffic">All request history</Link>}
        {runId && detectedRunMode === 'bulk' && <Link className="lab-button" href="/testing?mode=bulk">Bulk analysis</Link>}
        {showSimulationChrome && <Link className="lab-button" href={simulationControlsHref}>Simulation controls</Link>}
      </div>
    </header>

    {runId ? (showSimulationChrome && <SimulationTrafficNav view={view} runId={runId} />) : <LayoutGroup id="traffic-tabs"><div className="traffic-tabs" role="tablist" aria-label="Traffic views" onKeyDown={(event) => {
      const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
      const activeIndex = tabs.indexOf(document.activeElement as HTMLButtonElement)
      const nextIndex = event.key === 'ArrowRight' ? (activeIndex + 1) % tabs.length : event.key === 'ArrowLeft' ? (activeIndex - 1 + tabs.length) % tabs.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1
      if (nextIndex >= 0) {
        event.preventDefault()
        tabs[nextIndex].focus()
        setView(nextIndex === 0 ? 'history' : 'stream')
      }
    }}>
      <button type="button" role="tab" id="traffic-tab-history" aria-controls="traffic-panel-history" aria-selected={view === 'history'} tabIndex={view === 'history' ? 0 : -1} onClick={() => setView('history')}><Clock3 aria-hidden="true" />Request History{view === 'history' && <motion.span layoutId="traffic-tab-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}</button>
      <button type="button" role="tab" id="traffic-tab-stream" aria-controls="traffic-panel-stream" aria-selected={view === 'stream'} tabIndex={view === 'stream' ? 0 : -1} onClick={() => setView('stream')}><Radio aria-hidden="true" />Live Stream{view === 'stream' && <motion.span layoutId="traffic-tab-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}</button>
    </div></LayoutGroup>}

    {view === 'stream' ? <LiveStreamPanel live={live} scoped={Boolean(runId)} showHistory={() => {
      setView('history')
      document.getElementById('traffic-tab-history')?.focus()
    }} /> : <RequestHistoryPanel key={runId ?? 'all'} runId={runId} initialScope={initialScope} scoped={Boolean(runId)} onRunModeDetected={setDetectedRunMode} />}
  </div>
}
