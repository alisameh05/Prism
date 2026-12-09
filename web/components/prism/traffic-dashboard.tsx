'use client'

import { useMemo, useState } from 'react'
import Link from 'next/link'
import { AnimatePresence, motion } from 'motion/react'
import { ChevronRight, Clock3, Pause, Play, Radio } from 'lucide-react'
import { SlidingNumber } from '@/components/motion-primitives/sliding-number'
import { TextMorph } from '@/components/motion-primitives/text-morph'
import { RequestHistoryPanel, type InitialHistoryScope } from '@/components/prism/request-history-panel'
import { PrismTab, PrismTabs } from '@/components/prism/shared-ui'
import { SimulationTrafficNav } from '@/components/prism/simulation-traffic'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, type PrismStatus } from '@/components/prism/status-indicator'
import {
  formatTrafficTimestamp, MockTag, ModelMark, modelLabel, TrafficTable, type TrafficRow,
} from '@/components/prism/traffic-shared'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { Button } from '@/components/ui/button'
import { useLiveStream } from '@/lib/prism/live-stream'
import { shortRevision } from '@/lib/prism/model-identity'
import { prismDuration, prismEase } from '@/lib/prism/motion'
import type { HistoryMode } from '@/lib/prism/request-history'
import { simulationControlsHref } from '@/lib/prism/simulation'

type View = 'stream' | 'history'
type LiveStream = ReturnType<typeof useLiveStream>
type StreamData = NonNullable<LiveStream['stream']>

const runStatus: Record<string, { status: PrismStatus; label: string }> = {
  starting: { status: 'information', label: 'Simulation starting' },
  running: { status: 'information', label: 'Simulation running' },
  pausing: { status: 'warning', label: 'Simulation pausing' },
  paused: { status: 'warning', label: 'Simulation paused' },
  stopping: { status: 'unknown', label: 'Simulation stopping' },
  stopped: { status: 'unknown', label: 'Simulation stopped' },
  completed: { status: 'success', label: 'Simulation completed' },
  interrupted: { status: 'warning', label: 'Simulation interrupted' },
  failed: { status: 'error', label: 'Simulation failed' },
}

const activeRunStates = new Set(['starting', 'running'])

/** What the display is doing, in words: live, catching up, paused, finished, or not updating. */
function displayState(stream: StreamData, paused: boolean, failed: boolean) {
  if (failed) return { key: 'failed', label: 'Display updates unavailable', live: false }
  if (paused) return { key: 'paused', label: 'Display paused', live: false }
  if (stream.has_more) return { key: 'catching-up', label: 'Catching up', live: true }
  if (stream.state && activeRunStates.has(stream.state)) return { key: 'live', label: 'Live', live: true }
  return { key: 'idle', label: 'Display up to date', live: false }
}

/** One bar for the stream's state: display (live / paused / waiting rows), run status, run and model, Pause/Resume. */
function LiveStatusBar({ stream, paused, failed, onTogglePause }: { stream: StreamData; paused: boolean; failed: boolean; onTogglePause: () => void }) {
  const display = displayState(stream, paused, failed)
  const run = stream.state ? runStatus[stream.state] : null
  return <div className="tr-live-bar" data-display={display.key}>
    <div className="tr-live-state" role="status" aria-live="polite">
      <span className="tr-live-dot" data-live={display.live ? '' : undefined} aria-hidden="true" />
      <AnimatePresence initial={false} mode="popLayout">
        <motion.span
          key={display.key}
          className="tr-live-label"
          initial={{ opacity: 0, y: 3 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -3 }}
          transition={{ duration: prismDuration.fast, ease: prismEase.out }}
        >{display.label}</motion.span>
      </AnimatePresence>
      {paused && <span className="tr-waiting">
        <SlidingNumber value={stream.remainingCount} className="tr-waiting-count" />
        <span>new {stream.remainingCount === 1 ? 'prediction' : 'predictions'} waiting</span>
      </span>}
    </div>
    {run && <StatusIndicator status={run.status} label={run.label} compact />}
    <dl className="tr-live-meta">
      <div>
        <dt className="tr-muted">Run</dt>
        <dd>
          <code className="tr-mono" title={stream.run_id}>
            <span aria-hidden="true">{stream.run_id.length > 12 ? `${stream.run_id.slice(0, 8)}…` : stream.run_id}</span>
            <span className="sr-only">{stream.run_id}</span>
          </code>
        </dd>
      </div>
      <div>
        <dt className="sr-only">Model</dt>
        <dd className="tr-live-model">
          <ModelMark modelId={stream.model_id} version={stream.model_version} source={stream.source} />
          <span>{modelLabel(stream.model_id)}</span>
          {stream.model_version && <code className="tr-mono" title={stream.model_version}>{shortRevision(stream.model_version)}</code>}
          {stream.source === 'mock' ? <MockTag /> : <span className="tr-muted">Trained</span>}
        </dd>
      </div>
    </dl>
    <Button variant={paused ? 'default' : 'outline'} size="sm" className="tr-pause" onClick={onTogglePause} aria-pressed={paused}>
      {paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
      <TextMorph>{paused ? 'Resume display' : 'Pause display'}</TextMorph>
    </Button>
  </div>
}

function LiveStreamPanel({ live, scoped, showHistory }: { live: LiveStream; scoped: boolean; showHistory: () => void }) {
  const { stream, paused, failed, togglePause, retry } = live
  const rows = useMemo(() => (stream?.rows ?? []).map<TrafficRow>((row) => ({
    id: row.request_id,
    href: stream
      ? `/traffic/requests/${encodeURIComponent(row.request_id)}?${new URLSearchParams({ fromRun: stream.run_id })}`
      : `/traffic/requests/${encodeURIComponent(row.request_id)}`,
    timestamp: row.analyzed_at,
    method: row.method,
    endpoint: row.endpoint ?? '',
    verdict: row.verdict,
    category: row.verdict === 'malicious' ? row.class_label ?? row.class_id : null,
    confidence: row.confidence,
    inferenceMs: row.inference_time_ms,
    mode: 'simulation',
    modelId: stream?.model_id ?? null,
    modelName: row.model_name,
    modelVersion: row.model_version,
    source: row.source,
  })), [stream])

  return <section
    id="traffic-panel-stream"
    role={scoped ? undefined : 'tabpanel'}
    aria-labelledby={scoped ? 'traffic-stream-link' : 'traffic-tab-stream'}
    className="tr-panel"
  >
    <div className="tr-panel-head">
      <div className="tr-panel-title">
        <h2>Simulation stream</h2>
        <p>Saved simulation predictions, newest first. Pausing the display never pauses the simulation.</p>
      </div>
    </div>
    {stream && <LiveStatusBar stream={stream} paused={paused} failed={failed} onTogglePause={togglePause} />}
    {failed && <div className="tr-state"><ErrorState
      title="Live Stream could not be loaded"
      detail={stream ? `Last updated ${formatTrafficTimestamp(new Date(stream.refreshedAt).toISOString())}. Retry to check for updates.` : 'Check that the local API is available and retry.'}
      action={<Button variant="outline" onClick={retry}>Retry</Button>}
    /></div>}
    {!failed && stream === undefined && <div className="tr-state"><LoadingState label="Loading simulation stream" skeletonRows={4} /></div>}
    {!failed && stream === null && <div className="tr-state"><EmptyState
      title="No simulation yet"
      detail="Start a simulation in Testing Lab. Its saved predictions stream in here."
      action={<Button render={<Link href={simulationControlsHref} />}>Open simulation controls</Button>}
    /></div>}
    {stream && (rows.length
      ? <TrafficTable key={stream.run_id} rows={rows} caption="Saved simulation predictions" trackArrivals />
      : !failed && <div className="tr-state"><EmptyState
        title={stream.state === 'running' ? 'Waiting for first prediction' : 'No saved predictions for this run'}
        detail={stream.state === 'running' ? 'The simulation is running. Its first saved prediction appears here.' : undefined}
      /></div>)}
    {stream && <div className="tr-panel-foot">
      <span>Showing <NumberTicker value={rows.length} className="tr-num" /> saved {rows.length === 1 ? 'prediction' : 'predictions'}</span>
      {!scoped && <Button variant="ghost" size="sm" onClick={showHistory}>Browse request history<ChevronRight aria-hidden="true" /></Button>}
    </div>}
  </section>
}

function preserveStreamFocus() {
  if (document.activeElement?.closest('#traffic-panel-stream .tr-table-scroll')) {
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

  return <div className="page-stack tr-page">
    <header className="page-heading tr-heading">
      <h1 tabIndex={-1}>Live Traffic &amp; Request History</h1>
      <p className="tr-lede">
        {runId
          ? <>{detectedRunMode === 'bulk' ? 'Bulk batch' : 'Simulation run'} <code className="tr-mono">{runId}</code>. Every row is a saved prediction you can open.</>
          : 'Every saved prediction from manual, simulation and bulk analysis. Open any row to see its request.'}
      </p>
      <div className="tr-heading-actions">
        {runId && view === 'history' && <Button variant="outline" render={<Link href="/traffic" />}>All request history</Button>}
        {runId && detectedRunMode === 'bulk' && <Button variant="outline" render={<Link href="/testing?mode=bulk" />}>Bulk analysis</Button>}
        {showSimulationChrome && <Button variant="outline" render={<Link href={simulationControlsHref} />}>Simulation controls</Button>}
      </div>
    </header>

    {runId
      ? (showSimulationChrome && <SimulationTrafficNav view={view} runId={runId} />)
      : <PrismTabs label="Traffic views" className="tr-tabs">
        <PrismTab id="traffic-tab-history" aria-controls="traffic-panel-history" selected={view === 'history'} onClick={() => setView('history')} onFocus={() => setView('history')}>
          <Clock3 aria-hidden="true" />Request History
        </PrismTab>
        <PrismTab id="traffic-tab-stream" aria-controls="traffic-panel-stream" selected={view === 'stream'} onClick={() => setView('stream')} onFocus={() => setView('stream')}>
          <Radio aria-hidden="true" />Live Stream
        </PrismTab>
      </PrismTabs>}

    {view === 'stream'
      ? <LiveStreamPanel live={live} scoped={Boolean(runId)} showHistory={() => {
        setView('history')
        document.getElementById('traffic-tab-history')?.focus()
      }} />
      : <RequestHistoryPanel key={runId ?? 'all'} runId={runId} initialScope={initialScope} scoped={Boolean(runId)} onRunModeDetected={setDetectedRunMode} />}
  </div>
}
